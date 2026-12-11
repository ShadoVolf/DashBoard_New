"""Unit-тесты archive_parser (Ассистент → Архив БД).

Проверяется:
  * parse_bare_msk — голый запрос «мск <номер>»: «мск 456» /
    «МСК: 25-24» → intent open_archive с msk; составные запросы
    («мск 456 статус», «найди мск 456», «мск» без номера) не
    перехватываются;
  * фикс утечки значения МСК в «номера резонаторов»: «загрузи
    архив МСК 456» → load_archive (msk='456'), а не
    list_msk_by_numbers с numbers=['456'];
  * «найди мск 456» → search_msk (partial='456');
  * «все мск для номеров JN4450-JN4460» по-прежнему
    list_msk_by_numbers (регрессия).

    python -m pytest tests/test_archive_parser.py -q
    python tests/test_archive_parser.py
"""
from __future__ import annotations

import os
import sys
import types
import unittest


def _install_stubs():
    # dearpygui нужен только для импорта пакета Assistant (Assistant/
    # __init__ грузит .window для PyInstaller); сам парсер его не
    # использует. На машине разработчика стоит настоящий dearpygui —
    # стаб только для окружения без GUI.
    try:
        import dearpygui.dearpygui  # noqa: F401
    except Exception:
        dpg_mod = types.ModuleType('dearpygui.dearpygui')
        dpg_pkg = types.ModuleType('dearpygui')
        dpg_pkg.dearpygui = dpg_mod
        dpg_pkg.__path__ = []
        sys.modules['dearpygui'] = dpg_pkg
        sys.modules['dearpygui.dearpygui'] = dpg_mod

    if 'Archive_View' not in sys.modules:
        arch = types.ModuleType('Archive_View')
        arch_data = types.ModuleType('Archive_View.Archive_Data')

        def parse_numbers_input(s):
            s = (s or '').strip()
            if not s:
                return []
            if '-' in s or '\u2013' in s or '\u2014' in s:
                import re
                parts = re.split(r'[-\u2013\u2014]', s)
                if len(parts) == 2 and parts[0].strip() and parts[1].strip():
                    a, b = parts[0].strip(), parts[1].strip()

                    def _num(x):
                        m = re.search(r'(\d+)', x)
                        return int(m.group(1)) if m else None

                    na, nb = _num(a), _num(b)
                    if na is not None and nb is not None \
                            and na <= nb and nb - na < 500:
                        prefix = re.match(r'([A-Za-z]*)', a).group(1)
                        return [f'{prefix}{i}' for i in range(na, nb + 1)]
            return [x.strip() for x in s.replace(';', ',').split(',')
                    if x.strip()]

        arch_data.parse_numbers_input = parse_numbers_input
        sys.modules['Archive_View'] = arch
        sys.modules['Archive_View.Archive_Data'] = arch_data


_install_stubs()
ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from Assistant import archive_parser as ap  # noqa: E402


class TestParseBareMsk(unittest.TestCase):
    """Голый запрос «мск <номер>» → открыть МСК в Архиве БД."""

    def test_bare_number(self):
        self.assertEqual(
            ap.parse_bare_msk('мск 456'),
            {'intent': 'open_archive', 'params': {'msk': '456'}},
        )

    def test_bare_with_dash(self):
        self.assertEqual(
            ap.parse_bare_msk('мск 25-24'),
            {'intent': 'open_archive', 'params': {'msk': '25-24'}},
        )

    def test_bare_case_and_punctuation(self):
        for q in ('МСК: 456', 'МСК №456', 'мк 456', 'мск  456'):
            self.assertEqual(ap.parse_bare_msk(q)['params']['msk'], '456', q)

    def test_bare_trailing_spaces(self):
        self.assertEqual(ap.parse_bare_msk('  мск 456  '),
                         {'intent': 'open_archive', 'params': {'msk': '456'}})

    def test_not_bare(self):
        # составные запросы не должны перехватываться голой формой
        for q in ('мск', 'мск 456 статус', 'найди мск 456', '',
                  'архив мск 456', 'мск 456 и 457', 'стат мск 456',
                  'открой архив', 'мск_456'):
            self.assertIsNone(ap.parse_bare_msk(q), q)

    def test_bare_not_intercepted_by_parse(self):
        # обычный parse() не забирает голую форму — её маршрутизирует
        # контроллер через parse_bare_msk
        self.assertIsNone(ap.parse('мск 456'))


class TestMskNumbersLeak(unittest.TestCase):
    """Значение после «мск» — это МСК, а не серийный номер резонатора."""

    def test_load_archive_by_msk(self):
        res = ap.parse('загрузи архив МСК 456')
        self.assertEqual(res['intent'], 'load_archive')
        self.assertEqual(res['params']['msk'], '456')
        self.assertIsNone(res['params']['numbers'])

    def test_search_msk(self):
        res = ap.parse('найди мск 456')
        self.assertEqual(res['intent'], 'search_msk')
        self.assertEqual(res['params']['partial'], '456')
        self.assertIsNone(res['params']['numbers'])

    def test_list_msk_by_numbers_regression(self):
        res = ap.parse('все мск для номеров JN4450-JN4452')
        self.assertEqual(res['intent'], 'list_msk_by_numbers')
        self.assertEqual(res['params']['numbers'],
                         ['JN4450', 'JN4451', 'JN4452'])

    def test_load_by_numbers_kept(self):
        # номера не равны МСК — загрузка по номерам работает как раньше
        res = ap.parse('загрузи архив номера JN4450-JN4451')
        self.assertEqual(res['intent'], 'load_archive')
        self.assertEqual(res['params']['numbers'],
                         ['JN4450', 'JN4451'])

    def test_msk_and_numbers_both(self):
        # МСК + номера: как и раньше, ветка «мск по номерам» —
        # инструмент грузит данные по номерам и перечисляет МСК
        res = ap.parse('загрузи архив МСК 25-24 номера JN4450-JN4451')
        self.assertEqual(res['intent'], 'list_msk_by_numbers')
        self.assertEqual(res['params']['numbers'],
                         ['JN4450', 'JN4451'])

    def test_open_archive_plain(self):
        res = ap.parse('открой архив')
        self.assertEqual(res['intent'], 'open_archive')
        self.assertIsNone(res['params']['msk'])


if __name__ == '__main__':
    unittest.main(verbosity=2)
