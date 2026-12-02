"""Модуль «Комплектация Спектр» для DashBoard_New.

Полный перенос функционала MeasureJ2 (Opr.Spektr) и серверной логики учёта
(Main/src/java) на Python + DearPyGui с прямыми запросами к MySQL (coordinator)
и MS SQL Server (RqSql).
"""

from __future__ import annotations

from typing import Any


def create_spektr_komplekt_window(dpg_ctx: Any = None) -> None:
    """Точка входа GUI модуля «Комплектация Спектр»."""
    from Spektr_Komplekt.windows import create_spektr_komplekt_window as _open_window

    _open_window(dpg_ctx)


__all__ = ["create_spektr_komplekt_window"]
