"""Единая тема модуля "Измерения" — прокси к theme_settings.ui_theme.

Сохраняет все публичные константы и функции (_theme.bind, _theme.section,
_theme.ACCENT_RGB, Use_button_theme / Not_Use_button_theme и т.д.)
и автоматически поддерживает переключение тем (По умолчанию / Тёмная / Светлая).
"""
from theme_settings.ui_theme import *  # noqa: F401,F403
from theme_settings import ui_theme as _ui


def __getattr__(name):
    return getattr(_ui, name)
