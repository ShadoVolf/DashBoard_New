"""Темы оформления: прогресс-бар и кнопки.

Делегирует создание и синхронизацию тем в theme_settings.ui_theme,
чтобы живое переключение тем (По умолчанию / Тёмная / Светлая)
работало во всех модулях единообразно.
"""
from theme_settings import ui_theme


def load_themes(dpg):
    ui_theme.ensure()
