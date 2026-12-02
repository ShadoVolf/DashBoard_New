"""Слой подключений к MySQL (coordinator) и MS SQL Server (RqSql).

Использует настройки подключения из корневого Options.py и данные
авторизованного пользователя из Authorization.Login.LoginUser.
"""

from __future__ import annotations

from contextlib import contextmanager
from typing import Any, Iterable, Iterator, TypeVar

from sqlalchemy import bindparam, create_engine, text
from sqlalchemy.engine import Engine

try:
    from Options import get_connection_string, get_MSSQL_connection_string
except ImportError:  # pragma: no cover - fallback при запуске тестов в изоляции
    def get_connection_string() -> str:
        return ""

    def get_MSSQL_connection_string() -> str:
        return ""


T = TypeVar("T")

_mysql_engine: Engine | None = None
_mssql_engine: Engine | None = None


def chunked(items: Iterable[T], size: int = 500) -> Iterator[list[T]]:
    """Разбивает коллекцию на чанки для безопасных SQL IN/CASE операций."""
    buf: list[T] = []
    for item in items:
        buf.append(item)
        if len(buf) >= size:
            yield buf
            buf = []
    if buf:
        yield buf


def _prepare_stmt(stmt_or_sql: Any, expanding_lists: dict[str, Any] | None = None) -> Any:
    stmt = text(stmt_or_sql) if isinstance(stmt_or_sql, str) else stmt_or_sql
    if expanding_lists:
        bind_defs = [
            bindparam(key, expanding=True)
            for key, val in expanding_lists.items()
            if isinstance(val, (list, tuple, set))
        ]
        if bind_defs:
            stmt = stmt.bindparams(*bind_defs)
    return stmt


def expand_sql(sql: str, *expanding_keys: str) -> Any:
    """Создаёт SQLAlchemy text() с expanding=True bindparam для векторизованных IN :key."""
    stmt = text(sql)
    if expanding_keys:
        stmt = stmt.bindparams(*(bindparam(k, expanding=True) for k in expanding_keys))
    return stmt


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


@contextmanager
def tx_conn(engine_kind: str) -> Iterator[Any]:
    """Открывает атомарную транзакцию SQLAlchemy Core (engine.begin())."""
    engine = get_mysql_engine() if engine_kind == "mysql" else get_mssql_engine()
    with engine.begin() as conn:
        yield conn


@contextmanager
def mysql_tx() -> Iterator[Any]:
    with tx_conn("mysql") as conn:
        yield conn


@contextmanager
def mssql_tx() -> Iterator[Any]:
    with tx_conn("mssql") as conn:
        yield conn


def fetch_all(
    engine_kind: str,
    stmt_or_sql: Any,
    params: dict[str, Any] | None = None,
    conn: Any = None,
) -> list[dict[str, Any]]:
    stmt = _prepare_stmt(stmt_or_sql, params if isinstance(stmt_or_sql, str) else None)
    if conn is not None:
        res = conn.execute(stmt, params or {}) if params is not None or isinstance(stmt_or_sql, str) else conn.execute(stmt)
        return [dict(row) for row in res.mappings().all()]
    ctx = mysql_conn() if engine_kind == "mysql" else mssql_conn()
    with ctx as local_conn:
        res = local_conn.execute(stmt, params or {}) if params is not None or isinstance(stmt_or_sql, str) else local_conn.execute(stmt)
        return [dict(row) for row in res.mappings().all()]


def fetch_one(
    engine_kind: str,
    stmt_or_sql: Any,
    params: dict[str, Any] | None = None,
    conn: Any = None,
) -> dict[str, Any] | None:
    stmt = _prepare_stmt(stmt_or_sql, params if isinstance(stmt_or_sql, str) else None)
    if conn is not None:
        res = conn.execute(stmt, params or {}) if params is not None or isinstance(stmt_or_sql, str) else conn.execute(stmt)
        row = res.mappings().first()
        return dict(row) if row is not None else None
    ctx = mysql_conn() if engine_kind == "mysql" else mssql_conn()
    with ctx as local_conn:
        res = local_conn.execute(stmt, params or {}) if params is not None or isinstance(stmt_or_sql, str) else local_conn.execute(stmt)
        row = res.mappings().first()
        return dict(row) if row is not None else None


def execute_stmt(
    engine_kind: str,
    stmt_or_sql: Any,
    params: dict[str, Any] | None = None,
    conn: Any = None,
) -> int:
    stmt = _prepare_stmt(stmt_or_sql, params if isinstance(stmt_or_sql, str) else None)
    if conn is not None:
        res = conn.execute(stmt, params or {}) if params is not None or isinstance(stmt_or_sql, str) else conn.execute(stmt)
        return int(res.rowcount or 0)
    with tx_conn(engine_kind) as local_conn:
        res = local_conn.execute(stmt, params or {}) if params is not None or isinstance(stmt_or_sql, str) else local_conn.execute(stmt)
        return int(res.rowcount or 0)


def execute_batch(
    engine_kind: str,
    stmt_or_sql: Any,
    params_list: list[dict[str, Any]],
    conn: Any = None,
) -> int:
    """Выполняет пакетный INSERT/UPDATE в одной транзакции (executemany / Core bulk)."""
    if not params_list:
        return 0
    stmt = text(stmt_or_sql) if isinstance(stmt_or_sql, str) else stmt_or_sql
    if conn is not None:
        res = conn.execute(stmt, params_list)
        return int(res.rowcount or 0)
    with tx_conn(engine_kind) as local_conn:
        res = local_conn.execute(stmt, params_list)
        return int(res.rowcount or 0)


def insert_and_get_id(
    engine_kind: str,
    stmt_or_sql: Any,
    params: dict[str, Any] | None = None,
    conn: Any = None,
) -> int:
    stmt = _prepare_stmt(stmt_or_sql, params if isinstance(stmt_or_sql, str) else None)
    if conn is not None:
        res = conn.execute(stmt, params or {}) if params is not None or isinstance(stmt_or_sql, str) else conn.execute(stmt)
        return int(res.lastrowid or 0)
    with tx_conn(engine_kind) as local_conn:
        res = local_conn.execute(stmt, params or {}) if params is not None or isinstance(stmt_or_sql, str) else local_conn.execute(stmt)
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
