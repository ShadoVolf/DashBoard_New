"""Сервис взаимодействия с БД RQ (MS SQL Server RqSql) и серверной логикой Спектр.

Полный перенос серверных команд Java-приложения (Main / Servers.Apps.Send -> "Spektr")
и классов MSK.RQ.Data / Nomenklatura.RQ.Data / Opr.Spektr.Spektr_RQ в чистый Python:
  - getCount_100        (остаток резонаторов в накопителе, код операции 100)
  - WriteMSKBlocks      (списание блоков МСК в накопителе RQ)
  - WriteBlocksCancel   (отмена списания блоков по ID комплекта)
  - TestMSKRQ           (проверка остатка и закрытие пустой МСК в архив)
  - isClose             (проверка статуса закрытия МСК)
  - CloseCancel         (отмена закрытия МСК)
  - getCloseMskByDate   (список закрытых МСК из MySQL Spektr_MSK_Archive за период)
  - GETNominalCode      (код и обозначение номинала МСК)
  - Blocks              (карта номиналов -> типы фильтров из Spektr_Blocks)
  - Log                 (журналирование действий оператора)
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import (
    and_,
    column,
    insert as sa_insert,
    select as sa_select,
    table,
    update as sa_update,
)

from Spektr_Komplekt.db import (
    chunked,
    execute_batch,
    execute_stmt,
    expand_sql,
    fetch_all,
    fetch_one,
    get_current_user_context,
    mssql_tx,
    mysql_tx,
)

T_SPEKTR_RQ_LOG = table(
    "Spektr_RQ_Log",
    column("ID"),
    column("Komplekt_ID"),
    column("MSK"),
    column("Count"),
    column("Numbers"),
    column("Status"),
    column("Operator"),
    column("CreatedAt"),
)

T_SPEKTR_MSK_ARCHIVE = table(
    "Spektr_MSK_Archive",
    column("ID"),
    column("MSK"),
    column("CloseDate"),
    column("Status"),
    column("Operator"),
)

T_SPEKTR_LOG = table(
    "Spektr_Log",
    column("ID"),
    column("Message"),
    column("UserLogin"),
    column("CreatedAt"),
)

T_SPEKTR_MSK_REF = table(
    "Spektr_MSK",
    column("MSK"),
    column("Count"),
)



def _fmt_nom_key(val: Any) -> str:
    try:
        num = float(val)
        if num.is_integer():
            return str(int(num))
        return f"{num:.3f}".rstrip("0").rstrip(".")
    except Exception:
        return str(val or "").strip()


def _fmt_dt(val: Any) -> str:
    if val is None:
        return ""
    if hasattr(val, "strftime"):
        return val.strftime("%Y-%m-%d %H:%M:%S")
    return str(val)


class SpektrRQService:
    """Реализация серверного протокола Спектр напрямую через SQL (MySQL + RqSql)."""

    def __init__(self) -> None:
        self.last_error: str | None = None
        self._tracking_tables_ready: bool = False

    # ------------------------------------------------------------------
    # Справочники RQ ([МСК], [Номенклатура])
    # ------------------------------------------------------------------

    def get_msk_code(self, msk_real: str) -> str:
        row = fetch_one(
            "mssql",
            "SELECT [мск] FROM [МСК] WHERE [мскРеал] = :msk",
            {"msk": str(msk_real).strip()},
        )
        return str(row["мск"]) if row and row.get("мск") is not None else ""

    def get_msk_codes_batch(self, msk_reals: list[str]) -> dict[str, str]:
        """Пакетно возвращает карту {мскРеал -> мск} за 1 SQL-запрос."""
        unique = sorted({str(m).strip() for m in msk_reals if str(m).strip()})
        if not unique:
            return {}
        code_map: dict[str, str] = {}
        stmt = expand_sql("SELECT [мск], [мскРеал] FROM [МСК] WHERE [мскРеал] IN :msks", "msks")
        for chunk in chunked(unique, 500):
            rows = fetch_all("mssql", stmt, {"msks": chunk})
            for r in rows:
                real_k = str(r.get("мскРеал") or "").strip()
                code_v = r.get("мск")
                if real_k and code_v is not None:
                    code_map[real_k] = str(code_v)
        return code_map

    def get_msk_real(self, msk_code: str) -> str:
        row = fetch_one(
            "mssql",
            "SELECT [мскРеал] FROM [МСК] WHERE [мск] = :code",
            {"code": str(msk_code).strip()},
        )
        return str(row["мскРеал"]) if row and row.get("мскРеал") is not None else ""

    def get_msk_options(self, msk_real: str) -> dict[str, Any]:
        row = fetch_one(
            "mssql",
            """
            SELECT [мск], [мскРеал], [НагрузочнаяЕмкость], [Участок], [Поларис],
                   [КодНоменклатуры], [примечания], [ПМИ], [код Заказа]
            FROM [МСК]
            WHERE [мскРеал] = :msk
            """,
            {"msk": str(msk_real).strip()},
        )
        return row or {}

    def get_nomenklatura_by_id(self, nom_id: str | int) -> dict[str, Any]:
        row = fetch_one(
            "mssql",
            """
            SELECT [номенклатура], [наименование], [частота]
            FROM [Номенклатура]
            WHERE [номенклатура] = :nom_id
            """,
            {"nom_id": str(nom_id).strip()},
        )
        return row or {}

    def get_nomenklatura_code(self, nom_name: str) -> str:
        row = fetch_one(
            "mssql",
            "SELECT [номенклатура] FROM [Номенклатура] WHERE [наименование] = :name",
            {"name": str(nom_name).strip()},
        )
        return str(row["номенклатура"]) if row and row.get("номенклатура") is not None else ""

    def get_nominal_code(self, msk_real: str) -> str:
        """Аналог команды GETNominalCode (Data.getNominalCode)."""
        try:
            opts = self.get_msk_options(msk_real)
            nom_id = opts.get("КодНоменклатуры")
            if nom_id is None:
                return ""
            nom = self.get_nomenklatura_by_id(nom_id)
            if not nom:
                return str(nom_id)
            name = str(nom.get("наименование") or "").strip()
            freq = str(nom.get("частота") or "").strip()
            if name and freq:
                return f"{name} ({freq} кГц) [{nom_id}]"
            return name or str(nom_id)
        except Exception as exc:
            print(f"[SpektrRQService.get_nominal_code] warning: {exc}")
            return ""

    # ------------------------------------------------------------------
    # Операции накопителя (код 100), списание и возврат блоков
    # ------------------------------------------------------------------

    def get_count_100(self, msk_real: str) -> int:
        """Аналог getCount_100 / Spektr_RQ.getCount: остаток годных на операции 100 за 1 SELECT TOP 1."""
        try:
            msk_code = self.get_msk_code(msk_real)
            if not msk_code:
                return 0
            row = fetch_one(
                "mssql",
                """
                SELECT TOP 1 [годных] AS good_count
                FROM [Операции]
                WHERE [мск] = :msk_code AND [проведена] > 0
                ORDER BY [Счетчик] DESC
                """,
                {"msk_code": msk_code},
            )
            result = int(row.get("good_count") or 0) if row else 0
            try:
                written = fetch_one(
                    "mysql",
                    """
                    SELECT COALESCE(SUM(Count), 0) AS total_written
                    FROM Spektr_RQ_Log
                    WHERE MSK = :msk AND Status = 'WRITTEN'
                    """,
                    {"msk": str(msk_real).strip()},
                )
                if written and written.get("total_written"):
                    result = max(0, result - int(written["total_written"]))
            except Exception:
                pass
            return result
        except Exception as exc:
            print(f"[SpektrRQService.get_count_100] warning: {exc}")
            return 0

    def _ensure_rq_tracking_tables(self) -> None:
        """Создаёт служебные таблицы учёта списания, архива и лога в MySQL."""
        if self._tracking_tables_ready:
            return
        execute_stmt(
            "mysql",
            """
            CREATE TABLE IF NOT EXISTS Spektr_RQ_Log (
                ID INT AUTO_INCREMENT PRIMARY KEY,
                Komplekt_ID VARCHAR(64) NOT NULL,
                MSK VARCHAR(64) NOT NULL,
                Count INT NOT NULL DEFAULT 0,
                Numbers TEXT,
                Status VARCHAR(32) NOT NULL DEFAULT 'WRITTEN',
                Operator VARCHAR(128),
                CreatedAt DATETIME DEFAULT CURRENT_TIMESTAMP,
                INDEX idx_spektr_rq_kid (Komplekt_ID),
                INDEX idx_spektr_rq_msk (MSK)
            )
            """,
        )
        execute_stmt(
            "mysql",
            """
            CREATE TABLE IF NOT EXISTS Spektr_MSK_Archive (
                ID INT AUTO_INCREMENT PRIMARY KEY,
                MSK VARCHAR(64) NOT NULL,
                CloseDate DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
                Status VARCHAR(32) NOT NULL DEFAULT 'CLOSED',
                Operator VARCHAR(128),
                INDEX idx_spektr_msk_arch (MSK)
            )
            """,
        )
        execute_stmt(
            "mysql",
            """
            CREATE TABLE IF NOT EXISTS Spektr_Log (
                ID INT AUTO_INCREMENT PRIMARY KEY,
                Message TEXT NOT NULL,
                UserLogin VARCHAR(128),
                CreatedAt DATETIME DEFAULT CURRENT_TIMESTAMP
            )
            """,
        )
        self._tracking_tables_ready = True

    def write_blocks_msk_all(self, msk_list: dict[str, dict[str, Any]], komplekt_id: str) -> dict[str, dict[str, Any]]:
        """Пакетное списание блоков комплекта в Spektr_RQ_Log и RqSql без поштучных циклов SQL."""
        written: dict[str, dict[str, Any]] = {}
        if not msk_list or not komplekt_id or str(komplekt_id) == "0":
            return written

        kid = str(komplekt_id)
        user = get_current_user_context()["login"]
        try:
            self._ensure_rq_tracking_tables()
        except Exception as exc:
            print(f"[SpektrRQService.write_blocks_msk_all] table init warning: {exc}")

        existing_rows = fetch_all(
            "mysql",
            sa_select(T_SPEKTR_RQ_LOG.c.MSK).where(
                and_(T_SPEKTR_RQ_LOG.c.Komplekt_ID == kid, T_SPEKTR_RQ_LOG.c.Status == "WRITTEN")
            ),
        )
        already_written = {str(r["MSK"]) for r in existing_rows if r.get("MSK")}

        insert_payloads: list[dict[str, Any]] = []
        mssql_deltas: dict[str, int] = {}
        for msk, info in msk_list.items():
            msk_str = str(msk).strip()
            if not msk_str or msk_str in already_written:
                continue
            count_val = int(round(float(info.get("Count") or 0)))
            if count_val <= 0:
                continue
            numbers = str(info.get("Numbers") or "")
            insert_payloads.append({
                "Komplekt_ID": kid,
                "MSK": msk_str,
                "Count": count_val,
                "Numbers": numbers,
                "Status": "WRITTEN",
                "Operator": user,
            })
            mssql_deltas[msk_str] = mssql_deltas.get(msk_str, 0) - count_val
            written[msk_str] = {
                "MSK": msk_str,
                "Count": str(count_val),
                "Numbers": numbers,
            }

        if insert_payloads:
            try:
                execute_batch("mysql", sa_insert(T_SPEKTR_RQ_LOG), insert_payloads)
            except Exception as exc:
                print(f"[SpektrRQService.write_blocks_msk_all] mysql batch warning: {exc}")
            self._apply_mssql_deltas_batch(mssql_deltas, komplekt_id=kid)

        if written:
            self.log_to_db(f"Списание блоков комплекта ID={kid}: {', '.join(written.keys())}", user)
        return written

    def cancel_blocks_write(self, msk_list: dict[str, dict[str, Any]], komplekt_id: str) -> None:
        """Пакетная отмена списания блоков по ID комплекта за 1 MySQL UPDATE и 1 MSSQL CASE UPDATE."""
        if not komplekt_id or str(komplekt_id) == "0":
            return
        kid = str(komplekt_id)
        user = get_current_user_context()["login"]
        try:
            self._ensure_rq_tracking_tables()
            rows = fetch_all(
                "mysql",
                sa_select(T_SPEKTR_RQ_LOG.c.MSK, T_SPEKTR_RQ_LOG.c.Count).where(
                    and_(T_SPEKTR_RQ_LOG.c.Komplekt_ID == kid, T_SPEKTR_RQ_LOG.c.Status == "WRITTEN")
                ),
            )
            deltas: dict[str, int] = {}
            for r in rows:
                msk_str = str(r.get("MSK") or "").strip()
                cnt_val = int(r.get("Count") or 0)
                if msk_str and cnt_val:
                    deltas[msk_str] = deltas.get(msk_str, 0) + cnt_val
            if deltas:
                self._apply_mssql_deltas_batch(deltas, komplekt_id=kid)
            execute_stmt(
                "mysql",
                sa_update(T_SPEKTR_RQ_LOG)
                .where(and_(T_SPEKTR_RQ_LOG.c.Komplekt_ID == kid, T_SPEKTR_RQ_LOG.c.Status == "WRITTEN"))
                .values(Status="CANCELLED"),
            )
        except Exception as exc:
            print(f"[SpektrRQService.cancel_blocks_write] warning: {exc}")
        self.log_to_db(f"Отмена списания блоков комплекта ID={kid}", user)

    def _apply_mssql_deltas_batch(self, deltas_by_msk: dict[str, int], komplekt_id: str) -> None:
        """Пакетное обновление остатков в RqSql [Операции] через CTE + CASE без цикла SQL."""
        clean_deltas = {str(k).strip(): int(v) for k, v in deltas_by_msk.items() if str(k).strip() and int(v) != 0}
        if not clean_deltas:
            return
        try:
            code_map = self.get_msk_codes_batch(list(clean_deltas.keys()))
            if not code_map:
                return
            delta_by_code: dict[str, int] = {}
            for msk_real, delta in clean_deltas.items():
                code = code_map.get(msk_real)
                if code:
                    delta_by_code[code] = delta_by_code.get(code, 0) + delta
            if not delta_by_code:
                return

            latest_stmt = expand_sql(
                """
                WITH LatestOp AS (
                    SELECT [мск], [Счетчик], [годных],
                           ROW_NUMBER() OVER (PARTITION BY [мск] ORDER BY [Счетчик] DESC) AS rn
                    FROM [Операции]
                    WHERE [мск] IN :codes AND [проведена] > 0
                )
                SELECT [мск], [Счетчик], [годных]
                FROM LatestOp
                WHERE rn = 1
                """,
                "codes",
            )
            latest_rows: list[dict[str, Any]] = []
            for code_chunk in chunked(list(delta_by_code.keys()), 500):
                latest_rows.extend(fetch_all("mssql", latest_stmt, {"codes": code_chunk}))

            if not latest_rows:
                return

            with mssql_tx() as conn:
                for row_chunk in chunked(latest_rows, 200):
                    if len(row_chunk) == 1:
                        r0 = row_chunk[0]
                        code0 = str(r0["мск"])
                        new_v = max(0, int(r0.get("годных") or 0) + delta_by_code.get(code0, 0))
                        execute_stmt(
                            "mssql",
                            "UPDATE [Операции] SET [годных] = :new_val WHERE [мск] = :code AND [Счетчик] = :cnt",
                            {"new_val": new_v, "code": code0, "cnt": int(r0["Счетчик"])},
                            conn=conn,
                        )
                    else:
                        when_good: list[str] = []
                        when_cnt: list[str] = []
                        params: dict[str, Any] = {"codes": []}
                        for idx, r in enumerate(row_chunk):
                            code = str(r["мск"])
                            cnt_val = int(r["Счетчик"])
                            new_v = max(0, int(r.get("годных") or 0) + delta_by_code.get(code, 0))
                            params["codes"].append(code)
                            params[f"c{idx}"] = code
                            params[f"v{idx}"] = new_v
                            params[f"s{idx}"] = cnt_val
                            when_good.append(f"WHEN :c{idx} THEN :v{idx}")
                            when_cnt.append(f"WHEN :c{idx} THEN :s{idx}")
                        bulk_stmt = expand_sql(
                            f"""
                            UPDATE [Операции]
                            SET [годных] = CASE [мск] {' '.join(when_good)} ELSE [годных] END
                            WHERE [мск] IN :codes
                              AND [Счетчик] = CASE [мск] {' '.join(when_cnt)} END
                            """,
                            "codes",
                        )
                        execute_stmt("mssql", bulk_stmt, params, conn=conn)
        except Exception as exc:
            print(f"[SpektrRQService._apply_mssql_deltas_batch] skipped ({komplekt_id}): {exc}")

    def _try_apply_mssql_delta(self, msk_real: str, delta: int, komplekt_id: str) -> None:
        """Обёртка обратной совместимости для точечного обновления одного МСК."""
        self._apply_mssql_deltas_batch({msk_real: delta}, komplekt_id=komplekt_id)

    # ------------------------------------------------------------------
    # Закрытие и восстановление МСК в архиве RQ (MySQL Spektr_MSK_Archive)
    # ------------------------------------------------------------------

    def get_closed_msk_set(self) -> set[str]:
        """Возвращает множество всех закрытых МСК за 1 запрос (без цикла is_close_msk)."""
        try:
            self._ensure_rq_tracking_tables()
            rows = fetch_all(
                "mysql",
                sa_select(T_SPEKTR_MSK_ARCHIVE.c.MSK)
                .distinct()
                .where(T_SPEKTR_MSK_ARCHIVE.c.Status == "CLOSED"),
            )
            return {str(r["MSK"]).strip() for r in rows if r.get("MSK")}
        except Exception:
            return set()

    def test_msk_rq(self, msk_list: dict[str, dict[str, Any]], user: str | None = None) -> dict[str, bool]:
        """Пакетное закрытие пустых МСК в архив за 1 batch INSERT + 1 batch Log."""
        result: dict[str, bool] = {}
        if not msk_list:
            return result
        operator = user or get_current_user_context()["login"]
        try:
            self._ensure_rq_tracking_tables()
        except Exception:
            pass

        already_closed = self.get_closed_msk_set()
        need_count_lookup = sorted(
            {
                str(info.get("MSK") or msk_key).strip()
                for msk_key, info in msk_list.items()
                if info.get("Count") is None and str(info.get("MSK") or msk_key).strip()
            }
        )
        db_counts: dict[str, int] = {}
        if need_count_lookup:
            for chunk in chunked(need_count_lookup, 500):
                rows = fetch_all(
                    "mysql",
                    sa_select(T_SPEKTR_MSK_REF.c.MSK, T_SPEKTR_MSK_REF.c.Count).where(
                        T_SPEKTR_MSK_REF.c.MSK.in_(chunk)
                    ),
                )
                for r in rows:
                    if r.get("MSK"):
                        db_counts[str(r["MSK"]).strip()] = int(r.get("Count") or 0)

        archive_rows: list[dict[str, Any]] = []
        log_messages: list[str] = []
        now_dt = datetime.now()

        for msk_key, info in msk_list.items():
            msk = str(info.get("MSK") or msk_key).strip()
            cnt = info.get("Count")
            remaining = db_counts.get(msk, 0) if cnt is None else int(round(float(cnt)))

            if remaining <= 0:
                if msk not in already_closed:
                    archive_rows.append({
                        "MSK": msk,
                        "CloseDate": now_dt,
                        "Status": "CLOSED",
                        "Operator": operator,
                    })
                    already_closed.add(msk)
                result[msk] = True
                log_messages.append(f"МСК {msk} списана в архив (остаток 0)")
            else:
                result[msk] = False

        if archive_rows:
            try:
                execute_batch("mysql", sa_insert(T_SPEKTR_MSK_ARCHIVE), archive_rows)
            except Exception as exc:
                print(f"[SpektrRQService.test_msk_rq] archive batch insert warning: {exc}")
        if log_messages:
            self.log_batch_to_db(log_messages, operator)
        return result

    def is_close_msk(self, msk_real: str) -> bool:
        """Аналог команды isClose."""
        try:
            self._ensure_rq_tracking_tables()
            row = fetch_one(
                "mysql",
                sa_select(T_SPEKTR_MSK_ARCHIVE.c.Status)
                .where(T_SPEKTR_MSK_ARCHIVE.c.MSK == str(msk_real).strip())
                .order_by(T_SPEKTR_MSK_ARCHIVE.c.ID.desc())
                .limit(1),
            )
            return bool(row and str(row.get("Status")) == "CLOSED")
        except Exception:
            return False

    def cancel_close_msk_rq(self, msk_list: dict[str, dict[str, Any]], user: str | None = None) -> dict[str, bool]:
        """Векторизованная отмена закрытия списка МСК через единый UPDATE ... WHERE MSK IN (...)."""
        result: dict[str, bool] = {}
        if not msk_list:
            return result
        operator = user or get_current_user_context()["login"]
        try:
            self._ensure_rq_tracking_tables()
        except Exception:
            pass

        closed_set = self.get_closed_msk_set()
        target_msks: list[str] = []
        for msk_key, info in msk_list.items():
            msk = str(info.get("MSK") or msk_key).strip()
            if not msk:
                continue
            if msk in closed_set:
                target_msks.append(msk)
                result[msk] = True
            else:
                result[msk] = False

        if target_msks:
            unique_reopen = sorted(set(target_msks))
            try:
                with mysql_tx() as conn:
                    for msk_chunk in chunked(unique_reopen, 500):
                        execute_stmt(
                            "mysql",
                            sa_update(T_SPEKTR_MSK_ARCHIVE)
                            .where(
                                and_(
                                    T_SPEKTR_MSK_ARCHIVE.c.Status == "CLOSED",
                                    T_SPEKTR_MSK_ARCHIVE.c.MSK.in_(msk_chunk),
                                )
                            )
                            .values(Status="REOPENED"),
                            conn=conn,
                        )
                self.log_batch_to_db(
                    [f"МСК {m} восстановлена из архива" for m in unique_reopen],
                    operator,
                )
            except Exception as exc:
                print(f"[SpektrRQService.cancel_close_msk_rq] batch warning: {exc}")
                for m in unique_reopen:
                    result[m] = False
        return result

    def get_close_msk_by_date(self, begin_date: str, end_date: str) -> list[dict[str, str]]:
        """Аналог команды getCloseMskByDate для View_Msk_Archive (только MySQL Spektr_MSK_Archive).

        Важно: не использует DATE_FORMAT с %i:%s внутри SQLAlchemy text(), чтобы
        избежать конфликта с разбором bind-параметров (:i, :s).
        """
        self.last_error = None
        try:
            self._ensure_rq_tracking_tables()
            b_dt = begin_date.strip()
            if len(b_dt) == 10:
                b_dt = f"{b_dt} 00:00:00"
            e_dt = end_date.strip()
            if len(e_dt) == 10:
                e_dt = f"{e_dt} 00:00:00"

            rows = fetch_all(
                "mysql",
                """
                SELECT MSK, CloseDate, COALESCE(Operator, '') AS Operator
                FROM Spektr_MSK_Archive
                WHERE Status = 'CLOSED'
                  AND CloseDate >= :begin_dt
                  AND CloseDate < :end_dt
                ORDER BY CloseDate DESC
                """,
                {"begin_dt": b_dt, "end_dt": e_dt},
            )
            return [
                {
                    "MSK": str(r.get("MSK") or ""),
                    "Close": _fmt_dt(r.get("CloseDate")),
                    "Operator": str(r.get("Operator") or ""),
                }
                for r in rows
            ]
        except Exception as exc:
            self.last_error = str(exc)
            print(f"[SpektrRQService.get_close_msk_by_date] error: {exc}")
            return []

    # ------------------------------------------------------------------
    # Карта номиналов и лог операций
    # ------------------------------------------------------------------

    def get_spektr_blocks_map(self) -> dict[str, list[str]]:
        """Аналог команды Blocks (Data.getSpektrBloks): {номинал -> [типы фильтров]}."""
        mapping: dict[str, list[str]] = {}
        try:
            rows = fetch_all(
                "mysql",
                "SELECT Type, Freq FROM Spektr_Blocks ORDER BY Type, Position",
            )
            for r in rows:
                freq_key = _fmt_nom_key(r.get("Freq"))
                type_val = str(r.get("Type") or "").strip()
                if not freq_key or not type_val:
                    continue
                bucket = mapping.setdefault(freq_key, [])
                if type_val not in bucket:
                    bucket.append(type_val)
        except Exception as exc:
            print(f"[SpektrRQService.get_spektr_blocks_map] warning: {exc}")
        return mapping

    def log_to_db(self, message: str, user: str | None = None) -> None:
        """Аналог команды Log (Data.log_to_bd)."""
        self.log_batch_to_db([message], user=user)

    def log_batch_to_db(self, messages: list[str], user: str | None = None) -> None:
        """Пакетная запись событий в Spektr_Log за одну транзакцию."""
        if not messages:
            return
        login = user or get_current_user_context()["login"]
        ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        payloads: list[dict[str, Any]] = []
        for msg in messages:
            text_msg = str(msg)
            print(f"[Spektr_Log {ts}] ({login}) {text_msg}")
            payloads.append({"Message": text_msg, "UserLogin": str(login)})
        try:
            self._ensure_rq_tracking_tables()
            execute_batch("mysql", sa_insert(T_SPEKTR_LOG), payloads)
        except Exception as exc:
            print(f"[SpektrRQService.log_batch_to_db] warning: {exc}")
