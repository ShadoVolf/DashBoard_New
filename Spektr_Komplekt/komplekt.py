"""Модель комплекта фильтров Спектр (порт Opr.Spektr.Komplekt).

Управляет структурой блоков БР-1..БР-4 (43 позиции от -21 до +21),
подбором нагрузочных емкостей Cn, заменой отдельных резонаторов,
учётом зарезервированных резонаторов текущей сессии, пакетным
сохранением/удалением комплекта и списанием в БД RQ.
"""

from __future__ import annotations

from typing import Any

from Spektr_Komplekt.constants import BR_POSITIONS
from Spektr_Komplekt.models import PsiNumbers
from Spektr_Komplekt.repository import SpektrRepository


def resonator_key(res: dict[str, Any] | None) -> tuple[str, str] | None:
    """Уникальный ключ резонатора для блокировки на время комплектовки."""
    if not res:
        return None
    n_val = str(res.get("N") or "").strip()
    if not n_val:
        return None
    source_id = str(res.get("Measure_ID") or res.get("MSK") or "").strip()
    return (source_id, n_val)


class SpektrKomplekt:
    """Порт класса Opr.Spektr.Komplekt с пакетным сохранением и блокировкой резонаторов."""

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
        self.last_error: str = ""

        # Быстрый словарь Частота -> Позиция для вставки без линейного цикла
        self._freq_to_pos: dict[float, str] = {}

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
        self._freq_to_pos = {}
        if len(self.freq_list) > 15 or self.freq_list:
            self.blocks = {}
            for row in self.freq_list:
                pos = str(row["Position"])
                freq_str = str(row["Freq"])
                try:
                    self._freq_to_pos[round(float(freq_str), 4)] = pos
                except (TypeError, ValueError):
                    pass
                self.blocks[pos] = {
                    "Position": pos,
                    "Freq": freq_str,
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
                is_exist = pos in self.blocks
                result.append(self._create_empty_block(pos, is_exist))
            else:
                block["Exist"] = True
                result.append(block)
        return result

    def get_summary_stats(self) -> dict[str, int]:
        """Возвращает сводку заполненности комплекта для индикации и печати."""
        total_active = len(self.blocks)
        ok_count = 0
        partial_count = 0
        empty_count = 0
        resonators_count = 0

        for slot in self.blocks.values():
            b1 = slot.get("Blok1")
            b2 = slot.get("Blok2")
            if b1 and b2:
                ok_count += 1
                resonators_count += 2
            elif b1 or b2:
                partial_count += 1
                resonators_count += 1
            else:
                empty_count += 1

        return {
            "total": total_active,
            "unused": max(0, 43 - total_active),
            "ok": ok_count,
            "partial": partial_count,
            "empty": empty_count,
            "resonators": resonators_count,
        }

    def get_used_resonator_keys(self) -> set[tuple[str, str]]:
        """Множество ключей (Measure_ID, N) всех резонаторов, занятых в текущем комплекте."""
        used: set[tuple[str, str]] = set()
        for slot in self.blocks.values():
            for blk_key in ("Blok1", "Blok2"):
                rk = resonator_key(slot.get(blk_key))
                if rk is not None:
                    used.add(rk)
        return used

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

    def change_resonator(
        self,
        n: str,
        position: str,
        block_key: str,
        reserved_keys: set[tuple[str, str]] | None = None,
    ) -> bool:
        """Заменяет резонатор на указанной позиции в Blok1 или Blok2 с проверкой блокировки."""
        self.last_error = ""
        res = self._create_block_n(n)
        if not res:
            self.last_error = f"Резонатор No. {n} не найден в таблице Спектр"
            return False

        slot = self.blocks.get(str(position))
        if slot is None:
            self.last_error = f"Позиция {position} не найдена в комплекте"
            return False

        new_key = resonator_key(res)
        old_res = slot.get(block_key)
        old_key = resonator_key(old_res)

        if reserved_keys is not None and new_key is not None:
            if new_key in reserved_keys and new_key != old_key:
                self.last_error = f"Резонатор No. {n} (МСК {res.get('MSK', '')}) уже заблокирован в текущей комплектовке"
                return False

        if old_res and old_res.get("N"):
            self._add_change_number(str(old_res["N"]), str(old_res.get("MSK") or ""))
            if reserved_keys is not None and old_key is not None and old_key != new_key:
                # Освобождаем старый ключ только если он не используется в другой позиции комплекта
                used_elsewhere = any(
                    resonator_key(s.get(k)) == old_key
                    for p, s in self.blocks.items()
                    for k in ("Blok1", "Blok2")
                    if not (p == str(position) and k == block_key)
                )
                if not used_elsewhere:
                    reserved_keys.discard(old_key)

        slot[block_key] = res
        if reserved_keys is not None and new_key is not None:
            reserved_keys.add(new_key)
        return True

    def add_block_data(
        self,
        pair: list[dict[str, Any]],
        nominal: str | float,
        position: str | None = None,
        reserved_keys: set[tuple[str, str]] | None = None,
    ) -> bool:
        """Добавляет подобранную пару резонаторов на позицию по номиналу или position."""
        if len(pair) < 2:
            return False
        res1 = dict(pair[0])
        res2 = dict(pair[1])

        pos = str(position) if position else self._freq_to_pos.get(round(float(nominal), 4), "")
        if not pos:
            target_nom = float(nominal)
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

        if reserved_keys is not None:
            for r in (res1, res2):
                rk = resonator_key(r)
                if rk is not None:
                    reserved_keys.add(rk)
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

    def _restore_changed_numbers_to_msk(self) -> None:
        if not self.change_numbers:
            return
        by_msk: dict[str, list[str]] = {}
        for n_str in self.change_numbers:
            msk = self.change_numbers_msk.get(n_str)
            if msk:
                by_msk.setdefault(msk, []).append(n_str)
        if by_msk:
            if hasattr(self.repo, "get_msk_numbers_batch") and hasattr(self.repo, "update_msk_numbers_batch"):
                nums_map = self.repo.get_msk_numbers_batch(list(by_msk.keys()))
                for msk, nums_to_add in by_msk.items():
                    nums = nums_map.setdefault(msk, PsiNumbers())
                    for n_str in nums_to_add:
                        nums.add_number(n_str)
                self.repo.update_msk_numbers_batch(nums_map)
            else:
                for msk, nums_to_add in by_msk.items():
                    nums = self.repo.get_msk_numbers(msk)
                    for n_str in nums_to_add:
                        nums.add_number(n_str)
                    self.repo.update_msk_numbers(msk, nums)
        self.change_numbers.clear()
        self.change_numbers_msk.clear()

    def save(self) -> bool:
        """Пакетно сохраняет комплект и обновляет остатки номеров в Spektr_MSK (1 bulk CASE UPDATE)."""
        was_existing = self.status != "New"
        if not was_existing:
            self.id = self.repo.create_spektr_id(self.type, self.serial_n)
        else:
            self.repo.update_spektr_id(self.id, self.serial_n)
            self.repo.remove_spektr_data(self.id)

        payloads: list[dict[str, Any]] = []
        used_by_msk: dict[str, list[str]] = {}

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
                n1 = str(b1.get("N") or "")
                msk1 = str(b1.get("MSK") or "")
                payload["N1"] = n1
                payload["MSK1"] = msk1
                payload["Measure_ID1"] = b1.get("Measure_ID")
                payload["Cn1"] = str(b1.get("Cn") or "")
                if n1 and msk1:
                    used_by_msk.setdefault(msk1, []).append(n1)

            b2 = slot.get("Blok2")
            if b2:
                n2 = str(b2.get("N") or "")
                msk2 = str(b2.get("MSK") or "")
                payload["N2"] = n2
                payload["MSK2"] = msk2
                payload["Measure_ID2"] = b2.get("Measure_ID")
                payload["Cn2"] = str(b2.get("Cn") or "")
                if n2 and msk2:
                    used_by_msk.setdefault(msk2, []).append(n2)

            payloads.append(payload)

        if hasattr(self.repo, "save_spektr_bloks_batch"):
            self.repo.save_spektr_bloks_batch(payloads)
        else:
            for p in payloads:
                self.repo.save_spektr_blok(p)

        restore_by_msk: dict[str, list[str]] = {}
        if was_existing and self.change_numbers:
            for n_str in self.change_numbers:
                msk = self.change_numbers_msk.get(n_str)
                if msk:
                    restore_by_msk.setdefault(msk, []).append(n_str)

        affected_msks = sorted(set(used_by_msk.keys()) | set(restore_by_msk.keys()))
        if affected_msks:
            if hasattr(self.repo, "get_msk_numbers_batch") and hasattr(self.repo, "update_msk_numbers_batch"):
                nums_map = self.repo.get_msk_numbers_batch(affected_msks)
                for msk, to_remove in used_by_msk.items():
                    nums = nums_map.setdefault(msk, PsiNumbers())
                    for n_str in to_remove:
                        nums.delete_number(n_str)
                for msk, to_add in restore_by_msk.items():
                    nums = nums_map.setdefault(msk, PsiNumbers())
                    for n_str in to_add:
                        nums.add_number(n_str)
                self.repo.update_msk_numbers_batch(nums_map)
                if was_existing:
                    self.change_numbers.clear()
                    self.change_numbers_msk.clear()
            else:
                for msk, to_remove in used_by_msk.items():
                    nums = self.repo.get_msk_numbers(msk)
                    for n_str in to_remove:
                        nums.delete_number(n_str)
                    self.repo.update_msk_numbers(msk, nums)
                if was_existing:
                    self._restore_changed_numbers_to_msk()
        elif was_existing:
            self.change_numbers.clear()
            self.change_numbers_msk.clear()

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
                    self._add_change_number(str(b["N"]), str(b.get("MSK") or ""))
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

        # Пакетно предзагружаем данные всех задействованных МСК, чтобы избежать N+1 запросов
        pairs_to_fetch: list[tuple[str, str]] = []
        for row in k_data:
            if row.get("N1") and row.get("MSK1"):
                pairs_to_fetch.append((str(row["MSK1"]), str(row["N1"])))
            if row.get("N2") and row.get("MSK2"):
                pairs_to_fetch.append((str(row["MSK2"]), str(row["N2"])))

        bulk_map: dict[tuple[str, str], dict[str, Any]] = {}
        if pairs_to_fetch and hasattr(self.repo, "load_blocks_batch"):
            bulk_map = self.repo.load_blocks_batch(pairs_to_fetch)

        for row in k_data:
            pos = str(row.get("Position") or "")
            if pos not in self.blocks:
                continue
            slot = self.blocks[pos]
            if row.get("N1"):
                n1 = str(row["N1"])
                m1 = str(row.get("MSK1") or "")
                c1 = str(row.get("Cn1") or "0")
                slot["Blok1"] = bulk_map.get((m1, n1)) or self._load_block_n_data(n1, m1, c1)
                if slot["Blok1"]:
                    slot["Blok1"]["Cn"] = c1
            if row.get("N2"):
                n2 = str(row["N2"])
                m2 = str(row.get("MSK2") or "")
                c2 = str(row.get("Cn2") or "0")
                slot["Blok2"] = bulk_map.get((m2, n2)) or self._load_block_n_data(n2, m2, c2)
                if slot["Blok2"]:
                    slot["Blok2"]["Cn"] = c2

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
