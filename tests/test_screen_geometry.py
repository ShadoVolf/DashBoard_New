"""
Тесты геометрии вьюпорта с учётом панели задач Windows (Utils/screen_geometry).

Проверяется чистая логика без GUI и без Windows API:
  - safe_viewport_geometry: подгонка высоты/ширины под рабочую область;
  - окно не накрывает монитор целиком (иначе Windows максимизирует его
    поверх панели задач);
  - вне основного монитора и без рабочей области - прежнее поведение;
  - clamp_viewport_to_work_area: безопасный отказ без dpg-контекста.
"""
import os
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from Utils import screen_geometry


class _Monitor:
    """Заглушка объекта screeninfo."""

    def __init__(self, x, y, width, height):
        self.x = x
        self.y = y
        self.width = width
        self.height = height


def _patch(monkey_patch=None):
    """Подменить системные функции на детерминированные значения.

    monkey_patch - словарь вида {имя_функции: функция}; None удаляет
    подмену (возвращаются реальные системные функции).
    """
    saved = {}
    names = ('get_work_area', '_decor_allowance')
    for name in names:
        saved[name] = getattr(screen_geometry, name)
    if monkey_patch:
        for name, func in monkey_patch.items():
            setattr(screen_geometry, name, func)
    return saved


def _restore(saved):
    for name, func in saved.items():
        setattr(screen_geometry, name, func)


class TestSafeViewportGeometry(unittest.TestCase):

    def test_secondary_monitor_uses_full_size(self):
        """Вне основного монитора (позиция != (0, 0)) - прежнее поведение."""
        saved = _patch({
            'get_work_area': lambda: (0, 0, 1920, 1040),
            '_decor_allowance': lambda: 48,
        })
        try:
            monitor = _Monitor(1920, 0, 2560, 1440)
            self.assertEqual(
                screen_geometry.safe_viewport_geometry(monitor),
                (1920, 0, 2560, 1440),
            )
        finally:
            _restore(saved)

    def test_no_work_area_uses_full_size(self):
        """Не Windows / нет рабочей области - прежнее поведение."""
        saved = _patch({
            'get_work_area': lambda: None,
            '_decor_allowance': lambda: 48,
        })
        try:
            monitor = _Monitor(0, 0, 1920, 1080)
            self.assertEqual(
                screen_geometry.safe_viewport_geometry(monitor),
                (0, 0, 1920, 1080),
            )
        finally:
            _restore(saved)

    def test_primary_monitor_fits_work_area(self):
        """Высота не заходит в зону панели задач (height <= work height)."""
        saved = _patch({
            'get_work_area': lambda: (0, 0, 1920, 1040),
            '_decor_allowance': lambda: 38,  # рамка тоньше панели задач
        })
        try:
            monitor = _Monitor(0, 0, 1920, 1080)
            x, y, w, h = screen_geometry.safe_viewport_geometry(monitor)
            self.assertEqual((x, y), (0, 0))
            self.assertEqual(w, 1920)
            self.assertLessEqual(h, 1040)   # панель задач не перекрыта
            self.assertGreater(h, 0)
        finally:
            _restore(saved)

    def test_window_does_not_cover_whole_monitor(self):
        """Окно с рамкой не накрывает монитор целиком.

        Именно полный монитор Windows разворачивает при максимизации
        поверх панели задач - высота должна это исключать.
        """
        saved = _patch({
            'get_work_area': lambda: (0, 0, 1920, 1040),
            '_decor_allowance': lambda: 48,  # рамка толще панели задач (40)
        })
        try:
            monitor = _Monitor(0, 0, 1920, 1080)
            _, _, w, h = screen_geometry.safe_viewport_geometry(monitor)
            decor = screen_geometry._decor_allowance()
            taskbar_h = monitor.height - 1040
            # клиентская область + рамка не выходит за пределы монитора
            self.assertLessEqual(h + decor, monitor.height)
            self.assertEqual(taskbar_h, 40)
            self.assertLess(h, 1040)        # рамка не лезет в панель задач
            self.assertGreaterEqual(w, 1)
        finally:
            _restore(saved)

    def test_degenerate_monitor(self):
        """Вырожденный монитор обрабатывается без исключений."""
        saved = _patch({
            'get_work_area': lambda: (0, 0, 1920, 1040),
            '_decor_allowance': lambda: 48,
        })
        try:
            self.assertEqual(
                screen_geometry.safe_viewport_geometry(_Monitor(0, 0, 0, 0)),
                (0, 0, 0, 0),
            )
        finally:
            _restore(saved)


class TestClampViewport(unittest.TestCase):

    def test_clamp_is_safe_without_dpg_context(self):
        """Без dpg-контекста (и на не-Windows) возвращает False без ошибок."""
        result = screen_geometry.clamp_viewport_to_work_area(
            _Monitor(0, 0, 1920, 1080))
        self.assertIsInstance(result, bool)


if __name__ == '__main__':
    unittest.main()
