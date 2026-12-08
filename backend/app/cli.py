"""Operator CLI: create-admin, backup, verify-audit, seed-demo, rebuild-rollups.

Usage inside the container::

    python -m app.cli create-admin --username admin
    python -m app.cli backup --out /data/backup/console.db
    python -m app.cli verify-audit
    python -m app.cli seed-demo
    python -m app.cli rebuild-rollups --days 90
"""

from __future__ import annotations

import argparse
import getpass
import json
import sqlite3
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from sqlalchemy.engine import make_url

from .api.security import hash_password, normalize_username, validate_new_password
from .config import Settings, get_settings
from .demo.seeder import seed_demo
from .errors import OpsError
from .services.audit_service import AuditService
from .services.bootstrap import ensure_bootstrap_admin
from .services.rollup_service import RollupService
from .store import Repos, check_store_health, create_console_engine, init_console_store


def _open_store(settings: Settings) -> tuple[Any, Repos]:
    engine = create_console_engine(settings.resolved_console_database_url)
    init_console_store(engine)
    health = check_store_health(engine)
    if not health.ok:
        raise SystemExit(f"console store is not healthy: {health.error}")
    return engine, Repos.from_engine(engine)


def _print(payload: dict[str, Any]) -> None:
    print(json.dumps(payload, ensure_ascii=False, indent=2, default=str))


def _cmd_create_admin(settings: Settings, args: argparse.Namespace) -> int:
    username = normalize_username(args.username)
    if not username:
        print("ERROR: invalid username", file=sys.stderr)
        return 2
    password = args.password
    if not password:
        if not sys.stdin.isatty():
            print("ERROR: --password is required in non-interactive mode", file=sys.stderr)
            return 2
        password = getpass.getpass("Password: ")
        confirm = getpass.getpass("Confirm password: ")
        if password != confirm:
            print("ERROR: passwords do not match", file=sys.stderr)
            return 2
    try:
        validate_new_password(password)
    except OpsError as exc:
        print(f"ERROR: {exc.message}", file=sys.stderr)
        return 2
    engine, repos = _open_store(settings)
    try:
        existing = repos.users.get_by_username(username)
        if existing is not None and not args.force:
            print(
                f"ERROR: user {username!r} already exists (use --force to reset)",
                file=sys.stderr,
            )
            return 2
        if existing is not None:
            repos.users.set_password(int(existing["id"]), hash_password(password))
            repos.users.update(int(existing["id"]), role=args.role)
            user = repos.users.get_by_id(int(existing["id"]))
            created = False
        else:
            user = repos.users.create(
                username,
                hash_password(password),
                args.role,
                display_name=args.display_name or username,
                must_change_password=False,
            )
            created = True
        _print(
            {
                "ok": True,
                "created": created,
                "username": username,
                "role": user.get("role") if user else args.role,
                "user_id": user.get("id") if user else None,
            }
        )
        return 0
    finally:
        engine.dispose()


def _cmd_backup(settings: Settings, args: argparse.Namespace) -> int:
    url = make_url(settings.resolved_console_database_url)
    if url.get_backend_name() != "sqlite" or not url.database:
        print("ERROR: console database is not a SQLite file", file=sys.stderr)
        return 2
    source_path = Path(url.database).expanduser()
    if not source_path.is_file():
        print(f"ERROR: console database not found: {source_path}", file=sys.stderr)
        return 2
    destination = Path(args.out).expanduser()
    destination.parent.mkdir(parents=True, exist_ok=True)
    source = sqlite3.connect(str(source_path))
    target = sqlite3.connect(str(destination))
    try:
        source.backup(target)
    finally:
        target.close()
        source.close()
    size = destination.stat().st_size
    _print({"ok": True, "backup": str(destination), "bytes": size})
    return 0


def _cmd_verify_audit(settings: Settings, _args: argparse.Namespace) -> int:
    engine, repos = _open_store(settings)
    try:
        verification = AuditService(repos.audit).verify_chain()
        _print({"ok": verification.ok, **verification.to_dict()})
        return 0 if verification.ok else 1
    finally:
        engine.dispose()


def _cmd_seed_demo(settings: Settings, _args: argparse.Namespace) -> int:
    if not settings.demo_mode:
        print("ERROR: OPS_DEMO_MODE=true is required for seed-demo", file=sys.stderr)
        return 2
    settings.demo_dir.mkdir(parents=True, exist_ok=True)
    engine, repos = _open_store(settings)
    try:
        ensure_bootstrap_admin(settings, repos)
        summary = seed_demo(settings, engine)
        _print({"ok": True, "seed": summary.to_dict()})
        return 0
    finally:
        engine.dispose()


def _cmd_rebuild_rollups(settings: Settings, args: argparse.Namespace) -> int:
    engine, repos = _open_store(settings)
    try:
        result = RollupService(settings, repos).rebuild(days=int(args.days))
        _print({"ok": True, **result})
        return 0
    finally:
        engine.dispose()


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m app.cli")
    subparsers = parser.add_subparsers(dest="command", required=True)

    create = subparsers.add_parser("create-admin", help="create or reset an admin user")
    create.add_argument("--username", required=True)
    create.add_argument("--password", default=None)
    create.add_argument("--display-name", default=None)
    create.add_argument("--role", default="admin", choices=["viewer", "operator", "admin"])
    create.add_argument("--force", action="store_true")
    create.set_defaults(handler=_cmd_create_admin)

    backup = subparsers.add_parser("backup", help="online SQLite backup")
    backup.add_argument("--out", required=True)
    backup.set_defaults(handler=_cmd_backup)

    verify = subparsers.add_parser("verify-audit", help="verify the audit hash chain")
    verify.set_defaults(handler=_cmd_verify_audit)

    seed = subparsers.add_parser("seed-demo", help="seed demo data (demo mode only)")
    seed.set_defaults(handler=_cmd_seed_demo)

    rebuild = subparsers.add_parser("rebuild-rollups", help="recompute T2 rollups")
    rebuild.add_argument("--days", type=int, default=90)
    rebuild.set_defaults(handler=_cmd_rebuild_rollups)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    settings = get_settings()
    handler = args.handler
    return int(handler(settings, args))


if __name__ == "__main__":
    raise SystemExit(main())
