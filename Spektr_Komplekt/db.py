"""Слой подключений к MySQL (coordinator) и MS SQL Server (RqSql).

Использует настройки подключения из корневого Options.py и данные
авторизованного пользователя из Authorization.Login.LoginUser.
"""

from __future__ import annotations

from contextlib import contextmanager
from typing import Any, Iterator

from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine

try:
    from Options import get_connection_string, get_MSSQL_connection_string
except ImportError:  # pragma: no cover - fallback при запуске тестов в изоляции
    def get_connection_string() -> str:
        return ""

    def get_MSSQL_connection_string() -> str:
        return ""


_mysql_engine: Engine | None = None
_mssql_engine: Engine | None = None


def get_mysql_engine() -> Engine:
    global _mysql_engine
    if _mysql_engine is None:
        conn_str = get_connection_string()
        if not conn_str:
            raise RuntimeError("Не задана строка подключения MySQL в Options.py")
        _mysql_engine = create_engine(conn_str, pool_pre_ping=True, pool_recycle=1800)
    return _mysql_engine


def get_mssql_engine() -> Engine:
    global _mssql_engine
    if _mssql_engine is None:
        conn_str = get_MSSQL_connection_string()
        if not conn_str:
            raise RuntimeError("Не задана строка подключения MSSQL (RqSql) в Options.py")
        _mssql_engine = create_engine(conn_str, pool_pre_ping=True)
    return _mssql_engine


@contextmanager
def mysql_conn() -> Iterator[Any]:
    with get_mysql_engine().connect() as conn:
        yield conn


@contextmanager
def mssql_conn() -> Iterator[Any]:
    with get_mssql_engine().connect() as conn:
        yield conn


def fetch_all(engine_kind: str, sql: str, params: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    ctx = mysql_conn() if engine_kind == "mysql" else mssql_conn()
    with ctx as conn:
        res = conn.execute(text(sql), params or {})
        return [dict(row) for row in res.mappings().all()]


def fetch_one(engine_kind: str, sql: str, params: dict[str, Any] | None = None) -> dict[str, Any] | None:
    ctx = mysql_conn() if engine_kind == "mysql" else mssql_conn()
    with ctx as conn:
        res = conn.execute(text(sql), params or {})
        row = res.mappings().first()
        return dict(row) if row is not None else None


def execute_stmt(engine_kind: str, sql: str, params: dict[str, Any] | None = None) -> int:
    ctx = mysql_conn() if engine_kind == "mysql" else mssql_conn()
    with ctx as conn:
        res = conn.execute(text(sql), params or {})
        conn.commit()
        return int(res.rowcount or 0)


def insert_and_get_id(engine_kind: str, sql: str, params: dict[str, Any] | None = None) -> int:
    ctx = mysql_conn() if engine_kind == "mysql" else mssql_conn()
    with ctx as conn:
        res = conn.execute(text(sql), params or {})
        conn.commit()
        return int(res.lastrowid or 0)


def get_current_user_context() -> dict[str, Any]:
    """Возвращает данные вошедшего пользователя из Authorization.Login.LoginUser."""
    login = "operator"
    full_name = "Оператор"
    login_id = 0
    try:
        from Authorization.Login import LoginUser

        if getattr(LoginUser, "login", None):
            items = LoginUser.login
            if len(items) > 0 and items[0]:
                login = str(items[0]).strip()
            if len(items) >= 6:
                full_name = f"{items[3]} {items[5]} {items[4]}".strip() or login
            elif len(items) >= 4:
                full_name = str(items[3]).strip() or login
        # Пробуем получить числовой ID из таблицы пользователи по Name
        if login and login != "operator":
            row = fetch_one(
                "mysql",
                "SELECT ID FROM `пользователи` WHERE Name = :name LIMIT 1",
                {"name": login},
            )
            if row and row.get("ID") is not None:
                login_id = int(row["ID"])
    except Exception:
        pass
    return {
        "login": login,
        "full_name": full_name,
        "login_id": login_id,
    }
