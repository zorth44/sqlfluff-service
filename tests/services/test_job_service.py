import pytest
from unittest.mock import patch, MagicMock
from pydantic import ValidationError
from app.services.job_service import (
    JobService,
    CANCELLED_JOB_MESSAGE,
    CANCELLED_TASK_MESSAGE,
)
from app.schemas.job import JobCreateRequest
from app.schemas.common import (
    JobStatusEnum,
    SubmissionTypeEnum,
    TaskStatusEnum,
)
from app.core.exceptions import JobException, ErrorCode


def _job_request(**overrides):
    data = {
        "sql_content": "SELECT * FROM users;",
        "user_id": "test-user",
        "product_name": "test-product",
    }
    data.update(overrides)
    return JobCreateRequest(**data)


class TestJobService:
    @pytest.mark.asyncio
    async def test_create_single_sql_job(self, db_session):
        """测试创建单SQL工作"""
        job_service = JobService(db_session)
        request = _job_request()

        response = await job_service.create_job(request)

        assert response.job_id is not None
        job = await job_service.get_job_by_id(response.job_id)
        assert job.submission_type == SubmissionTypeEnum.SINGLE_FILE
        assert job.status == JobStatusEnum.ACCEPTED

    @pytest.mark.asyncio
    async def test_create_zip_job(self, db_session):
        """测试创建ZIP工作"""
        job_service = JobService(db_session)
        request = _job_request(
            sql_content=None,
            zip_file_path="archives/test.zip",
        )

        with patch.object(job_service.file_manager, 'file_exists', return_value=True):
            response = await job_service.create_job(request)

        job = await job_service.get_job_by_id(response.job_id)
        assert job.submission_type == SubmissionTypeEnum.ZIP_ARCHIVE
        assert job.status == JobStatusEnum.ACCEPTED

    @pytest.mark.asyncio
    async def test_get_job_by_id_success(self, db_session):
        """测试根据ID获取Job成功"""
        job_service = JobService(db_session)
        response = await job_service.create_job(_job_request())

        job = await job_service.get_job_by_id(response.job_id)
        assert job is not None
        assert job.job_id == response.job_id

    @pytest.mark.asyncio
    async def test_get_job_by_id_not_found(self, db_session):
        """测试根据ID获取Job失败"""
        job_service = JobService(db_session)

        job = await job_service.get_job_by_id("non-existent-id")
        assert job is None

    @pytest.mark.asyncio
    async def test_update_job_status(self, db_session):
        """测试更新Job状态"""
        job_service = JobService(db_session)
        response = await job_service.create_job(_job_request())

        await job_service.update_job_status(response.job_id, JobStatusEnum.PROCESSING)

        job = await job_service.get_job_by_id(response.job_id)
        assert job.status == JobStatusEnum.PROCESSING

    @pytest.mark.asyncio
    async def test_calculate_job_status_completed(self, db_session):
        """测试计算Job状态为完成"""
        job_service = JobService(db_session)
        response = await job_service.create_job(_job_request())

        with patch(
            'app.services.job_status.compute_aggregate_job_status',
            return_value=JobStatusEnum.COMPLETED,
        ):
            status = await job_service.calculate_job_status(response.job_id)
            assert status == JobStatusEnum.COMPLETED

    @pytest.mark.asyncio
    async def test_calculate_job_status_partially_completed(self, db_session):
        """测试计算Job状态为部分完成"""
        job_service = JobService(db_session)
        response = await job_service.create_job(_job_request())

        with patch(
            'app.services.job_status.compute_aggregate_job_status',
            return_value=JobStatusEnum.PARTIALLY_COMPLETED,
        ):
            status = await job_service.calculate_job_status(response.job_id)
            assert status == JobStatusEnum.PARTIALLY_COMPLETED

    @pytest.mark.asyncio
    async def test_cancel_job_marks_pending_tasks_failed(self, db_session):
        """取消后未执行的 Task 标记为 FAILURE，Job 立即聚合为 FAILED"""
        job_service = JobService(db_session)
        response = await job_service.create_job(_job_request())

        result = await job_service.cancel_job(response.job_id)

        assert result.cancelled_tasks == 1
        assert result.running_tasks == 0
        assert result.status == JobStatusEnum.FAILED

        job = await job_service.get_job_by_id(response.job_id)
        assert job.status == JobStatusEnum.FAILED
        assert job.error_message == CANCELLED_JOB_MESSAGE
        tasks = job.tasks.all()
        assert [t.status for t in tasks] == [TaskStatusEnum.FAILURE]
        assert tasks[0].error_message == CANCELLED_TASK_MESSAGE

    @pytest.mark.asyncio
    async def test_cancel_job_keeps_running_task_and_waits_for_it(self, db_session):
        """取消不打断 IN_PROGRESS Task；Job 保持 PROCESSING，待其完成后聚合"""
        from app.models.database import LintingTask
        from app.services.job_status import update_job_status_from_tasks

        job_service = JobService(db_session)
        response = await job_service.create_job(_job_request())
        job_id = response.job_id
        db_session.add_all([
            LintingTask(
                task_id="task-success-0000-0000-000000000000",
                job_id=job_id,
                status=TaskStatusEnum.SUCCESS,
                source_file_path="jobs/a.sql",
            ),
            LintingTask(
                task_id="task-running-0000-0000-000000000000",
                job_id=job_id,
                status=TaskStatusEnum.IN_PROGRESS,
                source_file_path="jobs/b.sql",
            ),
        ])
        job = await job_service.get_job_by_id(job_id)
        job.status = JobStatusEnum.PROCESSING
        db_session.commit()

        result = await job_service.cancel_job(job_id)

        assert result.cancelled_tasks == 1
        assert result.running_tasks == 1
        assert result.status == JobStatusEnum.PROCESSING

        # 模拟在执行的 Task 由 Worker 正常完成
        running = db_session.query(LintingTask).filter_by(
            task_id="task-running-0000-0000-000000000000"
        ).one()
        running.status = TaskStatusEnum.SUCCESS
        db_session.commit()
        update_job_status_from_tasks(db_session, job_id, lock=True)

        job = await job_service.get_job_by_id(job_id)
        assert job.status == JobStatusEnum.PARTIALLY_COMPLETED

    @pytest.mark.asyncio
    async def test_cancel_job_without_tasks_fails_job(self, db_session):
        """尚未展开（无 Task）的 Job 取消后直接置为 FAILED"""
        job_service = JobService(db_session)
        request = _job_request(
            sql_content=None,
            zip_file_path="archives/test.zip",
        )
        with patch.object(job_service.file_manager, 'file_exists', return_value=True):
            response = await job_service.create_job(request)

        result = await job_service.cancel_job(response.job_id)

        assert result.cancelled_tasks == 0
        assert result.status == JobStatusEnum.FAILED
        job = await job_service.get_job_by_id(response.job_id)
        assert job.status == JobStatusEnum.FAILED

    @pytest.mark.asyncio
    async def test_cancel_job_rejects_completed_job(self, db_session):
        """已完成的 Job 不能取消"""
        job_service = JobService(db_session)
        response = await job_service.create_job(_job_request())
        job = await job_service.get_job_by_id(response.job_id)
        job.status = JobStatusEnum.COMPLETED
        db_session.commit()

        with pytest.raises(JobException) as exc_info:
            await job_service.cancel_job(response.job_id)

        assert exc_info.value.error_code == ErrorCode.JOB_INVALID_STATUS

    @pytest.mark.asyncio
    async def test_cancel_job_is_idempotent(self, db_session):
        """重复取消不会报错，也不会重复计数"""
        job_service = JobService(db_session)
        response = await job_service.create_job(_job_request())

        first = await job_service.cancel_job(response.job_id)
        second = await job_service.cancel_job(response.job_id)

        assert first.cancelled_tasks == 1
        assert second.cancelled_tasks == 0
        assert second.status == JobStatusEnum.FAILED

    @pytest.mark.asyncio
    async def test_cancel_job_not_found(self, db_session):
        """取消不存在的 Job"""
        job_service = JobService(db_session)

        with pytest.raises(JobException) as exc_info:
            await job_service.cancel_job("job-00000000-0000-4000-8000-000000000000")

        assert exc_info.value.error_code == ErrorCode.JOB_NOT_FOUND

    @pytest.mark.asyncio
    async def test_get_job_statistics(self, db_session):
        """SQLite 不支持 MySQL 的 TIMESTAMPDIFF，统计接口需集成测覆盖。"""
        pytest.skip("get_job_statistics 依赖 MySQL TIMESTAMPDIFF，SQLite 单测跳过")

    def test_invalid_job_request(self, db_session):
        """测试无效的Job请求"""
        with pytest.raises(ValidationError):
            JobCreateRequest(user_id="u", product_name="p")
