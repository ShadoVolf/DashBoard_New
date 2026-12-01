"""Модель комплекта фильтров «Спектр» (порт Opr.Spektr.Komplekt).

Управляет структурой блоков БР-1..БР-4 (43 позиции от -21 до +21),
подбором нагрузочных емкостей Cn, заменой отдельных резонаторов,
сохранением/удалением комплекта и списанием в БД RQ.
"""

from __future__ import annotations

from typing import Any

from Spektr_Komplekt.constants import BR_POSITIONS
from Spektr_Komplekt.models import PsiNumbers
from Spektr_Komplekt.repository import SpektrRepository


class SpektrKomplekt:
    """Порт класса Opr.Spektr.Komplekt."""

    def __init__(
        self,
        komplekt_id: str | None = None,
        filter_type: int = 1,
        repo: SpektrRepository | None = None,
    ) -> None:
        self.repo = repo or SpektrRepository()
        self.id: str = "0"
        self.serial_n: str = ""
        self.status: str = "New"
        self.type: int = filter_type if 1 <= int(filter_type) <= 15 else 1
        self.freq_list: list[dict[str, Any]] = []
        self.cn_table: list[dict[str, Any]] = self.repo.load_cn_data()
        self.blocks: dict[str, dict[str, Any]] = {}
        self.br: dict[str, list[str]] = {k: list(v) for k, v in BR_POSITIONS.items()}
        self.change_numbers: list[str] = []
        self.change_numbers_msk: dict[str, str] = {}

        if komplekt_id is not None and str(komplekt_id) != "0":
            self.status = "Load"
            self.id = str(komplekt_id)
            self._load()
        else:
            self.freq_list = self.repo.get_freq_list(self.type)
            self.create_blocks()

    @property
    def nominal_count(self) -> int:
        return len(self.freq_list)

    def get_id(self) -> str:
        return self.id if self.status != "New" else "0"

    def add_serial(self, serial: str) -> None:
        self.serial_n = str(serial or "").strip()

    def create_blocks(self) -> None:
        if len(self.freq_list) > 15 or self.freq_list:
            self.blocks = {}
            for row in self.freq_list:
                pos = str(row["Position"])
                self.blocks[pos] = {
                    "Position": pos,
                    "Freq": str(row["Freq"]),
                    "Blok1": None,
                    "Blok2": None,
                    "Exist": True,
                }

    @staticmethod
    def _create_empty_block(pos: str, is_exist: bool) -> dict[str, Any]:
        return {
            "Position": str(pos),
            "Freq": "",
            "Blok1": None,
            "Blok2": None,
            "Exist": is_exist,
        }

    def get_br(self, br_n: str | int) -> list[dict[str, Any]]:
        """Возвращает список позиций указанного блока БР-1..БР-4 (как Komplekt.getBR)."""
        key = str(br_n)
        result: list[dict[str, Any]] = []
        for pos in self.br.get(key, []):
            block = self.blocks.get(pos)
            if block is None:
                is_exist = any(str(f["Position"]) == pos for f in self.freq_list)
                result.append(self._create_empty_block(pos, is_exist))
            else:
                block["Exist"] = True
                result.append(block)
        return result

    def get_cn(self, res_data: dict[str, Any]) -> str:
        """Подбор ближайшей нагрузочной емкости Cn из таблицы Spektr_Cn по Filtr_Freq."""
        if not self.cn_table:
            return "0"
        try:
            res_frq = float(res_data.get("Filtr_Freq") or 0)
        except (TypeError, ValueError):
            return "0"

        best_cn = "0"
        best_delta = float("inf")
        for row in self.cn_table:
            try:
                f_val = float(row.get("F") or 0)
                delta = abs(res_frq - f_val)
                if delta <= best_delta:
                    best_delta = delta
                    best_cn = str(row.get("Cn") or "0")
            except (TypeError, ValueError):
                continue
        return best_cn

    def _create_block_n(self, n: str) -> dict[str, Any]:
        msk = self.repo.get_msk_from_marker(n)
        if not msk:
            return {}
        rows = self.repo.load_number_data(msk, n=n, is_exist=True)
        if not rows:
            return {}
        res = dict(rows[0])
        res["Cn"] = self.get_cn(res)
        res["MSK"] = msk
        res["Note"] = self.repo.get_msk_note(msk)
        gf, gt = self.repo.classify_block_group(res)
        res["GroupF"] = gf
        res["GroupTCH"] = gt
        return res

    def _add_change_number(self, n: str, msk: str) -> None:
        if n not in self.change_numbers:
            self.change_numbers.append(n)
            self.change_numbers_msk[n] = msk

    def change_resonator(self, n: str, position: str, block_key: str) -> bool:
        """Заменяет резонатор на указанной позиции в Blok1 или Blok2."""
        res = self._create_block_n(n)
        if not res:
            return False
        slot = self.blocks.get(str(position))
        if slot is None:
            return False
        old_res = slot.get(block_key)
        if old_res and old_res.get("N"):
            self._add_change_number(str(old_res["N"]), str(old_res.get("MSK") or ""))
        slot[block_key] = res
        return True

    def add_block_data(self, pair: list[dict[str, Any]], nominal: str | float) -> bool:
        """Добавляет подобранную пару резонаторов на позицию по номиналу."""
        if len(pair) < 2:
            return False
        res1 = dict(pair[0])
        res2 = dict(pair[1])
        target_nom = float(nominal)
        pos = ""
        for row in self.freq_list:
            if float(row["Freq"]) == target_nom:
                pos = str(row["Position"])
                break
        if not pos or pos not in self.blocks:
            return False

        slot = self.blocks[pos]
        if len(res1) > 1:
            res1["Cn"] = self.get_cn(res1)
        if len(res2) > 1:
            res2["Cn"] = self.get_cn(res2)
        slot["Blok1"] = res1
        slot["Blok2"] = res2
        return True

    def get_empty_positions(self) -> list[dict[str, str]]:
        """Возвращает позиции комплекта, где отсутствует Blok1 или Blok2."""
        result: list[dict[str, str]] = []
        for pos, slot in self.blocks.items():
            if slot.get("Blok1") is None or slot.get("Blok2") is None:
                result.append({"Position": str(pos), "Freq": str(slot.get("Freq") or "")})
        return result

    def get_msk_list(self) -> dict[str, dict[str, Any]]:
        """Группирует использованные резонаторы комплекта по МСК с подсчётом штук."""
        msk_list: dict[str, dict[str, Any]] = {}
        for slot in self.blocks.values():
            for key in ("Blok1", "Blok2"):
                res = slot.get(key)
                if not res or not res.get("MSK"):
                    continue
                msk = str(res["MSK"])
                n_str = str(res.get("N") or "")
                if msk in msk_list:
                    msk_list[msk]["Count"] += 1
                    msk_list[msk]["Numbers"] = f"{msk_list[msk]['Numbers']}, {n_str}"
                else:
                    msk_list[msk] = {
                        "MSK": msk,
                        "Count": 1,
                        "Numbers": n_str,
                    }
        return msk_list

    def _remove_number_from_msk_spektr(self, res: dict[str, Any]) -> None:
        n_str = str(res.get("N") or "")
        msk = str(res.get("MSK") or "")
        if not n_str or not msk:
            return
        nums: PsiNumbers = self.repo.get_msk_numbers(msk)
        nums.delete_number(n_str)
        self.repo.update_msk_numbers(msk, nums)

    def _restore_changed_numbers_to_msk(self) -> None:
        for n_str in self.change_numbers:
            msk = self.change_numbers_msk.get(n_str)
            if not msk:
                continue
            nums = self.repo.get_msk_numbers(msk)
            nums.add_number(n_str)
            self.repo.update_msk_numbers(msk, nums)
        self.change_numbers.clear()
        self.change_numbers_msk.clear()

    def save(self) -> bool:
        """Сохраняет комплект и обновляет остатки номеров в Spektr_MSK."""
        if self.status == "New":
            self.id = self.repo.create_spektr_id(self.type, self.serial_n)
        else:
            self.repo.update_spektr_id(self.id, self.serial_n)
            existing = self.repo.load_komplekt_data(self.id)
            if existing:
                self.repo.remove_spektr_data(self.id)

        for pos, slot in self.blocks.items():
            payload: dict[str, Any] = {
                "Komplekt_ID": self.id,
                "Type": self.type,
                "Position": pos,
                "Serial_N": self.serial_n,
                "N1": None,
                "MSK1": None,
                "Measure_ID1": None,
                "Cn1": None,
                "N2": None,
                "MSK2": None,
                "Measure_ID2": None,
                "Cn2": None,
            }
            b1 = slot.get("Blok1")
            if b1:
                payload["N1"] = str(b1.get("N") or "")
                payload["MSK1"] = str(b1.get("MSK") or "")
                payload["Measure_ID1"] = b1.get("Measure_ID")
                payload["Cn1"] = str(b1.get("Cn") or "")
                self._remove_number_from_msk_spektr(b1)

            b2 = slot.get("Blok2")
            if b2:
                payload["N2"] = str(b2.get("N") or "")
                payload["MSK2"] = str(b2.get("MSK") or "")
                payload["Measure_ID2"] = b2.get("Measure_ID")
                payload["Cn2"] = str(b2.get("Cn") or "")
                self._remove_number_from_msk_spektr(b2)

            self.repo.save_spektr_blok(payload)

        if self.status != "New":
            self._restore_changed_numbers_to_msk()
        self.status = "Save"
        return True

    def delete(self) -> dict[str, dict[str, Any]]:
        """Удаляет комплект: возвращает номера в Spektr_MSK и отменяет списание в RQ."""
        msk_list = self.get_msk_list()
        if self.status == "New":
            self.create_blocks()
            return msk_list

        self.blocks_to_rq_cancel()
        for slot in self.blocks.values():
            for key in ("Blok1", "Blok2"):
                b = slot.get(key)
                if b and b.get("N") and b.get("MSK"):
                    self._add_change_number(str(b["N"]), str(b["MSK"]))
        self._restore_changed_numbers_to_msk()
        self.repo.delete_spektr_komplekt_record(self.id)
        self.create_blocks()
        return msk_list

    def blocks_to_rq(self) -> dict[str, dict[str, Any]]:
        return self.repo.rq.write_blocks_msk_all(self.get_msk_list(), self.id)

    def blocks_to_rq_cancel(self) -> None:
        self.repo.rq.cancel_blocks_write(self.get_msk_list(), self.id)

    def _load(self) -> None:
        id_rows = self.repo.get_spektr_id_one(self.id)
        if not id_rows:
            return
        head = id_rows[0]
        self.type = int(head.get("Type") or 1)
        if head.get("Serial_N") is not None:
            self.serial_n = str(head["Serial_N"])

        self.freq_list = self.repo.get_freq_list(self.type)
        self.create_blocks()

        k_data = self.repo.load_komplekt_data(self.id)
        for row in k_data:
            pos = str(row.get("Position") or "")
            if pos not in self.blocks:
                continue
            slot = self.blocks[pos]
            if row.get("N1"):
                slot["Blok1"] = self._load_block_n_data(
                    str(row["N1"]),
                    str(row.get("MSK1") or ""),
                    str(row.get("Cn1") or "0"),
                )
            if row.get("N2"):
                slot["Blok2"] = self._load_block_n_data(
                    str(row["N2"]),
                    str(row.get("MSK2") or ""),
                    str(row.get("Cn2") or "0"),
                )

    def _load_block_n_data(self, n: str, msk: str, cn: str) -> dict[str, Any]:
        rows = self.repo.load_number_data(msk, n=n, is_exist=False)
        if not rows:
            return {"N": n, "MSK": msk, "Cn": cn}
        res = dict(rows[0])
        res["Cn"] = cn
        res["MSK"] = msk
        res["Note"] = self.repo.get_msk_note(msk)
        gf, gt = self.repo.classify_block_group(res)
        res["GroupF"] = gf
        res["GroupTCH"] = gt
        return res
