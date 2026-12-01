"""Сервис взаимодействия с БД RQ (MS SQL Server RqSql) и серверной логикой Спектр.

Полный перенос серверных команд Java-приложения (Main / Servers.Apps.Send -> "Spektr")
и классов MSK.RQ.Data / Nomenklatura.RQ.Data / Opr.Spektr.Spektr_RQ в чистый Python:
  - getCount_100        (остаток резонаторов в накопителе, код операции 100)
  - WriteMSKBlocks      (списание блоков МСК в накопителе RQ)
  - WriteBlocksCancel   (отмена списания блоков по ID комплекта)
  - TestMSKRQ           (проверка остатка и закрытие пустой МСК в архив)
  - isClose             (проверка статуса закрытия МСК)
  - CloseCancel         (отмена закрытия МСК)
  - getCloseMskByDate   (список закрытых МСК за период дат)
  - GETNominalCode      (код и обозначение номинала МСК)
  - Blocks              (карта номиналов -> типы фильтров из Spektr_Blocks)
  - Log                 (журналирование действий оператора)
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from Spektr_Komplekt.db import execute_stmt, fetch_all, fetch_one, get_current_user_context


def _fmt_nom_key(val: Any) -> str:
    try:
        num = float(val)
        if num.is_integer():
            return str(int(num))
        return f"{num:.3f}".rstrip("0").rstrip(".")
    except Exception:
        return str(val or "").strip()


class SpektrRQService:
    """Реализация серверного протокола «Spektr» напрямую через SQL (MySQL + RqSql)."""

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
        """Аналог getCount_100 / Spektr_RQ.getCount: остаток годных на операции 100."""
        try:
            msk_code = self.get_msk_code(msk_real)
            if not msk_code:
                return 0
            # Берём остаток по операциям накопителя (код операции 100 / последняя проведённая)
            rows = fetch_all(
                "mssql",
                """
                SELECT [годных], [Счетчик], [проведена]
                FROM [Операции]
                WHERE [мск] = :msk_code
                ORDER BY [Счетчик] ASC
                """,
                {"msk_code": msk_code},
            )
            latest_counter = -1
            result = 0
            for r in rows:
                counter = int(r.get("Счетчик") or 0)
                conducted = int(r.get("проведена") or 0)
                if counter > latest_counter and conducted > 0:
                    latest_counter = counter
                    result = int(r.get("годных") or 0)
            # Дополнительно учитываем уже списанные в Спектре блоки по Spektr_RQ_WriteLog (если таблица есть)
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
        """Создаёт служебные таблицы учёта списания и лога в MySQL при первом обращении."""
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

    def write_blocks_msk_all(self, msk_list: dict[str, dict[str, Any]], komplekt_id: str) -> dict[str, dict[str, Any]]:
        """Аналог команды WriteMSKBlocks: списывает блоки комплекта, игнорируя уже списанные."""
        written: dict[str, dict[str, Any]] = {}
        if not msk_list or not komplekt_id or str(komplekt_id) == "0":
            return written

        user = get_current_user_context()["login"]
        try:
            self._ensure_rq_tracking_tables()
        except Exception as exc:
            print(f"[SpektrRQService.write_blocks_msk_all] table init warning: {exc}")

        for msk, info in msk_list.items():
            count_val = int(round(float(info.get("Count") or 0)))
            numbers = str(info.get("Numbers") or "")
            if count_val <= 0:
                continue

            # Проверяем, не были ли уже списаны блоки по данному Komplekt_ID и МСК
            existing = None
            try:
                existing = fetch_one(
                    "mysql",
                    """
                    SELECT ID FROM Spektr_RQ_Log
                    WHERE Komplekt_ID = :kid AND MSK = :msk AND Status = 'WRITTEN'
                    LIMIT 1
                    """,
                    {"kid": str(komplekt_id), "msk": str(msk)},
                )
            except Exception:
                existing = None

            if existing is not None:
                continue

            # Фиксируем списание в журнале Spektr_RQ_Log и, при доступности RqSql, в [Операции]
            try:
                execute_stmt(
                    "mysql",
                    """
                    INSERT INTO Spektr_RQ_Log (Komplekt_ID, MSK, Count, Numbers, Status, Operator)
                    VALUES (:kid, :msk, :cnt, :nums, 'WRITTEN', :op)
                    """,
                    {
                        "kid": str(komplekt_id),
                        "msk": str(msk),
                        "cnt": count_val,
                        "nums": numbers,
                        "op": user,
                    },
                )
            except Exception as exc:
                print(f"[SpektrRQService.write_blocks_msk_all] mysql log warning: {exc}")

            self._try_apply_mssql_delta(msk_real=str(msk), delta=-count_val, komplekt_id=str(komplekt_id))

            written[str(msk)] = {
                "MSK": str(msk),
                "Count": str(count_val),
                "Numbers": numbers,
            }

        if written:
            self.log_to_db(f"Списание блоков комплекта ID={komplekt_id}: {', '.join(written.keys())}", user)
        return written

    def cancel_blocks_write(self, msk_list: dict[str, dict[str, Any]], komplekt_id: str) -> None:
        """Аналог команды WriteBlocksCancel: отмена списания блоков по ID комплекта."""
        if not komplekt_id or str(komplekt_id) == "0":
            return
        user = get_current_user_context()["login"]
        try:
            self._ensure_rq_tracking_tables()
            rows = fetch_all(
                "mysql",
                """
                SELECT ID, MSK, Count
                FROM Spektr_RQ_Log
                WHERE Komplekt_ID = :kid AND Status = 'WRITTEN'
                """,
                {"kid": str(komplekt_id)},
            )
            for r in rows:
                self._try_apply_mssql_delta(
                    msk_real=str(r["MSK"]),
                    delta=int(r.get("Count") or 0),
                    komplekt_id=str(komplekt_id),
                )
            execute_stmt(
                "mysql",
                """
                UPDATE Spektr_RQ_Log
                SET Status = 'CANCELLED'
                WHERE Komplekt_ID = :kid AND Status = 'WRITTEN'
                """,
                {"kid": str(komplekt_id)},
            )
        except Exception as exc:
            print(f"[SpektrRQService.cancel_blocks_write] warning: {exc}")
        self.log_to_db(f"Отмена списания блоков комплекта ID={komplekt_id}", user)

    def _try_apply_mssql_delta(self, msk_real: str, delta: int, komplekt_id: str) -> None:
        """Обновление остатка в RqSql при наличии прав/подключения."""
        if delta == 0:
            return
        try:
            msk_code = self.get_msk_code(msk_real)
            if not msk_code:
                return
            row = fetch_one(
                "mssql",
                """
                SELECT TOP 1 [Счетчик], [годных]
                FROM [Операции]
                WHERE [мск] = :msk_code AND [проведена] > 0
                ORDER BY [Счетчик] DESC
                """,
                {"msk_code": msk_code},
            )
            if row and row.get("Счетчик") is not None:
                new_val = max(0, int(row.get("годных") or 0) + delta)
                execute_stmt(
                    "mssql",
                    """
                    UPDATE [Операции]
                    SET [годных] = :new_val
                    WHERE [мск] = :msk_code AND [Счетчик] = :cnt
                    """,
                    {
                        "new_val": new_val,
                        "msk_code": msk_code,
                        "cnt": int(row["Счетчик"]),
                    },
                )
        except Exception as exc:
            # Если на MSSQL учётная запись read-only или сервер недоступен, сохраняем журнал в MySQL
            print(f"[SpektrRQService._try_apply_mssql_delta] skipped ({komplekt_id}/{msk_real}): {exc}")

    # ------------------------------------------------------------------
    # Закрытие и восстановление МСК в архиве RQ
    # ------------------------------------------------------------------

    def test_msk_rq(self, msk_list: dict[str, dict[str, Any]], user: str | None = None) -> dict[str, bool]:
        """Аналог команды TestMSKRQ: списывает МСК в архив, если остаток резонаторов равен 0."""
        result: dict[str, bool] = {}
        if not msk_list:
            return result
        operator = user or get_current_user_context()["login"]
        try:
            self._ensure_rq_tracking_tables()
        except Exception:
            pass

        for msk_key, info in msk_list.items():
            msk = str(info.get("MSK") or msk_key).strip()
            cnt = info.get("Count")
            if cnt is None:
                row = fetch_one(
                    "mysql",
                    "SELECT Count FROM Spektr_MSK WHERE MSK = :msk LIMIT 1",
                    {"msk": msk},
                )
                remaining = int(row["Count"]) if row and row.get("Count") is not None else 0
            else:
                remaining = int(round(float(cnt)))

            if remaining <= 0:
                if not self.is_close_msk(msk):
                    try:
                        execute_stmt(
                            "mysql",
                            """
                            INSERT INTO Spektr_MSK_Archive (MSK, CloseDate, Status, Operator)
                            VALUES (:msk, NOW(), 'CLOSED', :op)
                            """,
                            {"msk": msk, "op": operator},
                        )
                    except Exception as exc:
                        print(f"[SpektrRQService.test_msk_rq] archive insert warning: {exc}")
                result[msk] = True
                self.log_to_db(f"МСК {msk} списана в архив (остаток 0)", operator)
            else:
                result[msk] = False
        return result

    def is_close_msk(self, msk_real: str) -> bool:
        """Аналог команды isClose."""
        try:
            self._ensure_rq_tracking_tables()
            row = fetch_one(
                "mysql",
                """
                SELECT Status FROM Spektr_MSK_Archive
                WHERE MSK = :msk
                ORDER BY ID DESC
                LIMIT 1
                """,
                {"msk": str(msk_real).strip()},
            )
            return bool(row and str(row.get("Status")) == "CLOSED")
        except Exception:
            return False

    def cancel_close_msk_rq(self, msk_list: dict[str, dict[str, Any]], user: str | None = None) -> dict[str, bool]:
        """Аналог команды CloseCancel: отменяет закрытие МСК и открывает её заново."""
        result: dict[str, bool] = {}
        if not msk_list:
            return result
        operator = user or get_current_user_context()["login"]
        try:
            self._ensure_rq_tracking_tables()
        except Exception:
            pass

        for msk_key, info in msk_list.items():
            msk = str(info.get("MSK") or msk_key).strip()
            was_closed = self.is_close_msk(msk)
            if was_closed:
                try:
                    execute_stmt(
                        "mysql",
                        """
                        UPDATE Spektr_MSK_Archive
                        SET Status = 'REOPENED'
                        WHERE MSK = :msk AND Status = 'CLOSED'
                        """,
                        {"msk": msk},
                    )
                    result[msk] = True
                    self.log_to_db(f"МСК {msk} восстановлена из архива", operator)
                except Exception as exc:
                    print(f"[SpektrRQService.cancel_close_msk_rq] warning: {exc}")
                    result[msk] = False
            else:
                result[msk] = False
        return result

    def get_close_msk_by_date(self, begin_date: str, end_date: str) -> list[dict[str, str]]:
        """Аналог команды getCloseMskByDate (для View_Msk_Archive)."""
        try:
            self._ensure_rq_tracking_tables()
            rows = fetch_all(
                "mysql",
                """
                SELECT MSK, DATE_FORMAT(CloseDate, '%Y-%m-%d %H:%i:%s') AS Close
                FROM Spektr_MSK_Archive
                WHERE Status = 'CLOSED'
                  AND CloseDate >= :begin_dt
                  AND CloseDate < :end_dt
                ORDER BY CloseDate DESC
                """,
                {"begin_dt": begin_date, "end_dt": end_date},
            )
            return [{"MSK": str(r["MSK"]), "Close": str(r["Close"])} for r in rows]
        except Exception as exc:
            print(f"[SpektrRQService.get_close_msk_by_date] warning: {exc}")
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
        login = user or get_current_user_context()["login"]
        ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        print(f"[Spektr_Log {ts}] ({login}) {message}")
        try:
            self._ensure_rq_tracking_tables()
            execute_stmt(
                "mysql",
                """
                INSERT INTO Spektr_Log (Message, UserLogin)
                VALUES (:msg, :usr)
                """,
                {"msg": str(message), "usr": str(login)},
            )
        except Exception as exc:
            print(f"[SpektrRQService.log_to_db] warning: {exc}")
