"""Модели данных модуля «Комплектация Спектр»."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


class PsiNumbers:
    """Порт MSK.PSI.PSI_Numbers: управление списком номеров и строкой с табуляцией."""

    def __init__(self, initial: str | list[str] | None = None) -> None:
        self._numbers: list[str] = []
        if initial is not None:
            self.set_numbers(initial)

    @property
    def numbers(self) -> list[str]:
        return list(self._numbers)

    @property
    def count(self) -> int:
        return len(self._numbers)

    def set_numbers(self, value: str | list[Any]) -> None:
        if isinstance(value, str):
            tokens = [tok.strip() for tok in value.split() if tok.strip()]
            self._numbers = tokens
        elif isinstance(value, (list, tuple, set)):
            self._numbers = [str(item).strip() for item in value if str(item).strip()]
        else:
            self._numbers = []

    def get_str(self) -> str:
        """Возвращает строку номеров с разделителем табуляция (как PSI_Numbers.getStr)."""
        if not self._numbers:
            return ""
        return "\t".join(self._numbers) + "\t"

    def add_number(self, number: str) -> None:
        n = str(number).strip()
        if n and n not in self._numbers:
            self._numbers.append(n)

    def delete_number(self, number: str) -> bool:
        n = str(number).strip()
        if n in self._numbers:
            self._numbers.remove(n)
            return True
        return False

    def contains(self, number: str) -> bool:
        return str(number).strip() in self._numbers


@dataclass
class SpektrBorders:
    """Границы отбраковки по частоте настройки (I-IV) и ТЧХ (А, Б)."""

    login_id: int = 0
    group_a_fmin_min: float = -30.0
    group_a_fmin_max: float = 0.0
    group_a_fmax_min: float = 0.0
    group_a_fmax_max: float = 30.0
    group_b_fmin_min: float = -50.0
    group_b_fmin_max: float = -30.0
    group_b_fmax_min: float = 30.0
    group_b_fmax_max: float = 50.0
    group_f_1_min: float = -500.0
    group_f_1_max: float = -150.0
    group_f_2_min: float = -150.0
    group_f_2_max: float = 0.0
    group_f_3_min: float = 0.0
    group_f_3_max: float = 150.0
    group_f_4_min: float = 150.0
    group_f_4_max: float = 500.0

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> "SpektrBorders":
        def _f(key: str, default: float) -> float:
            val = raw.get(key)
            if val is None or str(val).strip() == "":
                return default
            return float(val)

        return cls(
            login_id=int(raw.get("Login_ID") or 0),
            group_a_fmin_min=_f("GroupA_Fmin_min", -30.0),
            group_a_fmin_max=_f("GroupA_Fmin_max", 0.0),
            group_a_fmax_min=_f("GroupA_Fmax_min", 0.0),
            group_a_fmax_max=_f("GroupA_Fmax_max", 30.0),
            group_b_fmin_min=_f("GroupB_Fmin_min", -50.0),
            group_b_fmin_max=_f("GroupB_Fmin_max", -30.0),
            group_b_fmax_min=_f("GroupB_Fmax_min", 30.0),
            group_b_fmax_max=_f("GroupB_Fmax_max", 50.0),
            group_f_1_min=_f("GroupF_1_Min", -500.0),
            group_f_1_max=_f("GroupF_1_Max", -150.0),
            group_f_2_min=_f("GroupF_2_Min", -150.0),
            group_f_2_max=_f("GroupF_2_Max", 0.0),
            group_f_3_min=_f("GroupF_3_Min", 0.0),
            group_f_3_max=_f("GroupF_3_Max", 150.0),
            group_f_4_min=_f("GroupF_4_Min", 150.0),
            group_f_4_max=_f("GroupF_4_Max", 500.0),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "Login_ID": self.login_id,
            "GroupA_Fmin_min": self.group_a_fmin_min,
            "GroupA_Fmin_max": self.group_a_fmin_max,
            "GroupA_Fmax_min": self.group_a_fmax_min,
            "GroupA_Fmax_max": self.group_a_fmax_max,
            "GroupB_Fmin_min": self.group_b_fmin_min,
            "GroupB_Fmin_max": self.group_b_fmin_max,
            "GroupB_Fmax_min": self.group_b_fmax_min,
            "GroupB_Fmax_max": self.group_b_fmax_max,
            "GroupF_1_Min": self.group_f_1_min,
            "GroupF_1_Max": self.group_f_1_max,
            "GroupF_2_Min": self.group_f_2_min,
            "GroupF_2_Max": self.group_f_2_max,
            "GroupF_3_Min": self.group_f_3_min,
            "GroupF_3_Max": self.group_f_3_max,
            "GroupF_4_Min": self.group_f_4_min,
            "GroupF_4_Max": self.group_f_4_max,
        }


@dataclass
class MskAddLookupResult:
    """Сведения об МСК для диалога добавления (аналог MSKRecord в addMskFrame)."""

    msk_name: str
    msk_code: str = ""
    nom_name: str = ""
    nom_code: str = ""
    nominal: str = ""
    marker_begin: str = ""
    marker_end: str = ""
    measure_ids: list[str] = field(default_factory=list)
    selected_measure_id: str = ""
    spc_name: str = ""
    spc_code: str = ""
    good_numbers: list[str] = field(default_factory=list)
    count_100: int = 0
    already_in_spektr: bool = False
