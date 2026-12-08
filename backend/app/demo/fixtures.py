"""Rich deterministic fixtures for demo mode (§7.2).

All strings are realistic Chinese/English linting artefacts.  The seeder walks
these tables; nothing here performs I/O.
"""

from __future__ import annotations

from typing import Any

from ..domain.enums import FailureClass
from ..upstream.endpoints import SQL_CHECK_PATH

# ---------------------------------------------------------------------------
# Organisational dimensions
# ---------------------------------------------------------------------------

PRODUCTS: tuple[str, ...] = (
    "核心账务系统",
    "信贷风控平台",
    "支付清算系统",
    "客户关系管理",
    "监管报送平台",
    "数据仓库",
)

USERS: tuple[str, ...] = (
    "zhangsan",
    "lisi",
    "wangwu",
    "zhaoliu",
    "chenqi",
    "ops_admin",
    "etl_service",
)

DIALECTS: tuple[str, ...] = ("hive", "gbase8a", "ansi")

BOC_BATCHES: tuple[str, ...] = (
    "BOC-2026-存款-001",
    "BOC-2026-信贷-014",
    "BOC-2026-支付-207",
    "BOC-2026-客户-033",
    "BOC-2026-监管-088",
)

BOC_TASK_PREFIXES: tuple[str, ...] = ("BOC-T-", "BOC-B-", "BOC-R-")

# ---------------------------------------------------------------------------
# SQL snippets (Chinese comments, Hive/GBase/ANSI flavoured)
# ---------------------------------------------------------------------------

SQL_SNIPPETS: tuple[str, ...] = (
    """-- 客户账户余额日终查询
select
    a.customer_id,
    a.account_no,
    b.balance
from customer_account a, account_balance b
where a.account_no = b.account_no
  and a.status = 'ACTIVE'
order by a.customer_id;
""",
    """-- 信贷逾期客户清单
SELECT
    c.customer_id,
    c.customer_name,
    l.overdue_days
FROM credit_customer c
JOIN loan_account l ON c.customer_id = l.customer_id
WHERE l.overdue_days > 30
    AND l.status = 'OVERDUE'
""",
    """-- 支付流水按渠道汇总
SELECT
    t.channel_code,
    COUNT(*) AS txn_cnt,
    SUM(t.amount) AS total_amount
FROM payment_transaction t
WHERE t.txn_date >= '2026-01-01'
    AND t.txn_date < '2026-02-01'
GROUP BY t.channel_code
ORDER BY total_amount DESC;
""",
    """-- 监管报送-存款明细
select *
from reg_deposit_detail
where report_date = '2026-01-31'
""",
    """-- 数据仓库宽表加工
INSERT OVERWRITE TABLE dw.customer_wide
SELECT
    a.customer_id,
    a.customer_name,
    b.account_count,
    c.overdue_days
FROM dw.customer_dim a
LEFT JOIN (
    SELECT customer_id, COUNT(*) AS account_count
    FROM dw.account_dim
    GROUP BY customer_id
) b ON a.customer_id = b.customer_id
LEFT JOIN dw.credit_dim c ON a.customer_id = c.customer_id;
""",
    """-- GBase 分区表检查
SELECT
    p.partition_name,
    p.row_count
FROM information_schema.partitions p
WHERE p.table_name = 'fact_transaction'
  AND p.row_count > 0
ORDER BY p.partition_name;
""",
    """-- 客户关系管理-标签查询
SELECT DISTINCT
    c.customer_id,
    tag.tag_code
FROM crm_customer c
CROSS JOIN crm_customer_tag tag
WHERE tag.tag_code IN ('VIP','POTENTIAL')
""",
    """-- 反洗钱可疑交易
SELECT
    t.customer_id,
    t.amount,
    t.txn_time
FROM aml_transaction t
WHERE t.amount > 50000
    AND t.txn_time >= '2026-01-01 00:00:00'
ORDER BY t.amount DESC
LIMIT 100;
""",
    """-- 账户对账
SELECT
    a.account_no,
    a.book_balance,
    b.bank_balance,
    (a.book_balance - b.bank_balance) AS diff
FROM recon_book a
JOIN recon_bank b ON a.account_no = b.account_no
WHERE ABS(a.book_balance - b.bank_balance) > 0.01
""",
    """-- 汇总报表
select
    product_code,
    sum(case when status = 'SUCCESS' then amount else 0 end) as success_amount
from settlement_record
where settle_date between '2026-01-01' and '2026-01-31'
group by product_code
""",
    """-- 维度关联
SELECT
    f.customer_id,
    d.region_name,
    f.txn_amount
FROM fact_txn f
LEFT JOIN dim_region d
    ON f.region_code = d.region_code
WHERE d.region_name IS NOT NULL;
""",
    """-- 客户明细(待优化)
select customer_id, customer_name, id_card_no, mobile_no
from crm_customer
where mobile_no is not null
""",
)

SQL_LINE_POOL: tuple[str, ...] = (
    "select * from customer_account where status = 'ACTIVE'",
    "SELECT a.id, b.name FROM a JOIN b ON a.id = b.id",
    "WHERE txn_date >= '2026-01-01'",
    "GROUP BY product_code, channel_code",
    "ORDER BY created_at DESC",
    "SUM(CASE WHEN status = 'SUCCESS' THEN amount ELSE 0 END)",
    "LEFT JOIN dim_region d ON f.region_code = d.region_code",
    "  and a.status = 'ACTIVE'",
    "LIMIT 100;",
    "SELECT DISTINCT customer_id FROM crm_customer_tag",
)

# ---------------------------------------------------------------------------
# Rule catalogue (includes every shape required by the scenario matrix)
# ---------------------------------------------------------------------------

RULE_DEFINITIONS: tuple[dict[str, Any], ...] = (
    {
        "rule_code": "RF02",
        "rule_name": "references.qualification",
        "rule_description": "References should be qualified when multiple tables are present.",
        "applicable_tech_stack": ["ansi", "hive", "gbase8a"],
        "source": "sqlfluff",
        "verification_method": "syntax",
        "statement_pattern": "SELECT",
        "severity_level": "MAJOR",
        "is_active": True,
    },
    {
        "rule_code": "L010",
        "rule_name": "capitalisation.keywords",
        "rule_description": "Keywords must be consistently upper case.",
        "applicable_tech_stack": ["all"],
        "source": "sqlfluff",
        "verification_method": "format",
        "statement_pattern": "ANY",
        "severity_level": "MINOR",
        "is_active": True,
    },
    {
        "rule_code": "L003",
        "rule_name": "layout.spacing",
        "rule_description": "Spacing around keywords must be consistent.",
        "applicable_tech_stack": ["ansi"],
        "source": "sqlfluff",
        "verification_method": "format",
        "statement_pattern": "ANY",
        "severity_level": "INFO",
        "is_active": True,
    },
    {
        "rule_code": "CP01",
        "rule_name": "capitalisation.identifiers",
        "rule_description": "Unquoted identifiers must be consistently capitalised.",
        "applicable_tech_stack": ["hive", "gbase8a"],
        "source": "sqlfluff",
        "verification_method": "format",
        "statement_pattern": "ANY",
        "severity_level": "MAJOR",
        "is_active": True,
    },
    {
        # Dict-shaped stack, as written by older service versions.
        "rule_code": "AM04",
        "rule_name": "ambiguous.column_count",
        "rule_description": "Queries should not produce an unknown number of columns.",
        "applicable_tech_stack": {"0": "hive", "1": "gbase8a"},
        "source": "sqlfluff",
        "verification_method": "convention",
        "statement_pattern": "SELECT",
        "severity_level": "CRITICAL",
        "is_active": True,
    },
    {
        # Catalog row with NULL severity → violations remain UNKNOWN by design.
        "rule_code": "ST05",
        "rule_name": "structure.subquery",
        "rule_description": "Subqueries in FROM clauses should be simplified.",
        "applicable_tech_stack": ["all"],
        "source": "sqlfluff",
        "verification_method": "convention",
        "statement_pattern": "SELECT",
        "severity_level": None,
        "is_active": True,
    },
    {
        # Second catalog row with NULL severity.
        "rule_code": "L044",
        "rule_name": "queries.select_star",
        "rule_description": "SELECT * obscures the result shape.",
        "applicable_tech_stack": ["ansi", "hive"],
        "source": "sqlfluff",
        "verification_method": "convention",
        "statement_pattern": "SELECT",
        "severity_level": None,
        "is_active": True,
    },
    {
        "rule_code": "CV01",
        "rule_name": "convention.terminator",
        "rule_description": "Statements must end with a semi-colon.",
        "applicable_tech_stack": ["gbase8a"],
        "source": "sqlfluff",
        "verification_method": "format",
        "statement_pattern": "ANY",
        "severity_level": "BLOCKER",
        "is_active": True,
    },
    {
        # Inactive catalog row; must never fire.
        "rule_code": "L002",
        "rule_name": "layout.tabs",
        "rule_description": "Tabs are not allowed in indentation.",
        "applicable_tech_stack": ["all"],
        "source": "sqlfluff",
        "verification_method": "format",
        "statement_pattern": "ANY",
        "severity_level": "INFO",
        "is_active": False,
    },
    {
        # Active catalog row that never fires in seeded data.
        "rule_code": "L031",
        "rule_name": "aliasing.forbid",
        "rule_description": "Avoid table aliases in single-table statements.",
        "applicable_tech_stack": ["ansi"],
        "source": "sqlfluff",
        "verification_method": "convention",
        "statement_pattern": "SELECT",
        "severity_level": "MINOR",
        "is_active": True,
    },
)

# Rule codes that appear in violations but are absent from rule_definitions.
UNMAPPED_RULE_CODES: tuple[str, ...] = ("CUSTOM01", "CUSTOM02", "CUSTOM03")

# Rules that actually fire in seeded data (mapped + active).
FIRED_RULE_CODES: tuple[str, ...] = (
    "RF02",
    "L010",
    "L003",
    "CP01",
    "AM04",
    "ST05",
    "L044",
    "CV01",
)

RULE_SEVERITY: dict[str, str | None] = {
    str(rule["rule_code"]): rule["severity_level"] for rule in RULE_DEFINITIONS
}
RULE_NAME: dict[str, str] = {
    str(rule["rule_code"]): str(rule["rule_name"]) for rule in RULE_DEFINITIONS
}
RULE_DESCRIPTIONS: dict[str, tuple[str, ...]] = {
    "RF02": (
        "Unqualified reference 'a' found in select with more than one referenced table/view.",
        "字段引用未限定表别名，多表关联时易产生歧义。",
    ),
    "L010": (
        "Keywords must be consistently upper case.",
        "关键字必须统一使用大写。",
    ),
    "L003": (
        "Expected 1 space after 'SELECT' keyword.",
        "SELECT 关键字后应有 1 个空格。",
    ),
    "CP01": (
        "Inconsistent capitalisation of unquoted identifiers.",
        "未加引号的标识符大小写不一致。",
    ),
    "AM04": (
        "Query produces an unknown number of result columns.",
        "查询结果列数不确定，建议显式列出字段。",
    ),
    "ST05": (
        "Subquery in FROM clause could be simplified.",
        "FROM 子句中的子查询可以简化。",
    ),
    "L044": (
        "Query produces an unknown number of result columns (SELECT *).",
        "检测到 SELECT *，建议显式列出字段。",
    ),
    "CV01": (
        "Statements must end with a semi-colon.",
        "语句必须以分号结尾。",
    ),
    "CUSTOM01": (
        "自定义规则：禁止使用隐式类型转换。",
        "字段与常量类型不一致，可能导致隐式转换。",
    ),
    "CUSTOM02": (
        "自定义规则：必须为分区字段添加过滤条件。",
        "分区表查询缺少分区字段过滤，存在全表扫描风险。",
    ),
    "CUSTOM03": (
        "自定义规则：禁止在 WHERE 中对字段使用函数。",
        "WHERE 条件对字段使用函数会导致索引失效。",
    ),
}

RULE_FIXABLE: dict[str, bool] = {
    "RF02": True,
    "L010": True,
    "L003": True,
    "CP01": True,
    "AM04": False,
    "ST05": False,
    "L044": True,
    "CV01": True,
    "CUSTOM01": False,
    "CUSTOM02": False,
    "CUSTOM03": False,
}

# ---------------------------------------------------------------------------
# Failure messages (≥5 per class seeded)
# ---------------------------------------------------------------------------

FAILURE_MESSAGES: dict[FailureClass, tuple[str, ...]] = {
    FailureClass.PERMANENT: (
        "超过最大重试次数(3)，任务终止",
        "SQL file not found: jobs/{job_id}/sources/missing.sql",
        "illegal dialect: db2 is not supported",
    ),
    FailureClass.LEASE_LOST: (
        "租约过期，任务被其他 Worker 回收",
        "lease lost while heartbeating",
    ),
    FailureClass.TIMEOUT: (
        "SQL 分析超时 timeout after 30s",
        "analysis timed out (soft timeout)",
    ),
    FailureClass.INFRA: (
        "NFS connection error: mount unavailable",
        "Database connection lost (OperationalError)",
    ),
    FailureClass.CANCELLED: (
        "任务已取消（Job被取消，未执行）",
        "任务已取消：Job 已取消",
    ),
    FailureClass.SKIPPED_INVALID_SQL: (
        "跳过无效的SQL文件: 文件编码不是 UTF-8",
        "跳过无效的SQL文件: 无法解析的 ZIP 内容",
    ),
    FailureClass.UNKNOWN: (
        "未知错误: analysis aborted unexpectedly",
        "未知异常: worker crashed",
    ),
}

FAILURE_CLASS_ORDER: tuple[FailureClass, ...] = (
    FailureClass.PERMANENT,
    FailureClass.LEASE_LOST,
    FailureClass.TIMEOUT,
    FailureClass.INFRA,
    FailureClass.CANCELLED,
    FailureClass.SKIPPED_INVALID_SQL,
    FailureClass.UNKNOWN,
)

# ---------------------------------------------------------------------------
# Workers (4 active / 1 silent / 2 dead / 1 stopped)
# ---------------------------------------------------------------------------

WORKER_SPECS: tuple[dict[str, Any], ...] = (
    {
        "worker_id": "worker-node-01_4102",
        "hostname": "worker-node-01",
        "pid": 4102,
        "status": "RUNNING",
        "heartbeat_offset_s": 12,
        "current_task_count": 3,
        "total_tasks_processed": 1842,
        "started_offset_s": 86_400,
        "stopped_offset_s": None,
    },
    {
        "worker_id": "worker-node-02_4118",
        "hostname": "worker-node-02",
        "pid": 4118,
        "status": "RUNNING",
        "heartbeat_offset_s": 28,
        "current_task_count": 2,
        "total_tasks_processed": 1755,
        "started_offset_s": 82_800,
        "stopped_offset_s": None,
    },
    {
        "worker_id": "worker-node-03_4136",
        "hostname": "worker-node-03",
        "pid": 4136,
        "status": "RUNNING",
        "heartbeat_offset_s": 45,
        "current_task_count": 1,
        "total_tasks_processed": 1601,
        "started_offset_s": 79_200,
        "stopped_offset_s": None,
    },
    {
        "worker_id": "worker-node-04_4140",
        "hostname": "worker-node-04",
        "pid": 4140,
        "status": "RUNNING",
        "heartbeat_offset_s": 74,
        "current_task_count": 0,
        "total_tasks_processed": 980,
        "started_offset_s": 43_200,
        "stopped_offset_s": None,
    },
    {
        "worker_id": "worker-node-05_4155",
        "hostname": "worker-node-05",
        "pid": 4155,
        "status": "RUNNING",
        "heartbeat_offset_s": 180,
        "current_task_count": 0,
        "total_tasks_processed": 640,
        "started_offset_s": 36_000,
        "stopped_offset_s": None,
    },
    {
        "worker_id": "worker-node-06_4162",
        "hostname": "worker-node-06",
        "pid": 4162,
        "status": "RUNNING",
        "heartbeat_offset_s": 1200,
        "current_task_count": 0,
        "total_tasks_processed": 512,
        "started_offset_s": 28_800,
        "stopped_offset_s": None,
    },
    {
        "worker_id": "worker-node-07_4177",
        "hostname": "worker-node-07",
        "pid": 4177,
        "status": "RUNNING",
        "heartbeat_offset_s": 1500,
        "current_task_count": 0,
        "total_tasks_processed": 477,
        "started_offset_s": 21_600,
        "stopped_offset_s": None,
    },
    {
        "worker_id": "worker-node-08_4188",
        "hostname": "worker-node-08",
        "pid": 4188,
        "status": "STOPPED",
        "heartbeat_offset_s": 7200,
        "current_task_count": 0,
        "total_tasks_processed": 305,
        "started_offset_s": 90_000,
        "stopped_offset_s": 7200,
    },
)

ACTIVE_WORKER_IDS: tuple[str, ...] = tuple(
    str(worker["worker_id"])
    for worker in WORKER_SPECS
    if worker["status"] == "RUNNING" and int(worker["heartbeat_offset_s"]) <= 90
)

# ---------------------------------------------------------------------------
# Demo upstream targets (served by DemoServiceClient, no network)
# ---------------------------------------------------------------------------

DEMO_TARGETS: tuple[dict[str, Any], ...] = (
    {
        "name": "demo-a",
        "base_url": "http://demo-a.local:8000",
        "environment": "demo",
        "state": "healthy",
    },
    {
        "name": "demo-b",
        "base_url": "http://demo-b.local:8000",
        "environment": "demo",
        "state": "warning",
    },
    {
        "name": "demo-c",
        "base_url": "http://demo-c.local:8000",
        "environment": "demo",
        "state": "unhealthy",
    },
    {
        "name": "demo-d",
        "base_url": "http://demo-d.local:8000",
        "environment": "demo",
        "state": "unreachable",
    },
)

DEMO_TARGET_STATES: dict[str, str] = {
    str(target["name"]): str(target["state"]) for target in DEMO_TARGETS
}

# ---------------------------------------------------------------------------
# Initial audit entries (written through audit_service in the seeder)
# ---------------------------------------------------------------------------

AUDIT_FIXTURES: tuple[dict[str, Any], ...] = (
    {
        "action": "demo.seed",
        "target_type": "system",
        "target_ids": [],
        "params": {"source": "seeder", "seed": 42},
        "result": "success",
        "result_detail": {"jobs": 840, "tasks": 6700, "violations": 35000},
    },
    {
        "action": "auth.login",
        "target_type": "session",
        "target_ids": ["admin"],
        "params": {"username": "admin"},
        "result": "success",
        "result_detail": {"role": "admin"},
    },
    {
        "action": "auth.login",
        "target_type": "session",
        "target_ids": ["viewer"],
        "params": {"username": "viewer"},
        "result": "failure",
        "result_detail": {"reason": "AUTH_INVALID"},
    },
    {
        "action": "failure.retry",
        "target_type": "task",
        "target_ids": ["task-demo-0001"],
        "params": {"count": 1, "operation_id": "demo-op-0001"},
        "result": "success",
        "result_detail": {"submitted": 1, "failed": 0},
    },
    {
        "action": "failure.retry",
        "target_type": "task",
        "target_ids": ["task-demo-0002", "task-demo-0003"],
        "params": {"count": 2, "operation_id": "demo-op-0002"},
        "result": "partial",
        "result_detail": {"submitted": 1, "failed": 1},
    },
    {
        "action": "job.cancel",
        "target_type": "job",
        "target_ids": ["job-demo-cancelled-01"],
        "params": {"confirm_job_id": "job-demo-cancelled-01"},
        "result": "success",
        "result_detail": {"cancelled_tasks": 6, "running_tasks": 2},
    },
    {
        "action": "job.cancel",
        "target_type": "job",
        "target_ids": ["job-demo-completed-01"],
        "params": {"confirm_job_id": "job-demo-completed-01"},
        "result": "blocked",
        "result_detail": {"reason": "CONFLICT_STATE_CHANGED"},
    },
    {
        "action": "instance.create",
        "target_type": "target",
        "target_ids": ["demo-a", "demo-b", "demo-c", "demo-d"],
        "params": {"environment": "demo"},
        "result": "success",
        "result_detail": {"created": 4},
    },
    {
        "action": "instance.check",
        "target_type": "target",
        "target_ids": ["demo-c"],
        "params": {"target": "demo-c"},
        "result": "failure",
        "result_detail": {"overall_status": "unhealthy"},
    },
    {
        "action": "settings.thresholds.update",
        "target_type": "settings",
        "target_ids": ["queue"],
        "params": {"claimable_warn": 100, "oldest_pending_warn_s": 900},
        "result": "success",
        "result_detail": {"changed": 2},
    },
    {
        "action": "users.create",
        "target_type": "user",
        "target_ids": ["viewer"],
        "params": {"username": "viewer", "role": "viewer"},
        "result": "success",
        "result_detail": {"user_id": 2},
    },
    {
        "action": "integrity.run",
        "target_type": "integrity",
        "target_ids": [],
        "params": {"triggered_by": "admin"},
        "result": "success",
        "result_detail": {"checks": 7, "anomalies": 11},
    },
    {
        "action": "playground.check",
        "target_type": "playground",
        "target_ids": [],
        "params": {"dialect": "hive", "line_count": 12},
        "result": "success",
        "result_detail": {"violations": 5},
    },
    {
        "action": "export.html",
        "target_type": "job",
        "target_ids": ["job-demo-large-01"],
        "params": {"format": "html"},
        "result": "failure",
        "result_detail": {"reason": "EXPORT_GENERATION_FAILED", "files": 121},
    },
)

# Kept for callers that want to reference the playground endpoint symbol.
PLAYGROUND_CHECK_PATH = SQL_CHECK_PATH

__all__ = [
    "ACTIVE_WORKER_IDS",
    "AUDIT_FIXTURES",
    "BOC_BATCHES",
    "BOC_TASK_PREFIXES",
    "DEMO_TARGETS",
    "DEMO_TARGET_STATES",
    "DIALECTS",
    "FAILURE_CLASS_ORDER",
    "FAILURE_MESSAGES",
    "FIRED_RULE_CODES",
    "PLAYGROUND_CHECK_PATH",
    "PRODUCTS",
    "RULE_DEFINITIONS",
    "RULE_DESCRIPTIONS",
    "RULE_FIXABLE",
    "RULE_NAME",
    "RULE_SEVERITY",
    "SQL_LINE_POOL",
    "SQL_SNIPPETS",
    "UNMAPPED_RULE_CODES",
    "USERS",
    "WORKER_SPECS",
]
