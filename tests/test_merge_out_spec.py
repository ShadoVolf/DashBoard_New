"""
Тесты спецификации выходного замера (модуль совмещения протоколов):

  - apply_output_spec: подмена колонки Spc в merged_df результата;
  - calc_good_defect: пересчёт годные/брак по нормам выбранной
    спецификации (через build_archive_status_df - ровно та же логика
    статусов, что и при печати протокола).

Чистая логика без MySQL: Options подменяется stub'ом (настоящий тянет
serial и настройки стенда), Archive_View.Archive_Data загружается
напрямую из файла - другие тесты в этом же процессе могут оставить
в sys.modules стаб без build_archive_status_df.
"""
import importlib.util
import os
import sys
import types
import unittest
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

# --- stub Options (настоящий импортирует serial/настройки подключения) ---
if 'Options' not in sys.modules:
    opt = types.ModuleType('Options')
    opt.get_connection_string = lambda: 'sqlite:///:memory:'
    sys.modules['Options'] = opt


def _load_module_from_file(fqname: str, rel_path: str):
    """Загрузить реальный файл модуля, перезаписав чужие стабы."""
    path = os.path.join(ROOT, rel_path)
    spec = importlib.util.spec_from_file_location(fqname, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[fqname] = mod
    spec.loader.exec_module(mod)
    return mod


# --- лёгкий пакет Archive_View без __init__ (там dearpygui) ---
if 'Archive_View' not in sys.modules or not getattr(
        sys.modules['Archive_View'], '__path__', None):
    av = types.ModuleType('Archive_View')
    av.__path__ = [str(ROOT / 'Archive_View')]
    av.__package__ = 'Archive_View'
    sys.modules['Archive_View'] = av

# --- Temperature_Measure как настоящий пакет ---
# Другие тесты (например test_spec_selection) кладут в sys.modules
# stub-пакет с пустым __path__ - он ломает импорт подмодулей при
# запуске всего набора. Гарантируем реальный путь к пакету.
_tm = sys.modules.get('Temperature_Measure')
if _tm is None or not getattr(_tm, '__path__', None):
    _tm = types.ModuleType('Temperature_Measure')
    _tm.__path__ = [str(ROOT / 'Temperature_Measure')]
    sys.modules['Temperature_Measure'] = _tm

import Temperature_Measure.unite_protokol.sort_logic as sort_logic  # noqa: E402
from Temperature_Measure.unite_protokol.sort_logic import (  # noqa: E402
    apply_output_spec,
    calc_good_defect,
)

# Реальный Archive_Data поверх возможных чужих стабов (test_virtual_nominal,
# test_protocol_parser ставят заглушку без build_archive_status_df, а
# unittest сначала импортирует все модули и только потом запускает тесты).
_archive_data = _load_module_from_file(
    'Archive_View.Archive_Data', 'Archive_View/Archive_Data.py')
build_archive_status_df = _archive_data.build_archive_status_df
# Явно подставляем реальную функцию в sort_logic - calc_good_defect
# использует именно её.
sort_logic.build_archive_status_df = build_archive_status_df


def _spc_map(norms: dict) -> pd.DataFrame:
    """spc_map из {Parameter: (Min, Max)} - как возвращает
    load_spc_map_for_archive (нужны колонки Parameter/Min/Max/Order)."""
    return pd.DataFrame([
        {'Parameter': p, 'Min': mn, 'Max': mx, 'Order': i}
        for i, (p, (mn, mx)) in enumerate(norms.items())
    ])


class TestApplyOutputSpec(unittest.TestCase):
    """Спецификация выходного замера: подмена Spc в результате."""

    def test_replaces_spc_in_all_rows(self):
        df = pd.DataFrame({
            'N': ['r1', 'r2'], 'Spc': ['S1', 'S1'], 'F': [10.0, 11.0],
        })
        out = apply_output_spec(df, 'S2')
        self.assertTrue((out['Spc'] == 'S2').all())
        self.assertEqual(len(out), 2)
        # исходный DataFrame не изменён
        self.assertTrue((df['Spc'] == 'S1').all())

    def test_creates_spc_column_if_missing(self):
        df = pd.DataFrame({'N': ['r1'], 'F': [10.0]})
        out = apply_output_spec(df, 'S9')
        self.assertIn('Spc', out.columns)
        self.assertEqual(out['Spc'].iloc[0], 'S9')

    def test_empty_inputs_are_noop(self):
        empty = pd.DataFrame()
        self.assertTrue(apply_output_spec(empty, 'S1').empty)

        df = pd.DataFrame({'N': ['r1']})
        self.assertIs(apply_output_spec(df, ''), df)
        self.assertIs(apply_output_spec(None, 'S1'), None)


class TestCalcGoodDefect(unittest.TestCase):
    """Пересчёт годные/брак по нормам выбранной спецификации."""

    def test_counts_by_spec_norms(self):
        df = pd.DataFrame({
            'N': ['r1', 'r2', 'r3', 'r4'],
            'F': [10.0, 11.0, 9.0, 10.5],
        })
        res = calc_good_defect(df, _spc_map({'F': (10.0, 10.8)}))
        self.assertEqual(res['total'], 4)
        self.assertEqual(res['good'], 2)     # r1=10.0, r4=10.5
        self.assertEqual(res['defect'], 2)   # r2=11.0, r3=9.0

    def test_other_spec_gives_other_counts(self):
        """Тот же df, другая спецификация - другой годные/брак."""
        df = pd.DataFrame({'N': ['r1', 'r2'], 'F': [10.5, 11.0]})
        strict = calc_good_defect(df, _spc_map({'F': (10.0, 10.8)}))
        wide = calc_good_defect(df, _spc_map({'F': (9.0, 12.0)}))
        self.assertEqual(strict['good'], 1)
        self.assertEqual(wide['good'], 2)
        self.assertEqual(strict['defect'], 1)
        self.assertEqual(wide['defect'], 0)

    def test_matches_print_status_logic(self):
        """Совпадает с построчными статусами печати протокола."""
        df = pd.DataFrame({
            'N': ['r1', 'r2', 'r3'], 'F': [10.1, 11.5, 9.9],
        })
        spc_map = _spc_map({'F': (10.0, 11.0)})
        res = calc_good_defect(df, spc_map)
        status_df = build_archive_status_df(df, spc_map)
        self.assertEqual(res['good'],
                         int(status_df['Status2'].eq('Good').sum()))
        self.assertEqual(res['defect'],
                         int(status_df['Status2'].eq('Bad').sum()))

    def test_two_parameters_both_checked(self):
        df = pd.DataFrame({
            'N': ['r1', 'r2', 'r3'],
            'F': [10.0, 10.5, 11.0],
            'R': [100.0, 50.0, 100.0],
        })
        # F в норме у всех, R в норме только у r1/r3
        res = calc_good_defect(
            df, _spc_map({'F': (9.0, 12.0), 'R': (90.0, 110.0)}))
        self.assertEqual(res['good'], 2)
        self.assertEqual(res['defect'], 1)

    def test_nan_values_are_defect(self):
        df = pd.DataFrame({'N': ['r1', 'r2'], 'F': [10.0, float('nan')]})
        res = calc_good_defect(df, _spc_map({'F': (9.0, 11.0)}))
        self.assertEqual(res['good'], 1)
        self.assertEqual(res['defect'], 1)

    def test_empty_inputs(self):
        res = calc_good_defect(pd.DataFrame(), _spc_map({'F': (0, 1)}))
        self.assertEqual(res, {'total': 0, 'good': 0, 'defect': 0})

        df = pd.DataFrame({'F': [1.0]})
        self.assertEqual(
            calc_good_defect(df, None),
            {'total': 1, 'good': 0, 'defect': 0},
        )


if __name__ == '__main__':
    unittest.main()


class TestSpecQuickFilter(unittest.TestCase):
    """Быстрый фильтр спецификаций (как поиск в редакторе спецификаций).

    search_all_specifications ищет по ВСЕМ справочнику specification
    (Name/NameR, без учета регистра), не ограничивая типом резонатора.
    БД подменяется стабом execute_query.
    """

    SPECS = [
        {'Name': 'ТГК-4,8-10', 'NameR': 'ТГК 4.8 МГц 10 пФ'},
        {'Name': 'ТГК-8,0-12', 'NameR': 'ТГК 8.0 МГц 12 пФ'},
        {'Name': 'ФГК-3-5',   'NameR': 'ФГК 3 МГц 5 пФ'},
    ]

    def setUp(self):
        import pandas as pd
        self._pd_backup = sort_logic.pd
        df = pd.DataFrame(self.SPECS)
        sort_logic.execute_query = lambda *a, **k: df

    def tearDown(self):
        # execute_query импортирован в sort_logic по имени - восстанавливаем
        from Temperature_Measure.unite_protokol.db import execute_query
        sort_logic.execute_query = execute_query

    def test_filter_by_name_substring(self):
        from Temperature_Measure.unite_protokol.sort_logic import (
            search_all_specifications, filter_spec_names,
        )
        self.assertEqual(
            filter_spec_names(self.SPECS, '8,0'),
            [{'Name': 'ТГК-8,0-12', 'NameR': 'ТГК 8.0 МГц 12 пФ'}],
        )
        hits = search_all_specifications('ТГК')
        self.assertEqual(hits, ['ТГК-4,8-10', 'ТГК-8,0-12'])

    def test_filter_by_namer_and_case(self):
        from Temperature_Measure.unite_protokol.sort_logic import (
            search_all_specifications, filter_spec_names,
        )
        # по NameR, регистр не важен
        self.assertEqual(search_all_specifications('фгк'), ['ФГК-3-5'])
        self.assertEqual(search_all_specifications('мгц 10'),
                         ['ТГК-4,8-10'])
        self.assertEqual(filter_spec_names(self.SPECS, ''), self.SPECS)

    def test_no_hits_and_limit(self):
        from Temperature_Measure.unite_protokol.sort_logic import (
            search_all_specifications,
        )
        self.assertEqual(search_all_specifications('нет-такой'), [])
        self.assertEqual(len(search_all_specifications('ТГК', limit=1)), 1)
