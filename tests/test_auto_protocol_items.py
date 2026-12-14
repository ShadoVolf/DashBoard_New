"""
Тесты позиций задания модуля Auto_Protocol (job_items.py).

Чистая логика без БД и DearPyGui:
  - разбор/сборка списка спецификаций;
  - карта номеров «позиция: номер» (round-trip, нормализация A001->A1);
  - build_legacy_item (задание старого формата без позиций);
  - find_item (поиск позиции по номеру партии);
  - items_summary / item_label (сводка для таблиц журнала).

Модуль job_items.py не имеет зависимостей кроме stdlib, поэтому
загружается напрямую из файла (importlib) — без срабатывания
Auto_Protocol/__init__.py, который тянет DearPyGui и БД.
"""
import importlib.util
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

_spec = importlib.util.spec_from_file_location(
    'ap_job_items', ROOT / 'Auto_Protocol' / 'job_items.py')
job_items = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(job_items)
sys.modules['ap_job_items'] = job_items

from ap_job_items import (  # noqa: E402
    build_legacy_item, find_item, item_label, items_summary,
    normalize_spec_list, numbers_map_to_str, parse_numbers_map,
    spec_list_to_str,
)


class SpecListTests(unittest.TestCase):
    def test_parse_semicolon_list(self):
        self.assertEqual(normalize_spec_list('СПЦ-1; СПЦ-2'),
                         ['СПЦ-1', 'СПЦ-2'])

    def test_parse_dedup_and_empty(self):
        self.assertEqual(normalize_spec_list('A;B;A; ;'), ['A', 'B'])
        self.assertEqual(normalize_spec_list(None), [])
        self.assertEqual(normalize_spec_list(''), [])
        self.assertEqual(normalize_spec_list('nan'), [])
        self.assertEqual(normalize_spec_list('none'), [])

    def test_to_str_and_back(self):
        self.assertEqual(spec_list_to_str(['A', 'B', 'A']), 'A;B')
        self.assertEqual(normalize_spec_list(spec_list_to_str(['A', 'B'])),
                         ['A', 'B'])
        self.assertIsNone(spec_list_to_str([]))


class NumbersMapTests(unittest.TestCase):
    def test_round_trip(self):
        raw = numbers_map_to_str([('A1', 'T0001'), ('A2', 't0002')])
        self.assertEqual(raw, 'A1:T0001,A2:T0002')
        parsed = parse_numbers_map(raw)
        self.assertEqual(parsed, {'A1': 'T0001', 'A2': 'T0002'})

    def test_normalize_leading_zeros(self):
        raw = numbers_map_to_str([('A001', 'T0001')])
        self.assertEqual(parse_numbers_map(raw), {'A1': 'T0001'})

    def test_empty_inputs(self):
        self.assertIsNone(numbers_map_to_str([]))
        self.assertIsNone(numbers_map_to_str([('A1', '')]))
        self.assertIsNone(numbers_map_to_str([('A1', '0000')]))
        self.assertEqual(parse_numbers_map(None), {})
        self.assertEqual(parse_numbers_map(''), {})
        self.assertEqual(parse_numbers_map('мусор без двоеточия'), {})

    def test_parse_multiple_separators(self):
        self.assertEqual(parse_numbers_map('A1:T1;B2:T2, C3:T3'),
                         {'A1': 'T1', 'B2': 'T2', 'C3': 'T3'})


class LegacyItemTests(unittest.TestCase):
    def test_legacy_from_job_fields(self):
        job = {
            'Spc_Name': 'СПЦ-1', 'Numbers_Str': 'T0005',
            'Circle_Name': 'B', 'Hide_Load_Cap': 1,
            'Start_Pos': 'B2', 'End_Pos': 'B10',
        }
        item = build_legacy_item(job)
        self.assertTrue(item['legacy'])
        self.assertIsNone(item['slot'])
        self.assertFalse(item['control'])
        self.assertEqual(item['spc_list'], ['СПЦ-1'])
        self.assertEqual(item['numbers'], 'T0005')
        self.assertEqual(item['circle'], 'B')
        self.assertTrue(item['hide_cap'])
        self.assertEqual(item['start_pos'], 'B2')
        self.assertEqual(item['end_pos'], 'B10')
        self.assertEqual(item['numbers_map'], {})

    def test_legacy_empty_job(self):
        item = build_legacy_item({})
        self.assertTrue(item['legacy'])
        self.assertEqual(item['spc_list'], [])
        self.assertIsNone(item['numbers'])
        self.assertIsNone(item['circle'])

    def test_legacy_nan_fields(self):
        item = build_legacy_item({'Spc_Name': None, 'Numbers_Str': 'nan'})
        self.assertEqual(item['spc_list'], [])
        self.assertIsNone(item['numbers'])


class FindItemTests(unittest.TestCase):
    ITEMS = [
        {'slot': 1, 'control': False, 'spc_list': ['СПЦ-1']},
        {'slot': 2, 'control': True, 'spc_list': []},
        {'slot': 3, 'control': False, 'spc_list': ['СПЦ-2', 'СПЦ-3']},
    ]

    def test_find_by_int_and_str(self):
        self.assertIs(find_item(self.ITEMS, 2), self.ITEMS[1])
        self.assertIs(find_item(self.ITEMS, '3'), self.ITEMS[2])
        self.assertIsNone(find_item(self.ITEMS, 9))
        self.assertIsNone(find_item(self.ITEMS, 'abc'))
        self.assertIsNone(find_item(None, 1))
        self.assertIsNone(find_item([], 1))


class SummaryTests(unittest.TestCase):
    def test_label_regular_item(self):
        item = {'slot': 2, 'control': False, 'spc_list': ['СПЦ-1'],
                'msk': '24-2501', 'numbers': 'T0010', 'circle': 'A'}
        label = item_label(item)
        self.assertIn('2:', label)
        self.assertIn('СПЦ-1', label)
        self.assertIn('24-2501', label)
        self.assertIn('T0010', label)

    def test_label_control_item(self):
        label = item_label({'slot': 1, 'control': True, 'spc_list': []})
        self.assertIn('K.O.', label)

    def test_label_legacy_item(self):
        label = item_label({'slot': None, 'control': False, 'legacy': True,
                            'spc_list': ['СПЦ-9']})
        self.assertIn('все партии', label)
        self.assertIn('СПЦ-9', label)

    def test_summary_truncated(self):
        items = [{'slot': i, 'control': False, 'spc_list': [f'СПЦ-{i}']}
                 for i in range(1, 30)]
        text = items_summary(items, max_len=60)
        self.assertLessEqual(len(text), 60)
        self.assertTrue(text.endswith('...'))

    def test_summary_empty(self):
        self.assertEqual(items_summary([]), 'авто')

    def test_summary_contains_all_items(self):
        items = [
            {'slot': 1, 'control': True, 'spc_list': []},
            {'slot': 2, 'control': False, 'spc_list': ['СПЦ-2']},
        ]
        text = items_summary(items)
        self.assertIn('1: K.O.', text)
        self.assertIn('2: СПЦ-2', text)


if __name__ == '__main__':
    unittest.main()
