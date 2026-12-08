"""Repository bundle for the console SQLite store."""

from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy.engine import Engine

from .audit import AuditRepo
from .diagnostics import DiagnosticsRepo
from .operations import OperationsRepo
from .read_model import ReadModelRepo
from .rollups import RollupsRepo
from .sessions import SessionsRepo
from .settings import SettingsRepo
from .targets import TargetsRepo
from .users import UsersRepo
from .views import ViewsRepo


@dataclass(frozen=True, slots=True)
class Repos:
    users: UsersRepo
    sessions: SessionsRepo
    audit: AuditRepo
    targets: TargetsRepo
    read_model: ReadModelRepo
    rollups: RollupsRepo
    views: ViewsRepo
    diagnostics: DiagnosticsRepo
    operations: OperationsRepo
    settings: SettingsRepo

    @classmethod
    def from_engine(cls, engine: Engine) -> Repos:
        return cls(
            users=UsersRepo(engine),
            sessions=SessionsRepo(engine),
            audit=AuditRepo(engine),
            targets=TargetsRepo(engine),
            read_model=ReadModelRepo(engine),
            rollups=RollupsRepo(engine),
            views=ViewsRepo(engine),
            diagnostics=DiagnosticsRepo(engine),
            operations=OperationsRepo(engine),
            settings=SettingsRepo(engine),
        )


__all__ = [
    "AuditRepo",
    "DiagnosticsRepo",
    "OperationsRepo",
    "ReadModelRepo",
    "Repos",
    "RollupsRepo",
    "SessionsRepo",
    "SettingsRepo",
    "TargetsRepo",
    "UsersRepo",
    "ViewsRepo",
]
