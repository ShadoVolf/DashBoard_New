"""Репозиторий и алгоритмы подбора резонаторов модуля «Комплектация Спектр».

Портирует классы Opr.Spektr.Data, Opr.Spektr.Options, MSK.PSI.Data и MSKRecord
на параметризованный SQLAlchemy + MySQL/MSSQL без обращения к Java-серверу.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from Spektr_Komplekt.constants import (
    DEFAULT_BORDERS,
    DELTA_F_LIMIT_HZ,
    FILTR_FREQ_VISIBLE_THRESHOLD,
    PRIORITY_LIST,
    R_MAX_OHM,
    FILTR_FREQ_SENTINEL,
)
from Spektr_Komplekt.db import (
    execute_stmt,
    fetch_all,
    fetch_one,
    get_current_user_context,
    insert_and_get_id,
)
from Spektr_Komplekt.models import MskAddLookupResult, PsiNumbers, SpektrBorders
from Spektr_Komplekt.rq_service import SpektrRQService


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


class SpektrRepository:
    """Доступ к БД MySQL (coordinator) и логика подбора комплектов Спектр."""

    def __init__(self, rq_service: SpektrRQService | None = None) -> None:
        self.rq = rq_service or SpektrRQService()
        self._borders_cache: SpektrBorders | None = None
        self.msk_count: int = 0
        self.res_count: int = 0
        self.nom_count: int = 0
        self.nom_list: list[str] = []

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
        existing = fetch_one(
            "mysql",
            "SELECT Login_ID FROM Spektr_Options WHERE Login_ID = :uid LIMIT 1",
            {"uid": uid},
        )
        if existing:
            execute_stmt(
                "mysql",
                """
                UPDATE Spektr_Options SET
                    GroupA_Fmin_min = :GroupA_Fmin_min,
                    GroupA_Fmin_max = :GroupA_Fmin_max,
                    GroupA_Fmax_min = :GroupA_Fmax_min,
                    GroupA_Fmax_max = :GroupA_Fmax_max,
                    GroupB_Fmin_min = :GroupB_Fmin_min,
                    GroupB_Fmin_max = :GroupB_Fmin_max,
                    GroupB_Fmax_min = :GroupB_Fmax_min,
                    GroupB_Fmax_max = :GroupB_Fmax_max,
                    GroupF_1_Min = :GroupF_1_Min,
                    GroupF_1_Max = :GroupF_1_Max,
                    GroupF_2_Min = :GroupF_2_Min,
                    GroupF_2_Max = :GroupF_2_Max,
                    GroupF_3_Min = :GroupF_3_Min,
                    GroupF_3_Max = :GroupF_3_Max,
                    GroupF_4_Min = :GroupF_4_Min,
                    GroupF_4_Max = :GroupF_4_Max
                WHERE Login_ID = :Login_ID
                """,
                data,
            )
        else:
            execute_stmt(
                "mysql",
                """
                INSERT INTO Spektr_Options (
                    Login_ID,
                    GroupA_Fmin_min, GroupA_Fmin_max, GroupA_Fmax_min, GroupA_Fmax_max,
                    GroupB_Fmin_min, GroupB_Fmin_max, GroupB_Fmax_min, GroupB_Fmax_max,
                    GroupF_1_Min, GroupF_1_Max, GroupF_2_Min, GroupF_2_Max,
                    GroupF_3_Min, GroupF_3_Max, GroupF_4_Min, GroupF_4_Max
                ) VALUES (
                    :Login_ID,
                    :GroupA_Fmin_min, :GroupA_Fmin_max, :GroupA_Fmax_min, :GroupA_Fmax_max,
                    :GroupB_Fmin_min, :GroupB_Fmin_max, :GroupB_Fmax_min, :GroupB_Fmax_max,
                    :GroupF_1_Min, :GroupF_1_Max, :GroupF_2_Min, :GroupF_2_Max,
                    :GroupF_3_Min, :GroupF_3_Max, :GroupF_4_Min, :GroupF_4_Max
                )
                """,
                data,
            )
        self._borders_cache = borders

    # ------------------------------------------------------------------
    # Классификация групп точности (F) и ТЧХ (А/Б) — паритет с Data.java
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
        if filter_type is not None and str(filter_type) != "Все":
            rows = fetch_all(
                "mysql",
                "SELECT Freq, Position FROM Spektr_Blocks WHERE Type = :ftype ORDER BY CAST(Position AS SIGNED)",
                {"ftype": str(filter_type)},
            )
        else:
            rows = fetch_all(
                "mysql",
                "SELECT Freq, Position FROM Spektr_Blocks ORDER BY Type, CAST(Position AS SIGNED)",
            )
        return rows

    def load_cn_data(self) -> list[dict[str, Any]]:
        return fetch_all("mysql", "SELECT F, Cn FROM Spektr_Cn ORDER BY F")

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
        label = f"{msk_str} ({_fmt_nominal_str(row.get('Nominal'))} кГц) {nom_code} - {cnt} шт."
        return {
            "msk": msk_str,
            "msk_id": str(row.get("MSK_ID") or ""),
            "nominal": _fmt_nominal_value(row.get("Nominal") or 0),
            "nominal_str": _fmt_nominal_str(row.get("Nominal") or 0),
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
        """Аналог Data.LoadMSKList: возвращает список МСК, счётчики и список доступных номиналов."""
        self.msk_count = 0
        self.res_count = 0
        self.nom_list = []

        blocks_pos = self.rq.get_spektr_blocks_map()
        target_freqs: list[float] = []
        if filter_type is not None and str(filter_type) != "Все" and freq is None:
            target_freqs = [float(r["Freq"]) for r in self.get_freq_list(filter_type) if r.get("Freq") is not None]

        rows = fetch_all(
            "mysql",
            "SELECT MSK, MSK_ID, Nominal, Count, Numbers, Measure_ID FROM Spektr_MSK ORDER BY MSK_ID",
        )

        items: list[dict[str, Any]] = []
        for row in rows:
            nom_d = _fmt_nominal_value(row.get("Nominal") or 0)
            cnt = int(row.get("Count") or 0)
            msk_name = str(row.get("MSK") or "")

            if filter_type is not None and str(filter_type) != "Все":
                if freq is None:
                    if nom_d in target_freqs and (cnt > 0 or show_blank):
                        items.append(self._format_msk_entry(row, blocks_pos))
                        self._plus_list_count(cnt, nom_d)
                else:
                    if float(freq) == nom_d and (cnt > 0 or show_blank):
                        items.append(self._format_msk_entry(row, blocks_pos))
                        self._plus_list_count(cnt, nom_d)
            else:
                if cnt > 0 or show_blank:
                    if test_rq:
                        nums = PsiNumbers(row.get("Numbers"))
                        if nums.count == 0:
                            self.update_msk_numbers(msk_name, nums)
                            self.rq.test_msk_rq({msk_name: {"MSK": msk_name, "Count": 0, "Numbers": nums.numbers}})
                    items.append(self._format_msk_entry(row, blocks_pos))
                    self._plus_list_count(cnt, nom_d)
                else:
                    if test_rq and not self.rq.is_close_msk(msk_name):
                        nums = PsiNumbers(row.get("Numbers"))
                        self.rq.test_msk_rq({msk_name: {"MSK": msk_name, "Count": 0, "Numbers": nums.numbers}})

        self.nom_count = len(self.nom_list)
        return {
            "items": items,
            "counts": {
                "MSK": self.msk_count,
                "Resonator": self.res_count,
                "Nominal": self.nom_count,
            },
            "nom_list": list(self.nom_list),
        }

    def _plus_list_count(self, count: int, nom_d: float) -> None:
        self.msk_count += 1
        self.res_count += int(count)
        nom_str = str(nom_d)
        if nom_str not in self.nom_list:
            self.nom_list.append(nom_str)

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

        allowed = PsiNumbers(msk_row.get("Numbers"))
        return [r for r in rows if allowed.contains(str(r.get("N") or ""))]

    def load_msk_data(self, msk: str) -> list[dict[str, Any]]:
        return self.load_number_data(msk, n=None, is_exist=True)

    def get_msk_numbers(self, msk: str) -> PsiNumbers:
        row = fetch_one(
            "mysql",
            "SELECT Numbers FROM Spektr_MSK WHERE MSK = :msk LIMIT 1",
            {"msk": str(msk).strip()},
        )
        nums = PsiNumbers()
        if row and row.get("Numbers"):
            nums.set_numbers(str(row["Numbers"]))
        return nums

    def update_msk_numbers(self, msk: str, nums: PsiNumbers) -> None:
        execute_stmt(
            "mysql",
            """
            UPDATE Spektr_MSK
            SET Numbers = :numbers, Count = :cnt
            WHERE MSK = :msk
            """,
            {
                "numbers": nums.get_str(),
                "cnt": nums.count,
                "msk": str(msk).strip(),
            },
        )

    def update_psi_filtr_freq(self, rows: list[dict[str, Any]]) -> None:
        """Аналог MSK.PSI.Data.UpdatePsiData('Filtr_Freq', ...)."""
        for r in rows:
            val = r.get("Filtr_Freq")
            filtr_val = str(val).strip() if val is not None and str(val).strip() != "" else "0"
            execute_stmt(
                "mysql",
                """
                UPDATE psidata
                SET Filtr_Freq = :ff
                WHERE N = :n AND Measure_ID = :mid
                """,
                {
                    "ff": filtr_val,
                    "n": str(r.get("N") or ""),
                    "mid": r.get("Measure_ID"),
                },
            )

    def delete_msk(self, msk: str) -> None:
        """Аналог Data.deleteMSK: сбрасывает Filtr_Freq=1E+30 и удаляет МСК из Spektr_MSK."""
        msk_rows = self.load_msk_data(msk)
        for r in msk_rows:
            r["Filtr_Freq"] = str(FILTR_FREQ_SENTINEL)
        if msk_rows:
            self.update_psi_filtr_freq(msk_rows)
        execute_stmt(
            "mysql",
            "DELETE FROM Spektr_MSK WHERE MSK = :msk",
            {"msk": str(msk).strip()},
        )
        self.rq.log_to_db(f"МСК {msk} удалена из Spektr_MSK")

    def get_msk_from_marker(self, number: str) -> str | None:
        """Аналог MSK.PSI.Data.getMskfromMarker (таблица marker вместо HTTP Search)."""
        row = fetch_one(
            "mysql",
            """
            SELECT MSK FROM marker
            WHERE :n BETWEEN Begin AND End
            ORDER BY N DESC
            LIMIT 1
            """,
            {"n": str(number).strip()},
        )
        if row and row.get("MSK"):
            return str(row["MSK"])
        # Запасной поиск по psidata
        psi = fetch_one(
            "mysql",
            "SELECT MSK FROM psidata WHERE N = :n ORDER BY Measure_ID DESC LIMIT 1",
            {"n": str(number).strip()},
        )
        return str(psi["MSK"]) if psi and psi.get("MSK") else None

    def get_msk_note(self, msk: str) -> str | None:
        """Аналог MSK.PSI.Data.getMskNote."""
        row = fetch_one(
            "mysql",
            "SELECT Note FROM msk_rk WHERE `мскРеал` = :msk LIMIT 1",
            {"msk": str(msk).strip()},
        )
        if row and row.get("Note") is not None:
            return str(row["Note"])
        return None

    # ------------------------------------------------------------------
    # Диалог добавления МСК (addMskFrame + MSKRecord + testMeasure)
    # ------------------------------------------------------------------

    def test_measure_psi(self, measure_ids: list[str]) -> dict[str, bool]:
        """Аналог Data.testMeasure: True, если есть замер с (Fmax!=0 or Fmin!=0) и R>0."""
        status_map: dict[str, bool] = {}
        for mid in measure_ids:
            rows = fetch_all(
                "mysql",
                "SELECT Fmax, Fmin, R FROM psidata WHERE Measure_ID = :mid",
                {"mid": mid},
            )
            valid = False
            for r in rows:
                fmax = r.get("Fmax")
                fmin = r.get("Fmin")
                r_val = r.get("R")
                if fmax is not None and fmin is not None and r_val is not None:
                    if (float(fmax) != 0 or float(fmin) != 0) and float(r_val) > 0:
                        valid = True
                        break
            status_map[str(mid)] = valid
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
            "SELECT Begin, End FROM marker WHERE MSK = :msk LIMIT 1",
            {"msk": msk_clean},
        )
        if marker:
            info.marker_begin = str(marker.get("Begin") or "")
            info.marker_end = str(marker.get("End") or "")
            # Ищем Measure_ID по диапазону номеров маркировки
            if info.marker_begin and info.marker_end:
                psi_mids = fetch_all(
                    "mysql",
                    """
                    SELECT DISTINCT Measure_ID
                    FROM psidata
                    WHERE N >= :b AND N <= :e
                    ORDER BY Measure_ID DESC
                    """,
                    {"b": info.marker_begin, "e": info.marker_end},
                )
                all_mids = [str(r["Measure_ID"]) for r in psi_mids if r.get("Measure_ID") is not None]
            else:
                all_mids = []
        else:
            psi_mids = fetch_all(
                "mysql",
                "SELECT DISTINCT Measure_ID FROM psidata WHERE MSK = :msk ORDER BY Measure_ID DESC",
                {"msk": msk_clean},
            )
            all_mids = [str(r["Measure_ID"]) for r in psi_mids if r.get("Measure_ID") is not None]

        tested = self.test_measure_psi(all_mids)
        info.measure_ids = [mid for mid, ok in tested.items() if ok]

        chosen_mid = measure_id or (info.measure_ids[0] if len(info.measure_ids) == 1 else "")
        if chosen_mid:
            info.selected_measure_id = str(chosen_mid)
            prot = fetch_all(
                "mysql",
                "SELECT N, Spc, Status FROM psidata WHERE Measure_ID = :mid ORDER BY N",
                {"mid": chosen_mid},
            )
            if prot:
                spc_name = str(prot[0].get("Spc") or "")
                info.spc_name = spc_name
                if spc_name:
                    spc_row = fetch_one(
                        "mysql",
                        "SELECT ID FROM specification WHERE Spc = :spc LIMIT 1",
                        {"spc": spc_name},
                    )
                    if spc_row and spc_row.get("ID") is not None:
                        info.spc_code = str(spc_row["ID"])
                info.good_numbers = [
                    str(r["N"]) for r in prot if str(r.get("Status") or "").strip() == "Годен"
                ]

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
        execute_stmt(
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
            {
                "Komplekt_ID": data.get("Komplekt_ID"),
                "Position": data.get("Position"),
                "Serial_N": data.get("Serial_N", ""),
                "Type": data.get("Type"),
                "N1": data.get("N1"),
                "MSK1": data.get("MSK1"),
                "Measure_ID1": data.get("Measure_ID1"),
                "Cn1": data.get("Cn1"),
                "N2": data.get("N2"),
                "MSK2": data.get("MSK2"),
                "Measure_ID2": data.get("Measure_ID2"),
                "Cn2": data.get("Cn2"),
            },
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
    # Алгоритм подбора пар резонаторов (Data.getJoinBloks + PrioritetList)
    # ------------------------------------------------------------------

    @staticmethod
    def test_nominals(komplekt_freq_list: list[dict[str, Any]], msk_nom_list: list[str]) -> list[str]:
        """Возвращает отсутствующие номинальные частоты комплекта."""
        missing: list[str] = []
        avail = [float(x) for x in msk_nom_list]
        for row in komplekt_freq_list:
            f_val = float(row["Freq"])
            if not any(a == f_val for a in avail):
                missing.append(str(row["Freq"]))
        return missing

    def _get_msk_for_nominal(self, nominal: str | float, filter_type: str | int) -> list[str]:
        res = self.load_msk_list(filter_type=str(filter_type), freq=str(nominal), show_blank=False, test_rq=False)
        return [item["msk"] for item in res["items"]]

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
    def _get_blocks_with_group(data: list[dict[str, Any]], group_f: str, group_tch: str) -> list[dict[str, Any]]:
        return [
            r for r in data
            if r.get("GroupF") == group_f and r.get("GroupTCH") == group_tch
        ]

    @classmethod
    def _get_blocks_with_delta_f(cls, data: list[dict[str, Any]], ref_res: dict[str, Any]) -> list[dict[str, Any]]:
        return [r for r in data if cls._is_f(ref_res, r)]

    @staticmethod
    def _get_block_min_r(data: list[dict[str, Any]], border: bool) -> dict[str, Any]:
        if not data:
            return {}
        result = data[0]
        min_r = float(data[0].get("R") or 0)
        for item in data:
            r_val = float(item.get("R") or 0)
            if r_val < min_r:
                min_r = r_val
                if not border or r_val < R_MAX_OHM:
                    result = item
        return result

    @staticmethod
    def _get_block_max_r(data: list[dict[str, Any]], border: bool, res1_number: str) -> dict[str, Any]:
        result: dict[str, Any] = {}
        max_r = -1.0
        for item in data:
            if str(item.get("N")) == str(res1_number):
                continue
            r_val = float(item.get("R") or 0)
            if r_val > max_r:
                max_r = r_val
                if not border or r_val < R_MAX_OHM:
                    result = item
        return result

    @staticmethod
    def _get_block_min_f(data: list[dict[str, Any]], border: bool, res1_number: str) -> dict[str, Any]:
        if not data:
            return {}
        result: dict[str, Any] = {}
        min_f = abs(float(data[0].get("Filtr_Freq") or 0))
        for item in data:
            if str(item.get("N")) == str(res1_number):
                continue
            f_val = abs(float(item.get("Filtr_Freq") or 0))
            r_val = float(item.get("R") or 0)
            if f_val <= min_f:
                min_f = f_val
                if not border or r_val < R_MAX_OHM:
                    result = item
        return result

    def match_pair_from_pool(
        self,
        pool: list[dict[str, Any]],
        borders: SpektrBorders | None = None,
    ) -> list[dict[str, Any]]:
        """Чистая функция подбора пары резонаторов из объединенного пула (для тестов и get_join_blocks)."""
        b = borders or self.get_borders()
        enriched: list[dict[str, Any]] = []
        for row in pool:
            copy_row = dict(row)
            gf, gt = self.classify_block_group(copy_row, b)
            copy_row["GroupF"] = gf
            copy_row["GroupTCH"] = gt
            enriched.append(copy_row)

        for _, f1, tch1, f2, tch2 in PRIORITY_LIST:
            g1 = self._get_blocks_with_group(enriched, f1, tch1)
            g2 = self._get_blocks_with_group(enriched, f2, tch2)
            if not g1 or not g2:
                continue
            res1 = self._get_block_min_r(g1, border=False)
            g2_filtered = self._get_blocks_with_delta_f(g2, res1)
            if f1 == "IV":
                res2 = self._get_block_min_f(g2_filtered, not self._is_r(res1), str(res1.get("N")))
            else:
                res2 = self._get_block_max_r(g2_filtered, not self._is_r(res1), str(res1.get("N")))
            if res2:
                return [res1, res2]
        return []

    def get_join_blocks(self, filter_type: str | int, nominal: str | float) -> list[dict[str, Any]]:
        """Аналог Data.getJoinBloks: подбирает пару резонаторов заданного номинала."""
        msk_names = self._get_msk_for_nominal(nominal, filter_type)
        pool: list[dict[str, Any]] = []
        for msk in msk_names:
            for row in self.load_msk_data(msk):
                # Обогащаем реальным номером МСК и примечанием (как SelectMSKForm.makeBlock)
                real_msk = self.get_msk_from_marker(str(row.get("N") or "")) or msk
                row["MSK"] = real_msk
                row["Note"] = self.get_msk_note(real_msk)
                pool.append(row)
        return self.match_pair_from_pool(pool)
