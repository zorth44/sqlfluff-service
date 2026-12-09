"""Unit tests: classifier, severity, clock rules, parser, CSV guard, SSRF, audit chain."""

from __future__ import annotations

import socket
from datetime import datetime

import pytest
import sqlalchemy as sa

from app.api.security import hash_password, verify_password
from app.clock import (
    compute_skew_canary,
    lease_remaining_s,
    processing_ms,
    queue_wait_ms,
)
from app.constants import SEVERITY_ORDER
from app.domain.csv_export import encode_csv, sanitize_cell
from app.domain.enums import FailureClass
from app.domain.failure_classifier import classify_failure
from app.domain.playground_parser import parse_playground_response
from app.domain.severity import (
    blocking_count,
    severity_counts,
    severity_rank,
    sorted_levels,
    total_violations,
)
from app.services.audit_service import AuditActor, AuditService
from app.store import Repos, create_console_engine, init_console_store
from app.store.models import audit_log
from app.upstream.ssrf import (
    SSRFError,
    TargetPolicy,
    normalize_base_url,
    validate_target_url,
)


@pytest.mark.parametrize(
    ("message", "last_error", "status", "attempts", "expected"),
    [
        ("跳过无效的SQL文件: bad encoding", None, "FAILURE", 1, FailureClass.SKIPPED_INVALID_SQL),
        ("任务已取消（Job被取消）", None, "FAILURE", 1, FailureClass.CANCELLED),
        ("租约过期", None, "FAILURE", 1, FailureClass.LEASE_LOST),
        ("Lease expired while running", None, "FAILURE", 1, FailureClass.LEASE_LOST),
        ("超过最大重试次数", None, "FAILURE", 4, FailureClass.PERMANENT),
        ("SQL file not found", None, "FAILURE", 1, FailureClass.PERMANENT),
        ("illegal dialect: xor", None, "FAILURE", 1, FailureClass.PERMANENT),
        ("无效方言", None, "FAILURE", 1, FailureClass.PERMANENT),
        ("timeout after 30s", None, "FAILURE", 1, FailureClass.TIMEOUT),
        ("执行超时", None, "FAILURE", 1, FailureClass.TIMEOUT),
        ("database connection reset", None, "FAILURE", 1, FailureClass.INFRA),
        ("NFS mount missing", None, "FAILURE", 1, FailureClass.INFRA),
        (None, "worker died", "FAILURE", 1, FailureClass.UNKNOWN),
        ("mystery", None, "FAILURE", 4, FailureClass.PERMANENT),
        ("mystery", None, "SUCCESS", 4, FailureClass.UNKNOWN),
        ("跳过无效的SQL文件 timeout", None, "FAILURE", 1, FailureClass.SKIPPED_INVALID_SQL),
        ("任务已取消 lease 过期", None, "FAILURE", 1, FailureClass.CANCELLED),
    ],
)
def test_failure_classifier_table(
    message: str | None,
    last_error: str | None,
    status: str,
    attempts: int,
    expected: FailureClass,
) -> None:
    assert classify_failure(message, last_error, status=status, attempt_count=attempts) is expected


def test_severity_order_and_counts() -> None:
    assert SEVERITY_ORDER == ("BLOCKER", "CRITICAL", "MAJOR", "MINOR", "INFO", "UNKNOWN")
    assert severity_rank("BLOCKER") < severity_rank("CRITICAL") < severity_rank("MAJOR")
    assert severity_rank("MINOR") < severity_rank("INFO") < severity_rank("UNKNOWN")
    assert severity_rank(None) == severity_rank("UNKNOWN")
    assert severity_rank("not-a-level") == severity_rank("UNKNOWN")
    assert sorted_levels(["INFO", "BLOCKER", "MAJOR"]) == ["BLOCKER", "MAJOR", "INFO"]
    counts = severity_counts(
        info=1, minor=2, major=3, blocker=4, critical=5, unknown=6, appealed=7, unmapped=8
    )
    assert counts["blocking"] == blocking_count(4, 5) == 9
    assert total_violations(counts) == 21
    assert total_violations({"critical_violations": 99, "major": 2}) == 2


def test_clock_rules_never_use_finished_minus_started() -> None:
    started = datetime(2026, 1, 1, 10, 0, 0)
    updated = datetime(2026, 1, 1, 10, 0, 5)
    finished = datetime(2026, 1, 1, 10, 0, 4)
    created = datetime(2026, 1, 1, 9, 59, 0)
    assert processing_ms(updated, started) == 5000
    assert processing_ms(finished, started) == 4000  # the helper uses its arguments
    assert queue_wait_ms(started, created) == 60_000
    assert lease_remaining_s(datetime(2026, 1, 1, 10, 1, 0), started) == 60
    assert lease_remaining_s(None, started) is None
    ok = compute_skew_canary([1.0, 2.0, 3.0])
    assert ok.verdict == "ok"
    skew = compute_skew_canary([130.0, 140.0])
    assert skew.verdict == "skew_detected"
    negative = compute_skew_canary([1.0], negative_durations=1)
    assert negative.verdict == "skew_detected"
    unknown = compute_skew_canary([])
    assert unknown.verdict == "unknown"


def test_playground_parser_keeps_description_commas() -> None:
    payload = {
        "violations": [
            {
                "line_no": 3,
                "code": "L001,L002",
                "rule": "layout.spacing,layout.commas",
                "severity_level": "null,MAJOR",
                "description": "first, second, third",
                "line_pos": "1,2",
            }
        ]
    }
    parsed = parse_playground_response(payload, dialect="hive", elapsed_ms=12)
    assert parsed.line_count == 3
    line = parsed.lines[0]
    assert line.codes == ("L001", "L002")
    assert line.rules == ("layout.spacing", "layout.commas")
    assert line.severity_levels == (None, "MAJOR")
    assert line.description_merged == "first, second, third"
    assert parsed.parse_warnings == []


def test_playground_parser_warns_on_length_mismatch_and_merges() -> None:
    payload = {
        "violations": [
            {"line_no": 1, "code": "L001,L002", "rule": "x", "severity_level": "MAJOR"},
            {"line_no": 1, "code": "L003", "rule": "y", "severity_level": "null",
             "description": "second"},
        ]
    }
    parsed = parse_playground_response(payload, dialect="gbase8a")
    assert parsed.parse_warnings, parsed.parse_warnings
    assert len(parsed.lines) == 1
    line = parsed.lines[0]
    assert next(iter(line.codes)) == "L001,L002"
    assert "second" in line.description_merged


def test_csv_injection_guard_and_bom() -> None:
    assert sanitize_cell("=SUM(A1:A2)") == "'=SUM(A1:A2)"
    assert sanitize_cell("+1") == "'+1"
    assert sanitize_cell("-1") == "'-1"
    assert sanitize_cell("@cmd") == "'@cmd"
    assert sanitize_cell(True) == "true"
    assert sanitize_cell(None) == ""
    document = encode_csv(("a", "b"), [("=1+1", "ok")])
    assert document.startswith(b"\xef\xbb\xbf")
    assert b"'=1+1" in document


def test_password_hashing_roundtrip() -> None:
    encoded = hash_password("correct horse battery staple")
    assert encoded.startswith("scrypt$")
    assert verify_password("correct horse battery staple", encoded)
    assert not verify_password("wrong", encoded)


def test_ssrf_target_policy() -> None:
    private_policy = TargetPolicy(allow_private=True)
    pinned = validate_target_url("http://10.1.2.3:8080", private_policy)
    assert pinned.resolved_ip == "10.1.2.3"
    assert pinned.build_url("/api/v1/health", {"job_id": "j"}) == (
        "http://10.1.2.3:8080/api/v1/health?job_id=j"
    )
    with pytest.raises(SSRFError):
        validate_target_url("http://169.254.169.254/", private_policy)
    with pytest.raises(SSRFError):
        validate_target_url("http://10.1.2.3/", TargetPolicy(allow_private=False))
    with pytest.raises(SSRFError):
        validate_target_url("http://user:pass@10.1.2.3/", private_policy)
    with pytest.raises(SSRFError):
        validate_target_url("http://10.1.2.3/base?x=1", private_policy)
    with pytest.raises(SSRFError):
        validate_target_url("ftp://10.1.2.3/", private_policy)
    allowlisted = TargetPolicy(
        allow_private=True, allowlist_hosts=frozenset({"sqlfluff-a.intra"})
    )
    resolved = validate_target_url(
        "http://sqlfluff-a.intra",
        allowlisted,
        resolver=lambda _host, _port: ["10.0.0.9"],
    )
    assert resolved.hostname == "sqlfluff-a.intra"
    with pytest.raises(SSRFError):
        validate_target_url(
            "http://sqlfluff-b.intra",
            allowlisted,
            resolver=lambda _host, _port: ["10.0.0.10"],
        )


def test_ssrf_normalizes_pasted_urls_and_relaxes_intranet() -> None:
    assert normalize_base_url(" http://10.1.2.3:8000/ ") == "http://10.1.2.3:8000"
    assert (
        normalize_base_url("http://10.1.2.3:8000/api/v1/health/")
        == "http://10.1.2.3:8000"
    )
    assert normalize_base_url("http://10.1.2.3:8000/api/v1") == "http://10.1.2.3:8000"

    policy = TargetPolicy(allow_private=True)
    pinned = validate_target_url(" http://10.1.2.3:8000/api/v1/health/ ", policy)
    assert pinned.base_url == "http://10.1.2.3:8000"
    assert pinned.build_url("/api/v1/health") == "http://10.1.2.3:8000/api/v1/health"

    # Link-local intranet addresses are allowed; the metadata endpoint is not.
    link_local = validate_target_url("http://169.254.10.10:8000", policy)
    assert link_local.resolved_ip == "169.254.10.10"
    with pytest.raises(SSRFError):
        validate_target_url("http://169.254.169.254", policy)

    # Hosts-file/container names may not resolve at validation time; in
    # offline-intranet mode the connection is attempted directly instead.
    def _unresolvable(_host: str, _port: int) -> list[str]:
        raise socket.gaierror("name not known")

    fallback = validate_target_url(
        "http://sqlfluff-service:8000", policy, resolver=_unresolvable
    )
    assert fallback.hostname == "sqlfluff-service"
    assert fallback.resolved_ip == "sqlfluff-service"
    assert fallback.build_url("/api/v1/health") == (
        "http://sqlfluff-service:8000/api/v1/health"
    )
    with pytest.raises(SSRFError):
        validate_target_url(
            "http://sqlfluff-service:8000",
            TargetPolicy(allow_private=False),
            resolver=_unresolvable,
        )


def test_audit_hash_chain_and_tamper_detection() -> None:
    engine = create_console_engine("sqlite://")
    init_console_store(engine)
    service = AuditService(Repos.from_engine(engine).audit)
    actor = AuditActor(
        actor_id=None, actor_name="tester", actor_role="admin", auth_mode="local"
    )
    for index in range(3):
        service.write(
            actor=actor,
            action="test.action",
            target_type="system",
            target_ids=[index],
            params={"n": index},
            result="success",
            request_id=f"req-{index}",
        )
    verification = service.verify_chain()
    assert verification.ok and verification.checked == 3
    # The append-only triggers block ordinary tampering...
    with pytest.raises(sa.exc.IntegrityError), engine.begin() as conn:
        conn.execute(
            sa.update(audit_log)
            .where(audit_log.c.id == 2)
            .values(params_json='{"n":999}')
        )
    # ...but chain verification still detects an attacker who drops them.
    with engine.begin() as conn:
        conn.exec_driver_sql("DROP TRIGGER audit_no_update")
        conn.execute(
            sa.update(audit_log)
            .where(audit_log.c.id == 2)
            .values(params_json='{"n":999}')
        )
    broken = service.verify_chain()
    assert not broken.ok
    assert broken.first_bad_id == 2
    engine.dispose()
