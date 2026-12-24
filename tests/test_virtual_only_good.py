"""
Тесты фильтра «Только годные» в Virtual_Measure.

Требование: в создание виртуального замера должны попадать только
годные резонаторы, причём разбраковка выполняется по актуальной
спецификации - как в модуле Archive_View
(Archive_Helpers._filter_good_only: load_spc_map_for_archive +
build_archive_status_df, группировка по Spc). Статус psidata.Status2
из БД НЕ используется.

Проверяется:
    * _filter_good_only_by_spec - фильтрация по Status из
      build_archive_status_df, игнорирование Status2 из данных,
      группировка по Spc и отбрасывание групп без норм,
      fallback на локальные диапазоны без Archive_View;
    * search_measure_ids_by_numbers - поиск без фильтра по Status2,
      при only_good=True фильтрация найденных замеров разбраковкой
      по спецификации.

Импорт Virtual_Data выполняется напрямую из файла со стабами
Archive_View (чтобы не тянуть dearpygui/reportlab-шрифты).
"""
import importlib.util
import os
import sys
import types
import unittest

import pandas as pd

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


# ----------------------------------------------------------------------------
# Загрузка Virtual_Data без GUI-зависимостей
# ----------------------------------------------------------------------------
def _install_stub_module(name, **attrs):
    mod = types.ModuleType(name)
    for k, v in attrs.items():
        setattr(mod, k, v)
    sys.modules[name] = mod
    return mod


def _load_virtual_data():
    if 'Virtual_Measure.Virtual_Data' in sys.modules:
        return sys.modules['Virtual_Measure.Virtual_Data']

    sys.path.insert(0, REPO_ROOT)

    def _noop(*a, **k):
        return None

    # стабы тяжёлых импортов Virtual_Data (устойчиво к соседним тестам,
    # которые могли установить свои неполные стабы в sys.modules)
    if 'Archive_View' not in sys.modules:
        _install_stub_module('Archive_View')
    arch_data = sys.modules.get('Archive_View.Archive_Data')
    if arch_data is None:
        arch_data = _install_stub_module('Archive_View.Archive_Data')
    for _name in ('load_spc_map_for_archive', 'load_specification'):
        if not hasattr(arch_data, _name):
            setattr(arch_data, _name, _noop)

    # Virtual_Data импортирует create_engine/text/Table/MetaData —
    # Table/MetaData нужны только для записи в БД (в тестах не вызываются)
    sa = sys.modules.get('sqlalchemy')
    if sa is not None:
        for _attr in ('text', 'Table', 'MetaData'):
            if not hasattr(sa, _attr):
                setattr(sa, _attr, lambda *a, **k: None)
        if not hasattr(sa, 'create_engine'):
            sa.create_engine = lambda *a, **k: None

    # родительский пакет для относительных импортов
    if 'Virtual_Measure' not in sys.modules:
        pkg = types.ModuleType('Virtual_Measure')
        pkg.__path__ = [os.path.join(REPO_ROOT, 'Virtual_Measure')]
        pkg.__package__ = 'Virtual_Measure'
        sys.modules['Virtual_Measure'] = pkg

    path = os.path.join(REPO_ROOT, 'Virtual_Measure', 'Virtual_Data.py')
    spec = importlib.util.spec_from_file_location(
        'Virtual_Measure.Virtual_Data', path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules['Virtual_Measure.Virtual_Data'] = mod
    spec.loader.exec_module(mod)
    return mod


VD = _load_virtual_data()

_MISSING = object()


def _arch_data():
    """Актуальный модуль Archive_View.Archive_Data.

    Другие тесты (например test_tgk_columns) перезагружают его в
    sys.modules в каждом setUp, поэтому ссылку нельзя фиксировать на
    этапе импорта тестового модуля - берём текущий объект
    непосредственно перед подменой функций.
    """
    mod = sys.modules.get('Archive_View.Archive_Data')
    if mod is None:
        mod = _install_stub_module('Archive_View.Archive_Data')
    return mod


def _spc_map_ok():
    """Непустая карта норм (имитация load_spc_map_for_archive)."""
    return pd.DataFrame([{'Parameter': 'F', 'Max': 20.0, 'Min': 10.0}])


def _make_status_df(df, statuses):
    """Имитация build_archive_status_df: Status по списку bool."""
    return pd.DataFrame({'Status': list(statuses)}, index=df.index)


class _ArchiveDataPatch(unittest.TestCase):
    """Подмена функций Archive_View.Archive_Data на время теста.

    Модуль и исходные функции запоминаются в setUp (в момент запуска
    теста), в tearDown возвращаются на место - подмена не протекает
    в другие тесты.
    """

    def setUp(self):
        self._arch = _arch_data()
        self._saved = {}
        for name in ('build_archive_status_df',
                     'find_measure_ids_by_numbers',
                     'load_archive_by_numbers'):
            self._saved[name] = getattr(self._arch, name, _MISSING)
        self._orig_vd_spc_map = VD.load_spc_map_for_archive

    def tearDown(self):
        for name, value in self._saved.items():
            if value is _MISSING:
                if hasattr(self._arch, name):
                    delattr(self._arch, name)
            else:
                setattr(self._arch, name, value)
        VD.load_spc_map_for_archive = self._orig_vd_spc_map

    def patch_build(self, fn):
        setattr(self._arch, 'build_archive_status_df', fn)

    def remove_build(self):
        if hasattr(self._arch, 'build_archive_status_df'):
            delattr(self._arch, 'build_archive_status_df')

    def patch_find_and_load(self, find_fn, load_fn):
        setattr(self._arch, 'find_measure_ids_by_numbers', find_fn)
        setattr(self._arch, 'load_archive_by_numbers', load_fn)


class TestFilterGoodOnlyBySpec(_ArchiveDataPatch):
    """Фильтр «Только годные» - разбраковка по спецификации."""

    def test_keeps_only_spec_good_rows(self):
        # Статус берётся из build_archive_status_df, а не из данных
        df = pd.DataFrame([
            {'N': 'JN1', 'Spc': 'SPC_A', 'Status2': 'Bad'},
            {'N': 'JN2', 'Spc': 'SPC_A', 'Status2': 'Bad'},
            {'N': 'JN3', 'Spc': 'SPC_A', 'Status2': 'Bad'},
        ])
        VD.load_spc_map_for_archive = lambda spc: _spc_map_ok()
        calls = {}

        def fake_build(dfx, spc_map):
            calls['spc'] = (None if spc_map is None or spc_map.empty
                            else 'ok')
            return _make_status_df(dfx, [True, False, True])

        self.patch_build(fake_build)

        out = VD._filter_good_only_by_spec(df, fallback_spc='SPC_A')

        self.assertEqual(list(out['N']), ['JN1', 'JN3'])
        self.assertEqual(calls.get('spc'), 'ok')

    def test_db_status2_ignored(self):
        # Строка с Status2='Good' в БД, но брак по спецификации -
        # отбрасывается; строка с Status2='Bad', годная по спеке -
        # остаётся.
        df = pd.DataFrame([
            {'N': 'JN1', 'Spc': 'SPC_A', 'Status2': 'Bad'},
            {'N': 'JN2', 'Spc': 'SPC_A', 'Status2': 'Good'},
        ])
        VD.load_spc_map_for_archive = lambda spc: _spc_map_ok()
        self.patch_build(
            lambda dfx, spc_map: _make_status_df(dfx, [True, False]))

        out = VD._filter_good_only_by_spec(df, fallback_spc='SPC_A')
        self.assertEqual(list(out['N']), ['JN1'])

    def test_group_by_spc_drops_group_without_norms(self):
        # Группа без норм (load_spc_map_for_archive -> пустой df)
        # отбрасывается целиком - как в Archive_Helpers._filter_good_only
        df = pd.DataFrame([
            {'N': 'JN1', 'Spc': 'SPC_A'},
            {'N': 'JN2', 'Spc': 'SPC_A'},
            {'N': 'JN3', 'Spc': 'SPC_B'},
        ])
        seen = []

        def fake_load(spc):
            seen.append(spc)
            return _spc_map_ok() if spc == 'SPC_A' else pd.DataFrame()

        VD.load_spc_map_for_archive = fake_load
        self.patch_build(
            lambda dfx, spc_map: _make_status_df(dfx, [True, True]))

        out = VD._filter_good_only_by_spec(df)
        self.assertEqual(sorted(seen), ['SPC_A', 'SPC_B'])
        self.assertEqual(list(out['N']), ['JN1', 'JN2'])

    def test_all_bad_returns_empty(self):
        df = pd.DataFrame([
            {'N': 'JN1', 'Spc': 'SPC_A'},
            {'N': 'JN2', 'Spc': 'SPC_A'},
        ])
        VD.load_spc_map_for_archive = lambda spc: _spc_map_ok()
        self.patch_build(
            lambda dfx, spc_map: _make_status_df(dfx, [False, False]))

        out = VD._filter_good_only_by_spec(df, fallback_spc='SPC_A')
        self.assertTrue(out.empty)

    def test_no_spc_and_no_norms_filter_skipped(self):
        # Нет колонки Spc и нет норм - фильтр пропускается (как в Архиве)
        df = pd.DataFrame([{'N': 'JN1', 'F': 15.0}])
        VD.load_spc_map_for_archive = lambda spc: pd.DataFrame()
        self.patch_build(lambda dfx, spc_map: _make_status_df(dfx, [False]))

        out = VD._filter_good_only_by_spec(df, fallback_spc='SPC_X')
        self.assertEqual(list(out['N']), ['JN1'])

    def test_fallback_to_local_ranges(self):
        # Archive_View недоступен (нет build_archive_status_df) -
        # фильтр по локальным диапазонам спецификации
        df = pd.DataFrame([
            {'N': 'JN1', 'Spc': 'SPC_A', 'F': 15.0},
            {'N': 'JN2', 'Spc': 'SPC_A', 'F': 25.0},
        ])
        VD.load_spc_map_for_archive = lambda spc: _spc_map_ok()
        self.remove_build()

        ranges = [{'param': 'F', 'field': 'F',
                   'min': 10.0, 'max': 20.0,
                   'has_min': True, 'has_max': True}]
        out = VD._filter_good_only_by_spec(
            df, fallback_spc='SPC_A', fallback_ranges=ranges)
        self.assertEqual(list(out['N']), ['JN1'])

    def test_fallback_without_ranges_skips_filter(self):
        df = pd.DataFrame([{'N': 'JN1', 'Spc': 'SPC_A', 'F': 15.0}])
        VD.load_spc_map_for_archive = lambda spc: _spc_map_ok()
        self.remove_build()

        out = VD._filter_good_only_by_spec(
            df, fallback_spc='SPC_A', fallback_ranges=None)
        self.assertEqual(list(out['N']), ['JN1'])


class TestSearchMeasureIdsByNumbers(_ArchiveDataPatch):
    """Поиск по номерам: без Status2, only_good - по спецификации."""

    def _install(self, find_result, rows_df):
        find_calls = {}
        load_calls = {}

        def fake_find(numbers, only_good=False):
            find_calls['numbers'] = list(numbers)
            find_calls['only_good'] = only_good
            return list(find_result)

        def fake_load(numbers, mode='Только номер', only_good=False,
                      found_mids=None):
            load_calls['mode'] = mode
            load_calls['only_good'] = only_good
            load_calls['found_mids'] = list(found_mids or [])
            return rows_df

        self.patch_find_and_load(fake_find, fake_load)
        return find_calls, load_calls

    def test_search_without_only_good_untouched(self):
        # Без only_good - прямой проход: никаких Status2-фильтров
        find_calls, load_calls = self._install(
            [3, 1, 2], pd.DataFrame())

        mids = VD.search_measure_ids_by_numbers(['JN1'], only_good=False)

        self.assertEqual(mids, [3, 1, 2])
        self.assertEqual(find_calls['only_good'], False)
        self.assertEqual(load_calls, {})

    def test_search_only_good_filters_by_spec(self):
        # Замер 1: строки годны по спеке (в БД Status2='Bad' - игнорируется)
        # Замер 3: строки брак по спеке (в БД Status2='Good' - не помогает)
        rows = pd.DataFrame([
            {'Measure_ID': 1, 'N': 'JN1', 'Spc': 'SPC_A',
             'Status2': 'Bad'},
            {'Measure_ID': 1, 'N': 'JN2', 'Spc': 'SPC_A',
             'Status2': 'Bad'},
            {'Measure_ID': 3, 'N': 'JN1', 'Spc': 'SPC_A',
             'Status2': 'Good'},
        ])
        VD.load_spc_map_for_archive = lambda spc: _spc_map_ok()

        def fake_build(dfx, spc_map):
            statuses = [True, True, False]
            return _make_status_df(dfx, statuses[:len(dfx)])

        self.patch_build(fake_build)

        find_calls, load_calls = self._install([3, 1], rows)

        mids = VD.search_measure_ids_by_numbers(
            ['JN1', 'JN2'], only_good=True)

        self.assertEqual(mids, [1])
        self.assertEqual(find_calls['only_good'], False)
        self.assertEqual(load_calls['mode'], 'Только номер')
        self.assertEqual(load_calls['only_good'], False)
        self.assertEqual(load_calls['found_mids'], [3, 1])

    def test_search_only_good_all_bad_empty_result(self):
        rows = pd.DataFrame([
            {'Measure_ID': 1, 'N': 'JN1', 'Spc': 'SPC_A',
             'Status2': 'Good'},
        ])
        VD.load_spc_map_for_archive = lambda spc: _spc_map_ok()
        self.patch_build(
            lambda dfx, spc_map: _make_status_df(dfx, [False]))

        self._install([1, 5], rows)
        mids = VD.search_measure_ids_by_numbers(['JN1'], only_good=True)
        self.assertEqual(mids, [])

    def test_search_only_good_no_rows_empty_result(self):
        self._install([1, 5], pd.DataFrame())
        mids = VD.search_measure_ids_by_numbers(['JN1'], only_good=True)
        self.assertEqual(mids, [])

    def test_search_empty_numbers(self):
        self.assertEqual(
            VD.search_measure_ids_by_numbers([], only_good=True), [])


if __name__ == '__main__':
    unittest.main()
