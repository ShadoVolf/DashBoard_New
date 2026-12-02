"""Репозиторий и пакетные алгоритмы подбора резонаторов модуля Комплектация Спектр.

Портирует классы Opr.Spektr.Data, Opr.Spektr.Options, MSK.PSI.Data и MSKRecord
на параметризованный SQLAlchemy + MySQL/MSSQL без обращения к Java-серверу.
Оптимизирован с использованием пакетных SQL-запросов (IN / batch INSERT) и
группировки по словарям без N+1 циклов к БД.
"""

from __future__ import annotations

import threading
import time

from datetime import datetime
from typing import Any

from sqlalchemy import (
    and_,
    bindparam,
    case as sa_case,
    column,
    delete as sa_delete,
    func,
    insert as sa_insert,
    literal_column,
    or_,
    select as sa_select,
    table,
    text as sa_text,
    update as sa_update,
)
from sqlalchemy.sql import quoted_name

from Spektr_Komplekt.constants import (
    DEFAULT_BORDERS,
    DELTA_F_LIMIT_HZ,
    FILTR_FREQ_SENTINEL,
    FILTR_FREQ_VISIBLE_THRESHOLD,
    PRIORITY_LIST,
    R_MAX_OHM,
    SPEKTR_OPTIONS_FIELDS,
)
from Spektr_Komplekt.db import (
    chunked,
    execute_batch,
    execute_stmt,
    fetch_all,
    fetch_one,
    get_current_user_context,
    insert_and_get_id,
    mysql_tx,
)
from Spektr_Komplekt.models import MskAddLookupResult, PsiNumbers, SpektrBorders
from Spektr_Komplekt.rq_service import SpektrRQService

# SQLAlchemy Core дескрипторы таблиц БД coordinator для векторизованных запросов
T_SPEKTR_MSK = table(
    "Spektr_MSK",
    column("MSK"),
    column("MSK_ID"),
    column("Spc_ID"),
    column("Measure_ID"),
    column("Nom_ID"),
    column("Numbers"),
    column("Count"),
    column("Nominal"),
    column("Date_add"),
    column("User"),
)

T_PSIDATA = table(
    "psidata",
    column("Measure_ID"),
    column("MSK"),
    column("N"),
    column("Fmax"),
    column("Fmin"),
    column("Filtr_Freq"),
    column("R"),
    column("RR1"),
    column("Spc"),
    column("Status"),
)

T_SPEKTR_OPTIONS = table(
    "Spektr_Options",
    *(column(field_name) for field_name in SPEKTR_OPTIONS_FIELDS),
)

T_MARKER = table(
    "marker",
    column("N"),
    column("MSK"),
    column(quoted_name("Begin", True)),
    column(quoted_name("End", True)),
)

T_MSK_RK = table(
    "msk_rk",
    column(quoted_name("мскРеал", True)),
    column("Note"),
)

T_SPEC = table(
    "specification",
    column("ID"),
    column("Spc"),
)

# Справочник-ускоритель: скруглённый номинал -> МСК (индекс по NominalR вместо
# полноэкранного сканирования Spektr_MSK с ROUND() в WHERE)
T_MSK_REF = table(
    "Spektr_MSK_Ref",
    column("MSK"),
    column("NominalR"),
)


def build_group_f_case_expr(ff_col: Any, borders: SpektrBorders) -> Any:
    """SQLAlchemy CASE-выражение классификации группы точности (I-IV/Брак)."""
    ff_empty = func.nullif(func.trim(ff_col), "").is_(None)
    ff_num = ff_col + literal_column("0e0")
    return sa_case(
        (ff_empty, "Не определено"),
        (func.abs(ff_num) >= FILTR_FREQ_VISIBLE_THRESHOLD, "Брак"),
        (and_(ff_num >= borders.group_f_1_min, ff_num < borders.group_f_1_max), "I"),
        (and_(ff_num >= borders.group_f_2_min, ff_num <= borders.group_f_2_max), "II"),
        (and_(ff_num > borders.group_f_3_min, ff_num <= borders.group_f_3_max), "III"),
        (and_(ff_num > borders.group_f_4_min, ff_num <= borders.group_f_4_max), "IV"),
        else_="Брак",
    )


def build_group_tch_case_expr(fmax_col: Any, fmin_col: Any, borders: SpektrBorders) -> Any:
    """SQLAlchemy CASE-выражение классификации группы ТЧХ (А/Б/Брак)."""
    fmax_empty = func.nullif(func.trim(fmax_col), "").is_(None)
    fmin_empty = func.nullif(func.trim(fmin_col), "").is_(None)
    fmax_num = fmax_col + literal_column("0e0")
    fmin_num = fmin_col + literal_column("0e0")
    usl_a_min = and_(fmin_num >= borders.group_a_fmin_min, fmin_num < borders.group_a_fmin_max)
    usl_a_max = and_(fmax_num > borders.group_a_fmax_min, fmax_num <= borders.group_a_fmax_max)
    usl_b_min = and_(fmin_num > borders.group_b_fmin_min, fmin_num < borders.group_a_fmin_max)
    usl_b_max = and_(fmax_num > borders.group_a_fmax_min, fmax_num < borders.group_b_fmax_max)
    return sa_case(
        (or_(fmax_empty, fmin_empty), "Не определено"),
        (or_(usl_a_min, usl_a_max), "А"),
        (and_(usl_b_min, usl_b_max), "Б"),
        else_="Брак",
    )


def _fmt_nominal_value(nominal: Any) -> float:
    return round(float(nominal) * 1000.0) / 1000.0


def _fmt_nominal_str(nominal: Any) -> str:
    val = _fmt_nominal_value(nominal)
    if val.is_integer():
        return str(int(val))
    return str(val)


def _fmt_nom_key(nominal: Any) -> str:
    try:
        val = float(nominal)
        if val.is_integer():
            return str(int(val))
        return f"{val:.3f}".rstrip("0").rstrip(".")
    except Exception:
        return str(nominal or "").strip()


def _res_key(row: dict[str, Any]) -> tuple[str, str]:
    n_val = str(row.get("N") or "").strip()
    mid_val = str(row.get("Measure_ID") or row.get("MSK") or "").strip()
    return (mid_val, n_val)



class SpektrRepository:
    """Доступ к БД MySQL (coordinator) и пакетная логика подбора комплектов Спектр."""

    def __init__(self, rq_service: SpektrRQService | None = None) -> None:
        self.rq = rq_service or SpektrRQService()
        self._borders_cache: SpektrBorders | None = None
        self.msk_count: int = 0
        self.res_count: int = 0
        self.nom_count: int = 0
        self.nom_list: list[str] = []

        # Справочник Spektr_MSK_Ref: состояние DDL/перестройки
        self._msk_ref_ready: bool = False
        self._msk_ref_failed: bool = False
        self._msk_ref_populated: bool = False
        self._msk_ref_lock = threading.Lock()

        # TTL-кэши справочных данных, меняющихся редко
        self._blocks_pos_cache: tuple[float, dict[str, list[str]]] | None = None
        self._freq_list_cache: dict[str, tuple[float, list[dict[str, Any]]]] = {}

    # ------------------------------------------------------------------
    # Настройки границ (Opr.Spektr.Options)
    # ------------------------------------------------------------------

    def load_borders(self, login_id: int | None = None) -> SpektrBorders:
        uid = int(login_id) if login_id is not None else int(get_current_user_context()["login_id"])
        row = fetch_one(
            "mysql",
            "SELECT * FROM Spektr_Options WHERE Login_ID = :uid LIMIT 1",
            {"uid": uid},
        )
        if not row and uid != 0:
            row = fetch_one(
                "mysql",
                "SELECT * FROM Spektr_Options WHERE Login_ID = 0 LIMIT 1",
            )
        borders = SpektrBorders.from_dict(row or DEFAULT_BORDERS)
        borders.login_id = uid
        self._borders_cache = borders
        return borders

    def get_borders(self) -> SpektrBorders:
        if self._borders_cache is not None:
            return self._borders_cache
        return self.load_borders()

    def save_borders(self, borders: SpektrBorders, login_id: int | None = None) -> None:
        uid = int(login_id) if login_id is not None else int(get_current_user_context()["login_id"])
        borders.login_id = uid
        data = borders.to_dict()
        update_vals = {k: v for k, v in data.items() if k != "Login_ID"}
        with mysql_tx() as conn:
            upd_stmt = (
                sa_update(T_SPEKTR_OPTIONS)
                .where(T_SPEKTR_OPTIONS.c.Login_ID == uid)
                .values(**update_vals)
            )
            affected = execute_stmt("mysql", upd_stmt, conn=conn)
            if affected == 0:
                exists = fetch_one(
                    "mysql",
                    sa_select(T_SPEKTR_OPTIONS.c.Login_ID)
                    .where(T_SPEKTR_OPTIONS.c.Login_ID == uid)
                    .limit(1),
                    conn=conn,
                )
                if not exists:
                    execute_stmt(
                        "mysql",
                        sa_insert(T_SPEKTR_OPTIONS).values(**data),
                        conn=conn,
                    )
        self._borders_cache = borders

    # ------------------------------------------------------------------
    # Классификация групп точности (F) и ТЧХ (А/Б) - паритет с Data.java
    # ------------------------------------------------------------------

    def classify_group_f(self, filtr_freq: Any, borders: SpektrBorders | None = None) -> str:
        if filtr_freq is None or str(filtr_freq).strip() == "":
            return "Не определено"
        try:
            fd = float(filtr_freq)
        except (TypeError, ValueError):
            return "Не определено"
        if abs(fd) >= FILTR_FREQ_VISIBLE_THRESHOLD:
            return "Брак"

        b = borders or self.get_borders()
        if b.group_f_1_min <= fd < b.group_f_1_max:
            return "I"
        if b.group_f_2_min <= fd <= b.group_f_2_max:
            return "II"
        if b.group_f_3_min < fd <= b.group_f_3_max:
            return "III"
        if b.group_f_4_min < fd <= b.group_f_4_max:
            return "IV"
        return "Брак"

    def classify_group_tch(
        self, fmax: Any, fmin: Any, borders: SpektrBorders | None = None
    ) -> str:
        if fmax is None or fmin is None:
            return "Не определено"
        if str(fmax).strip() == "" or str(fmin).strip() == "":
            return "Не определено"
        try:
            fmax_d = float(fmax)
            fmin_d = float(fmin)
        except (TypeError, ValueError):
            return "Не определено"

        b = borders or self.get_borders()
        usl_a_min = b.group_a_fmin_min <= fmin_d < b.group_a_fmin_max
        usl_a_max = b.group_a_fmax_min < fmax_d <= b.group_a_fmax_max
        usl_b_min = b.group_b_fmin_min < fmin_d < b.group_a_fmin_max
        usl_b_max = b.group_a_fmax_min < fmax_d < b.group_b_fmax_max

        if usl_a_max or usl_a_min:
            return "А"
        if usl_b_min and usl_b_max:
            return "Б"
        return "Брак"

    def classify_block_group(
        self, row: dict[str, Any], borders: SpektrBorders | None = None
    ) -> tuple[str, str]:
        gf = self.classify_group_f(row.get("Filtr_Freq"), borders)
        gt = self.classify_group_tch(row.get("Fmax"), row.get("Fmin"), borders)
        return gf, gt

    # ------------------------------------------------------------------
    # Типы фильтров, частоты и нагрузочные емкости (Spektr_Blocks, Spektr_Cn)
    # ------------------------------------------------------------------

    def get_spektr_list(self) -> list[str]:
        rows = fetch_all(
            "mysql",
            "SELECT DISTINCT Type FROM Spektr_Blocks ORDER BY CAST(Type AS UNSIGNED), Type",
        )
        types = [str(r["Type"]) for r in rows if r.get("Type") is not None]
        types.append("Все")
        return types

    def get_freq_list(self, filter_type: str | int | None) -> list[dict[str, Any]]:
        cache_key = "Все" if filter_type is None or str(filter_type) == "Все" else str(filter_type)
        now = time.monotonic()
        cached = self._freq_list_cache.get(cache_key)
        if cached is not None and now - cached[0] < 60.0:
            return list(cached[1])
        if cache_key != "Все":
            rows = fetch_all(
                "mysql",
                "SELECT Freq, Position FROM Spektr_Blocks WHERE Type = :ftype ORDER BY CAST(Position AS SIGNED)",
                {"ftype": cache_key},
            )
        else:
            rows = fetch_all(
                "mysql",
                "SELECT Freq, Position FROM Spektr_Blocks ORDER BY Type, CAST(Position AS SIGNED)",
            )
        self._freq_list_cache[cache_key] = (now, list(rows))
        return rows

    def get_freq_available_counts(self) -> dict[float, int]:
        """Количество доступных резонаторов (Spektr_MSK.Count > 0) по каждому номиналу, кГц."""
        rows = fetch_all(
            "mysql",
            """
            SELECT ROUND(Nominal + 0e0, 3) AS f, SUM(Count) AS cnt
            FROM Spektr_MSK
            WHERE Nominal IS NOT NULL AND Count > 0
            GROUP BY ROUND(Nominal + 0e0, 3)
            """,
        )
        counts: dict[float, int] = {}
        for row in rows:
            try:
                key = _fmt_nominal_value(row.get("f"))
            except (TypeError, ValueError):
                continue
            counts[key] = int(row.get("cnt") or 0)
        return counts

    def load_cn_data(self) -> list[dict[str, Any]]:
        return fetch_all("mysql", "SELECT F, Cn FROM Spektr_Cn ORDER BY F")

    # ------------------------------------------------------------------
    # Справочник Spektr_MSK_Ref (ускорение фильтрации по номиналу)
    # ------------------------------------------------------------------

    def _ensure_msk_ref_table(self) -> bool:
        """Создаёт справочник Spektr_MSK_Ref при первом обращении.
        При отсутствии прав на DDL — один раз фиксирует отказ и уходит в fallback."""
        if self._msk_ref_ready:
            return True
        if self._msk_ref_failed:
            return False
        try:
            execute_stmt(
                "mysql",
                sa_text(
                    "CREATE TABLE IF NOT EXISTS Spektr_MSK_Ref ("
                    "MSK VARCHAR(128) NOT NULL PRIMARY KEY, "
                    "NominalR DOUBLE NULL, "
                    "INDEX idx_spektr_msk_ref_nominal (NominalR)"
                    ") ENGINE=InnoDB DEFAULT CHARSET=utf8mb4"
                ),
            )
            self._msk_ref_ready = True
        except Exception as exc:
            self._msk_ref_failed = True
            print(f"[SpektrRepository._ensure_msk_ref_table] warning: {exc}")
        return self._msk_ref_ready

    def refresh_msk_ref(self) -> None:
        """Полная серверная перестройка справочника (без выкачки строк в Python)."""
        if not self._ensure_msk_ref_table():
            return
        try:
            with mysql_tx() as conn:
                conn.execute(sa_text("DELETE FROM Spektr_MSK_Ref"))
                conn.execute(
                    sa_text(
                        "INSERT INTO Spektr_MSK_Ref (MSK, NominalR) "
                        "SELECT MSK, ROUND(Nominal + 0e0, 3) FROM Spektr_MSK "
                        "WHERE MSK IS NOT NULL"
                    )
                )
            self._msk_ref_populated = True
        except Exception as exc:
            self._msk_ref_failed = True
            self._msk_ref_populated = False
            print(f"[SpektrRepository.refresh_msk_ref] warning: {exc}")

    def schedule_msk_ref_refresh(self) -> None:
        """Фоновая перестройка справочника (single-flight): вызывается после
        загрузки списка и после операций, меняющих Spektr_MSK."""
        if not self._msk_ref_lock.acquire(blocking=False):
            return

        def _run() -> None:
            try:
                self.refresh_msk_ref()
            finally:
                self._msk_ref_lock.release()

        threading.Thread(target=_run, daemon=True, name="spektr-msk-ref-refresh").start()

    def _get_msks_for_nominals(self, nominals: list[float]) -> list[str] | None:
        """Список MSK для заданных номиналов по индексу справочника.
        None — справочник недоступен/ещё не построен (нужен fallback-путь)."""
        if not nominals or not self._msk_ref_populated:
            return None
        try:
            msks: list[str] = []
            for chunk in chunked(nominals, 500):
                rows = fetch_all(
                    "mysql",
                    sa_select(T_MSK_REF.c.MSK).where(T_MSK_REF.c.NominalR.in_(chunk)),
                )
                msks.extend(str(r["MSK"]) for r in rows if r.get("MSK") is not None)
            return msks
        except Exception as exc:
            print(f"[SpektrRepository._get_msks_for_nominals] warning: {exc}")
            return None

    def _get_blocks_pos(self) -> dict[str, list[str]]:
        """Карта номиналов Spektr_Blocks с TTL-кэшем (меняется крайне редко)."""
        now = time.monotonic()
        cached = self._blocks_pos_cache
        if cached is not None and now - cached[0] < 300.0:
            return cached[1]
        mapping = self.rq.get_spektr_blocks_map()
        self._blocks_pos_cache = (now, mapping)
        return mapping

    # ------------------------------------------------------------------
    # Список МСК, данные ПСИ по МСК, удаление/добавление МСК
    # ------------------------------------------------------------------

    def _format_msk_entry(self, row: dict[str, Any], blocks_pos: dict[str, list[str]]) -> dict[str, Any]:
        nom_key = _fmt_nom_key(row.get("Nominal"))
        nom_code = "(*,*)"
        if nom_key in blocks_pos:
            types_for_nom = blocks_pos[nom_key]
            if len(types_for_nom) == 1:
                nom_code = str(types_for_nom[0])
        msk_str = str(row.get("MSK") or "")
        cnt = int(row.get("Count") or 0)
        nom_str = _fmt_nominal_str(row.get("Nominal") or 0)
        label = f"{msk_str} ({nom_str} кГц) {nom_code} - {cnt} шт."
        return {
            "msk": msk_str,
            "msk_id": str(row.get("MSK_ID") or ""),
            "nominal": _fmt_nominal_value(row.get("Nominal") or 0),
            "nominal_str": nom_str,
            "count": cnt,
            "measure_id": str(row.get("Measure_ID") or ""),
            "numbers": str(row.get("Numbers") or ""),
            "nom_code": nom_code,
            "label": label,
        }

    def load_msk_list(
        self,
        filter_type: str | None = None,
        freq: str | float | None = None,
        show_blank: bool = False,
        test_rq: bool = False,
    ) -> dict[str, Any]:
        """Векторизованная загрузка списка МСК с фильтрацией и агрегацией на стороне SQL."""
        self.msk_count = 0
        self.res_count = 0
        self.nom_list = []

        t0 = time.perf_counter()
        blocks_pos = self._get_blocks_pos()
        target_freqs_set: set[float] = set()
        if filter_type is not None and str(filter_type) != "Все" and freq is None:
            target_freqs_set = {
                _fmt_nominal_value(r["Freq"])
                for r in self.get_freq_list(filter_type)
                if r.get("Freq") is not None
            }
        target_single_freq = _fmt_nominal_value(freq) if freq is not None else None

        # Если тип фильтра выбран, но частот для него нет - сразу возвращаем пустой результат
        if (
            filter_type is not None
            and str(filter_type) != "Все"
            and target_single_freq is None
            and not target_freqs_set
        ):
            self.nom_count = 0
            return {
                "items": [],
                "counts": {"MSK": 0, "Resonator": 0, "Nominal": 0},
                "nom_list": [],
                "elapsed_ms": int((time.perf_counter() - t0) * 1000),
            }

        # При test_rq=True: пакетно обнуляем рассогласованные пустые Numbers и закрываем нулевые МСК
        if test_rq and (filter_type is None or str(filter_type) == "Все") and freq is None:
            empty_numbers_cond = func.trim(func.coalesce(T_SPEKTR_MSK.c.Numbers, "")) == ""
            execute_stmt(
                "mysql",
                sa_update(T_SPEKTR_MSK)
                .where(and_(T_SPEKTR_MSK.c.Count > 0, empty_numbers_cond))
                .values(Count=0, Numbers=""),
            )
            empty_rows = fetch_all(
                "mysql",
                sa_select(T_SPEKTR_MSK.c.MSK, T_SPEKTR_MSK.c.Numbers)
                .where(or_(T_SPEKTR_MSK.c.Count <= 0, empty_numbers_cond)),
            )
            if empty_rows:
                closed_set = self.rq.get_closed_msk_set()
                to_close_payload = {
                    str(r["MSK"]): {
                        "MSK": str(r["MSK"]),
                        "Count": 0,
                        "Numbers": PsiNumbers(r.get("Numbers")).numbers,
                    }
                    for r in empty_rows
                    if r.get("MSK") and str(r["MSK"]) not in closed_set
                }
                if to_close_payload:
                    self.rq.test_msk_rq(to_close_payload)

        base_conditions: list[Any] = []
        if not show_blank:
            base_conditions.append(T_SPEKTR_MSK.c.Count > 0)

        select_cols = (
            T_SPEKTR_MSK.c.MSK,
            T_SPEKTR_MSK.c.MSK_ID,
            T_SPEKTR_MSK.c.Nominal,
            T_SPEKTR_MSK.c.Count,
            T_SPEKTR_MSK.c.Numbers,
            T_SPEKTR_MSK.c.Measure_ID,
        )

        # Быстрый путь: номиналы ищутся по индексу справочника Spektr_MSK_Ref,
        # затем строки берутся из Spektr_MSK по PK MSK (без скана с ROUND())
        ref_msks: list[str] | None = None
        if target_single_freq is not None:
            ref_msks = self._get_msks_for_nominals([target_single_freq])
        elif target_freqs_set:
            ref_msks = self._get_msks_for_nominals(sorted(target_freqs_set))

        if ref_msks is not None:
            rows: list[dict[str, Any]] = []
            for chunk in chunked(ref_msks, 500):
                if not chunk:
                    continue
                stmt = sa_select(*select_cols).where(
                    and_(*base_conditions, T_SPEKTR_MSK.c.MSK.in_(chunk))
                )
                rows.extend(fetch_all("mysql", stmt))
            rows.sort(key=lambda r: str(r.get("MSK_ID") or ""))
        else:
            conditions = list(base_conditions)
            if filter_type is not None and str(filter_type) != "Все":
                nom_rounded = func.round(T_SPEKTR_MSK.c.Nominal + literal_column("0e0"), 3)
                if target_single_freq is not None:
                    conditions.append(nom_rounded == target_single_freq)
                elif target_freqs_set:
                    conditions.append(nom_rounded.in_(sorted(target_freqs_set)))
            stmt = sa_select(*select_cols)
            if conditions:
                stmt = stmt.where(and_(*conditions))
            stmt = stmt.order_by(T_SPEKTR_MSK.c.MSK_ID)
            rows = fetch_all("mysql", stmt)

        items = [self._format_msk_entry(row, blocks_pos) for row in rows]
        self.msk_count = len(items)
        self.res_count = sum(item["count"] for item in items)
        nom_seen: set[str] = set()
        for item in items:
            nom_str = str(item["nominal"])
            if nom_str not in nom_seen:
                nom_seen.add(nom_str)
                self.nom_list.append(nom_str)

        self.nom_count = len(self.nom_list)
        return {
            "items": items,
            "counts": {
                "MSK": self.msk_count,
                "Resonator": self.res_count,
                "Nominal": self.nom_count,
            },
            "nom_list": list(self.nom_list),
            "elapsed_ms": int((time.perf_counter() - t0) * 1000),
        }

    def load_number_data(
        self, msk: str, n: str | None = None, is_exist: bool = True
    ) -> list[dict[str, Any]]:
        """Аналог Data.LoadNumberData: загрузка данных ПСИ резонаторов МСК."""
        msk_row = fetch_one(
            "mysql",
            "SELECT MSK, MSK_ID, Nominal, Count, Numbers, Measure_ID FROM Spektr_MSK WHERE MSK = :msk LIMIT 1",
            {"msk": str(msk).strip()},
        )
        if not msk_row or msk_row.get("Measure_ID") is None:
            return []

        measure_id = msk_row["Measure_ID"]
        if n is not None:
            rows = fetch_all(
                "mysql",
                """
                SELECT Measure_ID, MSK, N, Fmax, Fmin, Filtr_Freq, R, RR1
                FROM psidata
                WHERE Measure_ID = :mid AND N = :n
                ORDER BY N
                """,
                {"mid": measure_id, "n": str(n).strip()},
            )
        else:
            rows = fetch_all(
                "mysql",
                """
                SELECT Measure_ID, MSK, N, Fmax, Fmin, Filtr_Freq, R, RR1
                FROM psidata
                WHERE Measure_ID = :mid
                ORDER BY N
                """,
                {"mid": measure_id},
            )

        if not is_exist:
            return rows

        allowed = set(PsiNumbers(msk_row.get("Numbers")).numbers)
        return [r for r in rows if str(r.get("N") or "").strip() in allowed]

    def load_msk_data(self, msk: str) -> list[dict[str, Any]]:
        return self.load_number_data(msk, n=None, is_exist=True)

    def load_blocks_batch(self, pairs: list[tuple[str, str]]) -> dict[tuple[str, str], dict[str, Any]]:
        """Векторизованная загрузка ПСИ, примечаний и SQL-классификации GroupF/GroupTCH за 1 запрос."""
        clean_pairs = [(str(m).strip(), str(n).strip()) for m, n in pairs if m and n]
        if not clean_pairs:
            return {}

        msks = sorted({m for m, _ in clean_pairs})
        n_vals = sorted({n for _, n in clean_pairs})
        borders = self.get_borders()

        sm = T_SPEKTR_MSK.alias("sm")
        p = T_PSIDATA.alias("p")
        mr = T_MSK_RK.alias("mr")

        stmt = (
            sa_select(
                sm.c.MSK.label("TargetMSK"),
                p.c.Measure_ID,
                p.c.N,
                p.c.Fmax,
                p.c.Fmin,
                p.c.Filtr_Freq,
                p.c.R,
                p.c.RR1,
                mr.c.Note.label("Note"),
                build_group_f_case_expr(p.c.Filtr_Freq, borders).label("GroupF"),
                build_group_tch_case_expr(p.c.Fmax, p.c.Fmin, borders).label("GroupTCH"),
            )
            .select_from(
                sm.join(p, p.c.Measure_ID == sm.c.Measure_ID)
                .outerjoin(mr, mr.c.мскРеал == sm.c.MSK)
            )
            .where(and_(sm.c.MSK.in_(msks), func.trim(p.c.N).in_(n_vals)))
        )

        rows = fetch_all("mysql", stmt)
        by_key: dict[tuple[str, str], dict[str, Any]] = {}
        for r in rows:
            msk_k = str(r.get("TargetMSK") or "").strip()
            n_k = str(r.get("N") or "").strip()
            item = dict(r)
            item["MSK"] = msk_k
            by_key[(msk_k, n_k)] = item

        result: dict[tuple[str, str], dict[str, Any]] = {}
        for msk, n_val in pairs:
            key = (str(msk).strip(), str(n_val).strip())
            if key in by_key:
                result[(msk, n_val)] = dict(by_key[key])
        return result

    def get_msk_numbers(self, msk: str) -> PsiNumbers:
        row = fetch_one(
            "mysql",
            sa_select(T_SPEKTR_MSK.c.Numbers).where(T_SPEKTR_MSK.c.MSK == str(msk).strip()).limit(1),
        )
        nums = PsiNumbers()
        if row and row.get("Numbers"):
            nums.set_numbers(str(row["Numbers"]))
        return nums

    def get_msk_numbers_batch(self, msks: list[str]) -> dict[str, PsiNumbers]:
        """Пакетная загрузка списков номеров МСК за 1 SQL-запрос (без цикла SELECT)."""
        unique_msks = sorted({str(m).strip() for m in msks if str(m).strip()})
        if not unique_msks:
            return {}
        result: dict[str, PsiNumbers] = {m: PsiNumbers() for m in unique_msks}
        for msk_chunk in chunked(unique_msks, 500):
            rows = fetch_all(
                "mysql",
                sa_select(T_SPEKTR_MSK.c.MSK, T_SPEKTR_MSK.c.Numbers).where(
                    T_SPEKTR_MSK.c.MSK.in_(msk_chunk)
                ),
            )
            for r in rows:
                m_key = str(r.get("MSK") or "").strip()
                if m_key:
                    result[m_key] = PsiNumbers(r.get("Numbers"))
        return result

    def update_msk_numbers(self, msk: str, nums: PsiNumbers) -> None:
        self.update_msk_numbers_batch({str(msk).strip(): nums})

    def update_msk_numbers_batch(self, updates: dict[str, PsiNumbers]) -> int:
        """Векторизованное bulk CASE-обновление Numbers и Count в Spektr_MSK одной транзакцией."""
        clean_items = [
            (str(msk).strip(), nums)
            for msk, nums in updates.items()
            if str(msk).strip()
        ]
        if not clean_items:
            return 0

        total_affected = 0
        with mysql_tx() as conn:
            for chunk in chunked(clean_items, 200):
                if len(chunk) == 1:
                    msk_one, nums_one = chunk[0]
                    stmt = (
                        sa_update(T_SPEKTR_MSK)
                        .where(T_SPEKTR_MSK.c.MSK == msk_one)
                        .values(Numbers=nums_one.get_str(), Count=nums_one.count)
                    )
                    total_affected += execute_stmt("mysql", stmt, conn=conn)
                else:
                    msk_keys = [m for m, _ in chunk]
                    num_cases = [(T_SPEKTR_MSK.c.MSK == m, n.get_str()) for m, n in chunk]
                    cnt_cases = [(T_SPEKTR_MSK.c.MSK == m, n.count) for m, n in chunk]
                    stmt = (
                        sa_update(T_SPEKTR_MSK)
                        .where(T_SPEKTR_MSK.c.MSK.in_(msk_keys))
                        .values(
                            Numbers=sa_case(*num_cases, else_=T_SPEKTR_MSK.c.Numbers),
                            Count=sa_case(*cnt_cases, else_=T_SPEKTR_MSK.c.Count),
                        )
                    )
                    total_affected += execute_stmt("mysql", stmt, conn=conn)
        return total_affected

    def update_psi_filtr_freq(self, rows: list[dict[str, Any]]) -> None:
        """Векторизованное обновление psidata.Filtr_Freq через SET-IN / SQL CASE в одной транзакции."""
        normalized: list[tuple[Any, str, str]] = []
        for r in rows:
            mid = r.get("Measure_ID")
            n_val = str(r.get("N") or "").strip()
            if mid is None or not n_val:
                continue
            raw_val = r.get("Filtr_Freq")
            ff_val = str(raw_val).strip() if raw_val is not None and str(raw_val).strip() != "" else "0"
            normalized.append((mid, n_val, ff_val))

        if not normalized:
            return

        distinct_ffs = {ff for _, _, ff in normalized}
        with mysql_tx() as conn:
            if len(distinct_ffs) == 1:
                uniform_ff = next(iter(distinct_ffs))
                by_mid: dict[Any, list[str]] = {}
                for mid, n_val, _ in normalized:
                    by_mid.setdefault(mid, []).append(n_val)
                for mid, ns in by_mid.items():
                    for n_chunk in chunked(sorted(set(ns)), 500):
                        stmt = (
                            sa_update(T_PSIDATA)
                            .where(
                                and_(
                                    T_PSIDATA.c.Measure_ID == mid,
                                    func.trim(T_PSIDATA.c.N).in_(n_chunk),
                                )
                            )
                            .values(Filtr_Freq=uniform_ff)
                        )
                        execute_stmt("mysql", stmt, conn=conn)
            else:
                for chunk in chunked(normalized, 150):
                    mids = sorted({mid for mid, _, _ in chunk}, key=str)
                    ns = sorted({n_val for _, n_val, _ in chunk})
                    ff_cases = [
                        (and_(T_PSIDATA.c.Measure_ID == mid, func.trim(T_PSIDATA.c.N) == n_val), ff_val)
                        for mid, n_val, ff_val in chunk
                    ]
                    stmt = (
                        sa_update(T_PSIDATA)
                        .where(
                            and_(
                                T_PSIDATA.c.Measure_ID.in_(mids),
                                func.trim(T_PSIDATA.c.N).in_(ns),
                            )
                        )
                        .values(Filtr_Freq=sa_case(*ff_cases, else_=T_PSIDATA.c.Filtr_Freq))
                    )
                    execute_stmt("mysql", stmt, conn=conn)

    def delete_msk(self, msk: str) -> None:
        """Синхронное удаление МСК: векторизованный сброс Filtr_Freq=1E+30 и удаление Spektr_MSK."""
        msk_clean = str(msk).strip()
        with mysql_tx() as conn:
            msk_row = fetch_one(
                "mysql",
                sa_select(T_SPEKTR_MSK.c.Measure_ID, T_SPEKTR_MSK.c.Numbers)
                .where(T_SPEKTR_MSK.c.MSK == msk_clean)
                .limit(1),
                conn=conn,
            )
            if msk_row and msk_row.get("Measure_ID") is not None:
                nums = PsiNumbers(msk_row.get("Numbers")).numbers
                if nums:
                    mid = msk_row["Measure_ID"]
                    for n_chunk in chunked(nums, 500):
                        execute_stmt(
                            "mysql",
                            sa_update(T_PSIDATA)
                            .where(
                                and_(
                                    T_PSIDATA.c.Measure_ID == mid,
                                    func.trim(T_PSIDATA.c.N).in_(n_chunk),
                                )
                            )
                            .values(Filtr_Freq=str(FILTR_FREQ_SENTINEL)),
                            conn=conn,
                        )
            execute_stmt(
                "mysql",
                sa_delete(T_SPEKTR_MSK).where(T_SPEKTR_MSK.c.MSK == msk_clean),
                conn=conn,
            )
        self.rq.log_to_db(f"МСК {msk} удалена из Spektr_MSK")

    def get_msk_from_marker(self, number: str) -> str | None:
        """Аналог MSK.PSI.Data.getMskfromMarker."""
        n_clean = str(number).strip()
        row = fetch_one(
            "mysql",
            sa_select(T_MARKER.c.MSK)
            .where(and_(T_MARKER.c.Begin <= n_clean, T_MARKER.c.End >= n_clean))
            .order_by(T_MARKER.c.N.desc())
            .limit(1),
        )
        if row and row.get("MSK"):
            return str(row["MSK"])
        psi = fetch_one(
            "mysql",
            sa_select(T_PSIDATA.c.MSK)
            .where(T_PSIDATA.c.N == n_clean)
            .order_by(T_PSIDATA.c.Measure_ID.desc())
            .limit(1),
        )
        return str(psi["MSK"]) if psi and psi.get("MSK") else None

    def get_msk_note(self, msk: str) -> str | None:
        """Аналог MSK.PSI.Data.getMskNote."""
        row = fetch_one(
            "mysql",
            sa_select(T_MSK_RK.c.Note).where(T_MSK_RK.c.мскРеал == str(msk).strip()).limit(1),
        )
        if row and row.get("Note") is not None:
            return str(row["Note"])
        return None

    # ------------------------------------------------------------------
    # Диалог добавления МСК (addMskFrame + MSKRecord + testMeasure)
    # ------------------------------------------------------------------

    def test_measure_psi(self, measure_ids: list[str]) -> dict[str, bool]:
        """Пакетная проверка замеров ПСИ через SQLAlchemy expanding IN."""
        status_map: dict[str, bool] = {str(mid): False for mid in measure_ids}
        if not measure_ids:
            return status_map
        stmt = (
            sa_select(T_PSIDATA.c.Measure_ID)
            .distinct()
            .where(
                and_(
                    T_PSIDATA.c.Measure_ID.in_(bindparam("mids", expanding=True)),
                    T_PSIDATA.c.R.is_not(None),
                    T_PSIDATA.c.R > 0,
                    or_(
                        and_(T_PSIDATA.c.Fmax.is_not(None), T_PSIDATA.c.Fmax != 0),
                        and_(T_PSIDATA.c.Fmin.is_not(None), T_PSIDATA.c.Fmin != 0),
                    ),
                )
            )
        )
        rows = fetch_all("mysql", stmt, {"mids": measure_ids})
        for r in rows:
            mid = str(r.get("Measure_ID") or "")
            if mid in status_map:
                status_map[mid] = True
        return status_map

    def lookup_msk_for_add(self, msk_name: str, measure_id: str | None = None) -> MskAddLookupResult:
        """Собирает данные МСК из RqSql ([МСК], [Номенклатура]) и MySQL (marker, psidata)."""
        msk_clean = str(msk_name).strip()
        info = MskAddLookupResult(msk_name=msk_clean)
        info.msk_code = self.rq.get_msk_code(msk_clean)
        opts = self.rq.get_msk_options(msk_clean)
        nom_code = str(opts.get("КодНоменклатуры") or "")
        info.nom_code = nom_code
        if nom_code:
            nom = self.rq.get_nomenklatura_by_id(nom_code)
            info.nom_name = str(nom.get("наименование") or "")
            info.nominal = str(nom.get("частота") or "")

        marker = fetch_one(
            "mysql",
            sa_select(T_MARKER.c.Begin, T_MARKER.c.End).where(T_MARKER.c.MSK == msk_clean).limit(1),
        )
        if marker:
            info.marker_begin = str(marker.get("Begin") or "")
            info.marker_end = str(marker.get("End") or "")
            if info.marker_begin and info.marker_end:
                psi_mids = fetch_all(
                    "mysql",
                    sa_select(T_PSIDATA.c.Measure_ID)
                    .distinct()
                    .where(and_(T_PSIDATA.c.N >= info.marker_begin, T_PSIDATA.c.N <= info.marker_end))
                    .order_by(T_PSIDATA.c.Measure_ID.desc()),
                )
                all_mids = [str(r["Measure_ID"]) for r in psi_mids if r.get("Measure_ID") is not None]
            else:
                all_mids = []
        else:
            psi_mids = fetch_all(
                "mysql",
                sa_select(T_PSIDATA.c.Measure_ID)
                .distinct()
                .where(T_PSIDATA.c.MSK == msk_clean)
                .order_by(T_PSIDATA.c.Measure_ID.desc()),
            )
            all_mids = [str(r["Measure_ID"]) for r in psi_mids if r.get("Measure_ID") is not None]

        tested = self.test_measure_psi(all_mids)
        info.measure_ids = [mid for mid, ok in tested.items() if ok]

        chosen_mid = measure_id or (info.measure_ids[0] if len(info.measure_ids) == 1 else "")
        if chosen_mid:
            info.selected_measure_id = str(chosen_mid)
            p = T_PSIDATA.alias("p")
            s = T_SPEC.alias("s")
            prot = fetch_all(
                "mysql",
                sa_select(
                    p.c.N,
                    p.c.Spc,
                    (func.trim(func.coalesce(p.c.Status, "")) == "Годен").label("is_good"),
                    s.c.ID.label("Spc_ID"),
                )
                .select_from(p.outerjoin(s, s.c.Spc == p.c.Spc))
                .where(p.c.Measure_ID == chosen_mid)
                .order_by(p.c.N),
            )
            if prot:
                info.spc_name = str(prot[0].get("Spc") or "")
                if prot[0].get("Spc_ID") is not None:
                    info.spc_code = str(prot[0]["Spc_ID"])
                info.good_numbers = [str(r["N"]) for r in prot if r.get("is_good")]

        info.count_100 = self.rq.get_count_100(msk_clean)
        if info.msk_code:
            exists = fetch_one(
                "mysql",
                "SELECT MSK_ID FROM Spektr_MSK WHERE MSK_ID = :mid LIMIT 1",
                {"mid": info.msk_code},
            )
            info.already_in_spektr = exists is not None
        return info

    def save_msk_to_spektr(self, lookup: MskAddLookupResult) -> str:
        """Аналог MSKRecord.SaveToSpektr: добавление МСК в таблицу Spektr_MSK."""
        if lookup.count_100 <= 0:
            return "Недостаточный остаток в накопителе RQ (код 100 <= 0)"
        if lookup.already_in_spektr or (
            lookup.msk_code
            and fetch_one("mysql", "SELECT MSK_ID FROM Spektr_MSK WHERE MSK_ID = :id LIMIT 1", {"id": lookup.msk_code})
        ):
            return "МСК уже присутствует в БД"

        nums = PsiNumbers(lookup.good_numbers)
        user = get_current_user_context()["login"]
        now_date = datetime.now().strftime("%Y-%m-%d")

        execute_stmt(
            "mysql",
            """
            INSERT INTO Spektr_MSK (
                MSK, MSK_ID, Spc_ID, Measure_ID, Nom_ID,
                Numbers, Count, Nominal, Date_add, User
            ) VALUES (
                :msk, :msk_id, :spc_id, :measure_id, :nom_id,
                :numbers, :cnt, :nominal, :date_add, :usr
            )
            """,
            {
                "msk": lookup.msk_name,
                "msk_id": lookup.msk_code,
                "spc_id": lookup.spc_code,
                "measure_id": lookup.selected_measure_id,
                "nom_id": lookup.nom_code,
                "numbers": nums.get_str(),
                "cnt": nums.count,
                "nominal": lookup.nominal,
                "date_add": now_date,
                "usr": user,
            },
        )
        self.rq.log_to_db(
            f"МСК добавлена в БД {lookup.msk_name} Количество={nums.count} ID={lookup.selected_measure_id}",
            user,
        )
        return "МСК добавлена"

    # ------------------------------------------------------------------
    # CRUD комплектов (Spektr_Komplekt_ID, Spektr_Komplekt)
    # ------------------------------------------------------------------

    def get_spektr_id_list(self) -> list[dict[str, Any]]:
        return self.get_spektr_id_one(None)

    def get_spektr_id_one(self, komplekt_id: str | int | None) -> list[dict[str, Any]]:
        if komplekt_id is not None:
            return fetch_all(
                "mysql",
                "SELECT ID, Type, DateTime, Serial_N FROM Spektr_Komplekt_ID WHERE ID = :id",
                {"id": komplekt_id},
            )
        return fetch_all(
            "mysql",
            "SELECT ID, Type, DateTime, Serial_N FROM Spektr_Komplekt_ID ORDER BY ID DESC",
        )

    def create_spektr_id(self, filter_type: int, serial_n: str = "") -> str:
        user_ctx = get_current_user_context()
        dt_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        new_id = insert_and_get_id(
            "mysql",
            """
            INSERT INTO Spektr_Komplekt_ID (Type, DateTime, Operator, Serial_N)
            VALUES (:ftype, :dt, :op, :sn)
            """,
            {
                "ftype": str(filter_type),
                "dt": dt_str,
                "op": user_ctx["full_name"],
                "sn": serial_n,
            },
        )
        return str(new_id)

    def update_spektr_id(self, komplekt_id: str, serial_n: str) -> None:
        user_ctx = get_current_user_context()
        dt_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        execute_stmt(
            "mysql",
            """
            UPDATE Spektr_Komplekt_ID
            SET Serial_N = :sn, DateTime = :dt, Operator = :op
            WHERE ID = :id
            """,
            {
                "sn": serial_n,
                "dt": dt_str,
                "op": user_ctx["full_name"],
                "id": komplekt_id,
            },
        )

    def load_komplekt_data(self, komplekt_id: str) -> list[dict[str, Any]]:
        return fetch_all(
            "mysql",
            """
            SELECT Komplekt_ID, Position, Serial_N, Type,
                   N1, MSK1, Measure_ID1, Cn1,
                   N2, MSK2, Measure_ID2, Cn2
            FROM Spektr_Komplekt
            WHERE Komplekt_ID = :id
            """,
            {"id": komplekt_id},
        )

    def save_spektr_blok(self, data: dict[str, Any]) -> None:
        self.save_spektr_bloks_batch([data])

    def save_spektr_bloks_batch(self, rows: list[dict[str, Any]]) -> None:
        """Пакетная запись всех позиций комплекта за 1 транзакцию."""
        payloads = [
            {
                "Komplekt_ID": d.get("Komplekt_ID"),
                "Position": d.get("Position"),
                "Serial_N": d.get("Serial_N", ""),
                "Type": d.get("Type"),
                "N1": d.get("N1"),
                "MSK1": d.get("MSK1"),
                "Measure_ID1": d.get("Measure_ID1"),
                "Cn1": d.get("Cn1"),
                "N2": d.get("N2"),
                "MSK2": d.get("MSK2"),
                "Measure_ID2": d.get("Measure_ID2"),
                "Cn2": d.get("Cn2"),
            }
            for d in rows
        ]
        execute_batch(
            "mysql",
            """
            INSERT INTO Spektr_Komplekt (
                Komplekt_ID, Position, Serial_N, Type,
                N1, MSK1, Measure_ID1, Cn1,
                N2, MSK2, Measure_ID2, Cn2
            ) VALUES (
                :Komplekt_ID, :Position, :Serial_N, :Type,
                :N1, :MSK1, :Measure_ID1, :Cn1,
                :N2, :MSK2, :Measure_ID2, :Cn2
            )
            """,
            payloads,
        )

    def remove_spektr_data(self, komplekt_id: str) -> None:
        execute_stmt(
            "mysql",
            "DELETE FROM Spektr_Komplekt WHERE Komplekt_ID = :id",
            {"id": komplekt_id},
        )

    def delete_spektr_komplekt_record(self, komplekt_id: str) -> None:
        self.remove_spektr_data(komplekt_id)
        execute_stmt(
            "mysql",
            "DELETE FROM Spektr_Komplekt_ID WHERE ID = :id",
            {"id": komplekt_id},
        )

    # ------------------------------------------------------------------
    # Пакетный алгоритм подбора пар резонаторов (без циклов SQL)
    # ------------------------------------------------------------------

    @staticmethod
    def test_nominals(komplekt_freq_list: list[dict[str, Any]], msk_nom_list: list[str]) -> list[str]:
        """Возвращает отсутствующие номинальные частоты комплекта."""
        avail = {_fmt_nominal_value(x) for x in msk_nom_list}
        missing: list[str] = []
        for row in komplekt_freq_list:
            f_val = _fmt_nominal_value(row["Freq"])
            if f_val not in avail:
                missing.append(str(row["Freq"]))
        return missing

    @staticmethod
    def _is_f(res1: dict[str, Any], res2: dict[str, Any]) -> bool:
        try:
            f1 = float(res1.get("Filtr_Freq"))
            f2 = float(res2.get("Filtr_Freq"))
            return abs(f2 - f1) <= DELTA_F_LIMIT_HZ
        except (TypeError, ValueError):
            return False

    @staticmethod
    def _is_r(res: dict[str, Any]) -> bool:
        try:
            return float(res.get("R")) <= R_MAX_OHM
        except (TypeError, ValueError):
            return False

    @staticmethod
    def _get_block_min_r(data: list[dict[str, Any]]) -> dict[str, Any]:
        if not data:
            return {}
        return min(data, key=lambda item: float(item.get("R") or 0))

    @staticmethod
    def _get_block_max_r(
        data: list[dict[str, Any]], border: bool, res1_number: str
    ) -> dict[str, Any]:
        best: dict[str, Any] = {}
        max_r = -1.0
        for item in data:
            if str(item.get("N")) == res1_number:
                continue
            r_val = float(item.get("R") or 0)
            if r_val > max_r and (not border or r_val < R_MAX_OHM):
                max_r = r_val
                best = item
        return best

    @staticmethod
    def _get_block_min_f(
        data: list[dict[str, Any]], border: bool, res1_number: str
    ) -> dict[str, Any]:
        best: dict[str, Any] = {}
        min_f = float("inf")
        for item in data:
            if str(item.get("N")) == res1_number:
                continue
            f_val = abs(float(item.get("Filtr_Freq") or 0))
            r_val = float(item.get("R") or 0)
            if f_val <= min_f and (not border or r_val < R_MAX_OHM):
                min_f = f_val
                best = item
        return best

    def match_pair_from_pool(
        self,
        pool: list[dict[str, Any]],
        borders: SpektrBorders | None = None,
        reserved_keys: set[tuple[str, str]] | None = None,
    ) -> list[dict[str, Any]]:
        """Быстрый матричный подбор пары резонаторов (O(N) группировка + учёт блокировок)."""
        if not pool:
            return []

        b = borders or self.get_borders()
        buckets: dict[tuple[str, str], list[dict[str, Any]]] = {}

        for row in pool:
            if reserved_keys and _res_key(row) in reserved_keys:
                continue
            gf = row.get("GroupF")
            gt = row.get("GroupTCH")
            if not gf or not gt:
                gf, gt = self.classify_block_group(row, b)
                copy_row = dict(row)
                copy_row["GroupF"] = gf
                copy_row["GroupTCH"] = gt
            else:
                copy_row = row
            buckets.setdefault((gf, gt), []).append(copy_row)

        if not buckets:
            return []

        for _, f1, tch1, f2, tch2 in PRIORITY_LIST:
            g1 = buckets.get((f1, tch1))
            g2 = buckets.get((f2, tch2))
            if not g1 or not g2:
                continue
            res1 = self._get_block_min_r(g1)
            if not res1:
                continue
            try:
                f1_val = float(res1.get("Filtr_Freq"))
            except (TypeError, ValueError):
                continue

            g2_filtered = []
            for cand in g2:
                try:
                    if abs(float(cand.get("Filtr_Freq")) - f1_val) <= DELTA_F_LIMIT_HZ:
                        g2_filtered.append(cand)
                except (TypeError, ValueError):
                    continue
            if not g2_filtered:
                continue

            res1_num = str(res1.get("N"))
            need_r_border = not self._is_r(res1)
            if f1 == "IV":
                res2 = self._get_block_min_f(g2_filtered, need_r_border, res1_num)
            else:
                res2 = self._get_block_max_r(g2_filtered, need_r_border, res1_num)
            if res2:
                return [dict(res1), dict(res2)]
        return []

    def preload_pools_for_type(
        self,
        filter_type: str | int,
        target_nominals: list[float] | None = None,
        profile: list[tuple[str, float]] | None = None,
    ) -> dict[float, list[dict[str, Any]]]:
        """Векторизованная предзагрузка пула резонаторов: фильтрация и классификация GroupF/GroupTCH в SQL."""
        t_prev = time.perf_counter()

        def _mark(name: str) -> None:
            nonlocal t_prev
            if profile is None:
                return
            now = time.perf_counter()
            profile.append((name, (now - t_prev) * 1000.0))
            t_prev = now

        freq_rows = self.get_freq_list(filter_type)
        freq_set = (
            {_fmt_nominal_value(x) for x in target_nominals}
            if target_nominals is not None
            else {_fmt_nominal_value(r["Freq"]) for r in freq_rows if r.get("Freq") is not None}
        )
        _mark("список частот типа")
        if not freq_set:
            return {}

        msk_stmt = (
            sa_select(
                T_SPEKTR_MSK.c.MSK,
                T_SPEKTR_MSK.c.MSK_ID,
                T_SPEKTR_MSK.c.Nominal,
                T_SPEKTR_MSK.c.Count,
                T_SPEKTR_MSK.c.Numbers,
                T_SPEKTR_MSK.c.Measure_ID,
            )
            .where(
                and_(
                    T_SPEKTR_MSK.c.Count > 0,
                    T_SPEKTR_MSK.c.Measure_ID.is_not(None),
                    func.round(T_SPEKTR_MSK.c.Nominal + literal_column("0e0"), 3).in_(sorted(freq_set)),
                )
            )
            .order_by(T_SPEKTR_MSK.c.MSK_ID)
        )
        selected_msks = fetch_all("mysql", msk_stmt)
        _mark(f"SQL Spektr_MSK ({len(selected_msks)} строк)")
        if not selected_msks:
            return {}

        msk_entries: list[tuple[float, str, str, set[str]]] = []
        mid_to_nom_msk: dict[str, list[tuple[float, str, set[str]]]] = {}
        all_mids: list[Any] = []
        mid_seen: set[str] = set()
        all_allowed_ns: set[str] = set()

        for r in selected_msks:
            allowed = set(PsiNumbers(r.get("Numbers")).numbers)
            if not allowed:
                continue
            nom_d = _fmt_nominal_value(r.get("Nominal") or 0)
            msk_name = str(r.get("MSK") or "")
            mid_val = r["Measure_ID"]
            mid_s = str(mid_val)
            msk_entries.append((nom_d, msk_name, mid_s, allowed))
            mid_to_nom_msk.setdefault(mid_s, []).append((nom_d, msk_name, allowed))
            all_allowed_ns.update(allowed)
            if mid_s not in mid_seen:
                mid_seen.add(mid_s)
                all_mids.append(mid_val)

        if not all_mids or not all_allowed_ns:
            return {}

        borders = self.get_borders()
        _mark(f"индекс МСК/номеров (mids={len(all_mids)}, N={len(all_allowed_ns)})")

        # --- Быстрый SQL psidata ---
        # Старый вариант тормозил из‑за:
        # 1) коррелированного scalar subquery по marker на КАЖДУЮ строку
        # 2) CASE GroupF/GroupTCH + IN в WHERE (мешает индексам)
        # 3) огромного IN по тысячам номеров N
        # Теперь: простой SELECT по Measure_ID, фильтр N/групп/маркер — в Python.
        p = T_PSIDATA.alias("p")
        psi_raw: list[dict[str, Any]] = []
        # Крупнее чанки — меньше round-trip; без ORDER BY (сортировка не нужна для пула)
        for mid_chunk in chunked(all_mids, 800):
            psi_stmt = (
                sa_select(
                    p.c.Measure_ID,
                    p.c.MSK,
                    p.c.N,
                    p.c.Fmax,
                    p.c.Fmin,
                    p.c.Filtr_Freq,
                    p.c.R,
                    p.c.RR1,
                )
                .where(
                    and_(
                        p.c.Measure_ID.in_(mid_chunk),
                        p.c.Filtr_Freq.is_not(None),
                        p.c.Filtr_Freq != "",
                    )
                )
            )
            psi_raw.extend(fetch_all("mysql", psi_stmt))
        _mark(f"SQL psidata raw ({len(psi_raw)} строк)")

        # Маркеры одним запросом (вместо correlated subquery)
        marker_rows = fetch_all(
            "mysql",
            sa_select(
                T_MARKER.c.MSK,
                T_MARKER.c.Begin,
                T_MARKER.c.End,
                T_MARKER.c.N,
            ).order_by(T_MARKER.c.N.desc()),
        )
        _mark(f"SQL marker ({len(marker_rows)} строк)")
        marker_cache: dict[str, str] = {}

        def _resolve_marker(n_val: Any) -> str:
            n_str = str(n_val or "").strip()
            if not n_str:
                return ""
            cached = marker_cache.get(n_str)
            if cached is not None:
                return cached
            found = ""
            for mk in marker_rows:
                b = str(mk.get("Begin") or "").strip()
                e = str(mk.get("End") or "").strip()
                if b and e and b <= n_str <= e:
                    found = str(mk.get("MSK") or "").strip()
                    break
            marker_cache[n_str] = found
            return found

        # Фильтрация + классификация групп в Python
        psi_rows: list[dict[str, Any]] = []
        skipped_ff = 0
        skipped_n = 0
        skipped_grp = 0
        for row in psi_raw:
            mid_s = str(row.get("Measure_ID") or "")
            n_str = str(row.get("N") or "").strip()
            # Отсекаем номера, которых нет ни в одной Spektr_MSK.Numbers для этого Measure_ID
            entries = mid_to_nom_msk.get(mid_s)
            if not entries:
                continue
            if not any(n_str in allowed for _, _, allowed in entries):
                skipped_n += 1
                continue
            try:
                ff = float(row.get("Filtr_Freq"))
            except (TypeError, ValueError):
                skipped_ff += 1
                continue
            if abs(ff) >= FILTR_FREQ_VISIBLE_THRESHOLD:
                skipped_ff += 1
                continue
            gf, gt = self.classify_block_group(row, borders)
            if gf not in ("I", "II", "III", "IV") or gt not in ("А", "Б"):
                skipped_grp += 1
                continue
            row = dict(row)
            row["N"] = n_str
            row["GroupF"] = gf
            row["GroupTCH"] = gt
            row["MarkerMSK"] = _resolve_marker(n_str)
            psi_rows.append(row)
        _mark(
            f"фильтр/группы Python (ok={len(psi_rows)}, skip N={skipped_n}, ff={skipped_ff}, grp={skipped_grp})"
        )
        if not psi_rows:
            return {}

        relevant_msks: set[str] = {msk_name for _, msk_name, _, _ in msk_entries}
        for r in psi_rows:
            if r.get("MarkerMSK"):
                relevant_msks.add(str(r["MarkerMSK"]))

        notes_map: dict[str, str] = {}
        for msk_chunk in chunked(sorted(relevant_msks), 500):
            note_rows = fetch_all(
                "mysql",
                sa_select(T_MSK_RK.c.мскРеал.label("msk_real"), T_MSK_RK.c.Note).where(
                    T_MSK_RK.c.мскРеал.in_(msk_chunk)
                ),
            )
            for nr in note_rows:
                if nr.get("msk_real") is not None and nr.get("Note") is not None:
                    notes_map[str(nr["msk_real"])] = str(nr["Note"])
        _mark(f"заметки МСК ({len(notes_map)} шт.)")

        pools_by_nom: dict[float, list[dict[str, Any]]] = {}
        for psi in psi_rows:
            mid_s = str(psi.get("Measure_ID") or "")
            n_str = str(psi.get("N") or "").strip()
            marker_msk = str(psi.get("MarkerMSK") or "")
            for nom_d, msk_name, allowed in mid_to_nom_msk.get(mid_s, ()):
                if n_str not in allowed:
                    continue
                real_msk = marker_msk or msk_name
                enriched = {
                    "Measure_ID": psi.get("Measure_ID"),
                    "MSK": real_msk,
                    "N": psi.get("N"),
                    "Fmax": psi.get("Fmax"),
                    "Fmin": psi.get("Fmin"),
                    "Filtr_Freq": psi.get("Filtr_Freq"),
                    "R": psi.get("R"),
                    "RR1": psi.get("RR1"),
                    "GroupF": psi.get("GroupF"),
                    "GroupTCH": psi.get("GroupTCH"),
                    "Note": notes_map.get(real_msk),
                }
                pools_by_nom.setdefault(nom_d, []).append(enriched)

        _mark(f"сборка пулов ({len(pools_by_nom)} номиналов)")
        return pools_by_nom

    def match_nominals_batch(
        self,
        filter_type: str | int,
        slots: list[dict[str, str]],
        reserved_keys: set[tuple[str, str]],
        profile: list[tuple[str, float]] | None = None,
    ) -> list[dict[str, Any]]:
        """Пакетный подбор пар сразу для списка позиций комплекта без циклов SQL.

        Возвращает список результатов для каждого слота:
          {"position": pos, "freq": freq_str, "pair": [res1, res2] | []}
        и сразу пополняет reserved_keys.

        profile — опциональный список (шаг, мс) для разбивки времени.
        """
        t_prev = time.perf_counter()

        def _mark(name: str) -> None:
            nonlocal t_prev
            if profile is None:
                return
            now = time.perf_counter()
            profile.append((name, (now - t_prev) * 1000.0))
            t_prev = now

        target_noms = [_fmt_nominal_value(s["Freq"]) for s in slots if s.get("Freq")]
        _mark("подготовка списка номиналов")

        preload_profile: list[tuple[str, float]] = []
        pools = self.preload_pools_for_type(
            filter_type, target_noms, profile=preload_profile
        )
        if profile is not None:
            # Детальные шаги пула уже содержат полное время предзагрузки
            for step_name, step_ms in preload_profile:
                profile.append((f"пул: {step_name}", step_ms))
            # сдвигаем t_prev, чтобы следующий _mark не дублировал время пула
            t_prev = time.perf_counter()
        else:
            _mark("предзагрузка пулов")

        borders = self.get_borders()
        _mark("загрузка границ отбраковки")

        results: list[dict[str, Any]] = []
        empty_pool = 0
        matched = 0
        for slot in slots:
            pos = str(slot.get("Position") or "")
            freq_str = str(slot.get("Freq") or "")
            if not freq_str:
                continue
            nom_d = _fmt_nominal_value(freq_str)
            pool = pools.get(nom_d, [])
            if not pool:
                empty_pool += 1
            pair = self.match_pair_from_pool(pool, borders=borders, reserved_keys=reserved_keys)
            if len(pair) == 2:
                reserved_keys.add(_res_key(pair[0]))
                reserved_keys.add(_res_key(pair[1]))
                matched += 1
            results.append({"position": pos, "freq": freq_str, "pair": pair})
        _mark(f"подбор пар по слотам ({len(slots)} поз., пустых пулов {empty_pool}, пар {matched})")

        if profile is not None:
            pool_sizes = sorted((len(v) for v in pools.values()), reverse=True)
            total_res = sum(pool_sizes)
            top = ", ".join(str(x) for x in pool_sizes[:5]) if pool_sizes else "—"
            profile.append(
                (
                    f"сводка пулов: номиналов={len(pools)}, резонаторов={total_res}, top размеров=[{top}]",
                    0.0,
                )
            )
        return results

    def get_join_blocks(
        self,
        filter_type: str | int,
        nominal: str | float,
        reserved_keys: set[tuple[str, str]] | None = None,
    ) -> list[dict[str, Any]]:
        """Подбор пары резонаторов заданного номинала (пакетно, с учётом reserved_keys)."""
        nom_d = _fmt_nominal_value(nominal)
        pools = self.preload_pools_for_type(filter_type, [nom_d])
        return self.match_pair_from_pool(pools.get(nom_d, []), reserved_keys=reserved_keys)
