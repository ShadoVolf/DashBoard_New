"""
Тесты логики вывода столбцов ТГК (Ftgk / Rtgk) по отметкам спецификации.

Проверяется:
  * Archive_View.Archive_Data.load_spc_map_for_archive — параметры ТГК
    добавляются при включённых отметках в спецификации и не дублируются,
    если строка уже пришла из spc_map_table. Добавление требует
    включённого флага is_tgk_columns_visible (галочка «Столбцы ТГК
    (Ftgk/Rtgk)» в Архиве, по умолчанию выключена): без флага ТГК-строк
    в spc_map нет вообще — ни в таблице, ни в нормах, ни в протоколах,
    ни в экспорте;
  * Archive_View.Archive_Data._compute_param_masks — ТГК-параметры
    информационные: не бракуют изделие (в том числе при NaN в данных);
  * Temperature_Measure.Make_Measure.load_spc_map — параметры ТГК
    добавляются в карту параметров протокола;
  * Temperature_Measure.Make_Measure.exclude_spfr_from_rejection /
    update_statuses_based_on_nan — ТГК-параметры исключены из браковки;
  * Temperature_Measure.Make_Measure.prepare_print — при
    show_tgk_columns=False (по умолчанию) ТГК-столбцов нет вообще,
    при True заголовки подставляются и столбцы выводятся;
  * правило отображения ТГК: значение с модулем больше 10000 — мусорное,
    вместо него выводится пустая строка (apply_rounding,
    build_archive_print_data, prepare_print); обычные параметры правило
    не затрагивает, ровно 10000 и NaN не гасятся; правило действует
    всегда, независимо от галочки показа столбцов.

Тяжёлые зависимости (sqlalchemy, serial, mysql.connector, Control_RK
с Windows-шрифтами reportlab) подменяются стабами — в тестовом окружении
их нет, а тестируемая логика их не использует.
"""
import importlib.util
import os
import sys
import types
import unittest

import numpy as np
import pandas as pd

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


# ----------------------------------------------------------------------------
# Стабы отсутствующих/тяжёлых зависимостей
# ----------------------------------------------------------------------------
def _install_stub_module(name, **attrs):
    mod = types.ModuleType(name)
    for k, v in attrs.items():
        setattr(mod, k, v)
    sys.modules[name] = mod
    return mod


def _ensure_stub_deps():
    if 'sqlalchemy' not in sys.modules or not hasattr(
            sys.modules['sqlalchemy'], 'create_engine'):
        sa = _install_stub_module('sqlalchemy')
        sa.text = lambda sql, *a, **k: sql
        for n in ('create_engine', 'func', 'update', 'MetaData', 'Table'):
            setattr(sa, n, lambda *a, **k: None)
        sa.orm = types.SimpleNamespace(sessionmaker=lambda *a, **k: None)
        sys.modules['sqlalchemy.orm'] = sa.orm
    if 'serial' not in sys.modules:
        _install_stub_module('serial')
    if 'mysql.connector' not in sys.modules:
        mysql = _install_stub_module('mysql')
        conn = _install_stub_module('mysql.connector')
        for n in ('Error', 'ConnectError'):
            setattr(conn, n, type(n, (Exception,), {}))
        conn.connect = lambda *a, **k: None
        mysql.connector = conn
    # Control_RK тянет Report с Windows-шрифтами — стаб с теми же именами
    ctrl = sys.modules.get('Temperature_Measure.Control_RK')
    if ctrl is None or not hasattr(ctrl, 'find_temperature_correction'):
        ctrl = _install_stub_module(
            'Temperature_Measure.Control_RK',
            find_temperature_correction=lambda *a, **k: None,
            find_temperature_correction_network=lambda *a, **k: None,
            calculate_corrections=lambda *a, **k: None,
            calculate_temperature_correction=lambda *a, **k: None,
            calculate_rq_corrections=lambda *a, **k: None,
        )
        ctrl.__path__ = []
    pkg = sys.modules.get('Temperature_Measure')
    if pkg is None or not hasattr(pkg, '__path__'):
        pkg = _install_stub_module('Temperature_Measure')
        pkg.__path__ = [os.path.join(REPO_ROOT, 'Temperature_Measure')]
        pkg.__package__ = 'Temperature_Measure'


def _load_module_from_file(fqname, rel_path):
    """Загрузить реальный модуль из файла (заменяя возможные стабы)."""
    _ensure_stub_deps()
    sys.path.insert(0, REPO_ROOT)
    if 'Options' not in sys.modules:
        import Options  # noqa: F401
    path = os.path.join(REPO_ROOT, rel_path)
    spec = importlib.util.spec_from_file_location(fqname, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[fqname] = mod
    spec.loader.exec_module(mod)
    return mod


def _load_archive_data():
    if 'Archive_View' not in sys.modules or not hasattr(
            sys.modules['Archive_View'], '__path__'):
        pkg = _install_stub_module('Archive_View')
        pkg.__path__ = [os.path.join(REPO_ROOT, 'Archive_View')]
        pkg.__package__ = 'Archive_View'
    return _load_module_from_file(
        'Archive_View.Archive_Data', 'Archive_View/Archive_Data.py')


def _load_make_measure():
    return _load_module_from_file(
        'Temperature_Measure.Make_Measure', 'Temperature_Measure/Make_Measure.py')


# ----------------------------------------------------------------------------
# Тестовые данные
# ----------------------------------------------------------------------------
def make_spec_row(**overrides):
    """Строка спецификации с отметками ТГК."""
    row = {
        'ID': 1, 'Name': 'S1', 'NameR': 'Р1',
        # базовые параметры
        'Ft': 1, 'Fmax': 50.0, 'Fmin': -50.0,
        # отметки ТГК
        'Ftgk': 1, 'Rtgk': 1,
    }
    row.update(overrides)
    return pd.Series(row)


def make_spc_map_table(with_tgk_rows=False):
    """Мини-копия spc_map_table (только базовые строки)."""
    rows = [
        {'ID': 4, 'Parameter_Name': 'F', 'Use': 'Ft', 'Max': 'Fmax',
         'Min': 'Fmin', 'Note': 'Точность настройки, ppm', 'Note_mini': 'F, ppm',
         'Code': 86, 'Round': 1, 'Order': 1},
    ]
    if with_tgk_rows:
        # как если бы в БД уже добавили строки ТГК (защита от дублей)
        rows.append({'ID': 44, 'Parameter_Name': 'Ftgk', 'Use': 'Ftgk',
                     'Max': 'Ftgkmax', 'Min': 'Ftgkmin',
                     'Note': 'Ftgk из таблицы', 'Note_mini': 'Ftgk, ppm',
                     'Code': 86, 'Round': 1, 'Order': 90})
    return pd.DataFrame(rows)


FIELD_MAP = pd.DataFrame([
    {'Parameter': 'F', 'Field': 'F'},
    {'Parameter': 'Ftgk', 'Field': 'Ftgk'},
    {'Parameter': 'Rtgk', 'Field': 'Rtgk'},
])


# ----------------------------------------------------------------------------
# Тесты модуля Архив (Archive_View.Archive_Data)
# ----------------------------------------------------------------------------
class ArchiveDataTestCase(unittest.TestCase):
    """Базовый класс с загрузкой Archive_Data и подменой БД."""

    def setUp(self):
        self.mod = _load_archive_data()
        self._orig_read_sql = pd.read_sql

        mod = self.mod

        def _fake_create_engine(*a, **k):
            return object()

        def _fake_read_sql(sql, con=None, *args, **kwargs):
            s = str(sql)
            if 'specification' in s:
                return pd.DataFrame([self._spec_row.to_dict()])
            if 'spc_map_table' in s:
                return self._spc_map_table.copy()
            if 'psidata_map_table' in s:
                return FIELD_MAP.copy()
            return self._orig_read_sql(sql, con, *args, **kwargs)

        self._fake_read_sql = _fake_read_sql
        mod.create_engine = _fake_create_engine
        pd.read_sql = _fake_read_sql
        mod._FIELD_MAP_CACHE = None

        # NEW: галочка «Столбцы ТГК» по умолчанию выключена — каждый
        # тест включает её явно через addCleanup-сброс при необходимости.
        mod.set_tgk_columns_visible(False)
        self.addCleanup(mod.set_tgk_columns_visible, False)

        self.addCleanup(self._restore)

    def _restore(self):
        pd.read_sql = self._orig_read_sql
        self.mod._FIELD_MAP_CACHE = None

    def set_db(self, spec_row, spc_map_table):
        self._spec_row = spec_row
        self._spc_map_table = spc_map_table


class TestArchiveTgkColumns(ArchiveDataTestCase):
    def test_tgk_added_when_marks_set(self):
        """Флаг включён + отметки Ftgk/Rtgk=1 -> параметры в карте архива."""
        self.mod.set_tgk_columns_visible(True)
        self.set_db(make_spec_row(), make_spc_map_table())
        spc_map = self.mod.load_spc_map_for_archive('S1')

        params = set(spc_map['Parameter'])
        self.assertIn('Ftgk', params)
        self.assertIn('Rtgk', params)

        ftgk = spc_map[spc_map['Parameter'] == 'Ftgk'].iloc[0]
        self.assertEqual(ftgk['Note'], 'Точность настройки ТГК, ppm')
        self.assertEqual(ftgk['Note_mini'], 'Ftgk, ppm')
        self.assertTrue(pd.isna(ftgk['Max']))
        self.assertTrue(pd.isna(ftgk['Min']))
        self.assertEqual(ftgk['Round'], 1)
        self.assertEqual(ftgk['Order'], 90)

        rtgk = spc_map[spc_map['Parameter'] == 'Rtgk'].iloc[0]
        self.assertEqual(rtgk['Note'], 'Сопротивление ТГК, Ом')
        self.assertEqual(rtgk['Note_mini'], 'Rtgk, Ом')
        self.assertEqual(rtgk['Order'], 91)

    def test_tgk_gated_by_flag_when_marks_set(self):
        """Галочка выключена (по умолчанию) -> ТГК-строк в карте нет,
        даже если отметки в спецификации включены."""
        self.set_db(make_spec_row(), make_spc_map_table())
        spc_map = self.mod.load_spc_map_for_archive('S1')

        self.assertFalse(self.mod.is_tgk_columns_visible())
        params = set(spc_map['Parameter'])
        self.assertNotIn('Ftgk', params)
        self.assertNotIn('Rtgk', params)

    def test_tgk_absent_when_marks_unset(self):
        """Флаг включён, но отметки Ftgk/Rtgk=0 -> параметры не добавляются."""
        self.mod.set_tgk_columns_visible(True)
        self.set_db(make_spec_row(Ftgk=0, Rtgk=0), make_spc_map_table())
        spc_map = self.mod.load_spc_map_for_archive('S1')
        params = set(spc_map['Parameter'])
        self.assertNotIn('Ftgk', params)
        self.assertNotIn('Rtgk', params)

    def test_tgk_absent_when_mark_columns_missing(self):
        """Колонок отметок нет в спецификации -> параметры не добавляются."""
        self.mod.set_tgk_columns_visible(True)
        self.set_db(make_spec_row(), make_spc_map_table())
        # удаляем отметки из строки спецификации
        row = self._spec_row.drop(labels=['Ftgk', 'Rtgk'])
        self._spec_row = row
        spc_map = self.mod.load_spc_map_for_archive('S1')
        params = set(spc_map['Parameter'])
        self.assertNotIn('Ftgk', params)
        self.assertNotIn('Rtgk', params)

    def test_no_duplicates_if_in_spc_map_table(self):
        """Если строка Ftgk уже есть в spc_map_table — дубль не создаётся."""
        self.mod.set_tgk_columns_visible(True)
        self.set_db(make_spec_row(), make_spc_map_table(with_tgk_rows=True))
        spc_map = self.mod.load_spc_map_for_archive('S1')
        ftgk_rows = spc_map[spc_map['Parameter'] == 'Ftgk']
        self.assertEqual(len(ftgk_rows), 1)
        # строка пришла из spc_map_table — её Note сохранён
        self.assertEqual(ftgk_rows.iloc[0]['Note'], 'Ftgk из таблицы')

    def test_tgk_row_from_spc_map_table_gated_by_flag(self):
        """Строка ТГК, пришедшая из spc_map_table, тоже подчиняется
        галочке: без неё столбцов нет вообще."""
        self.set_db(make_spec_row(), make_spc_map_table(with_tgk_rows=True))
        spc_map = self.mod.load_spc_map_for_archive('S1')
        params = set(spc_map['Parameter'])
        self.assertNotIn('Ftgk', params)

        self.mod.set_tgk_columns_visible(True)
        spc_map_on = self.mod.load_spc_map_for_archive('S1')
        params_on = set(spc_map_on['Parameter'])
        self.assertIn('Ftgk', params_on)

    def test_tgk_not_rejected_with_nan(self):
        """ТГК-параметры информационные: NaN в столбце не бракует изделие."""
        self.mod.set_tgk_columns_visible(True)
        self.set_db(make_spec_row(), make_spc_map_table())
        spc_map = self.mod.load_spc_map_for_archive('S1')

        mapped = pd.DataFrame({
            'F': [1.0, 2.0, 3.0],
            'Ftgk': [np.nan, 5.0, np.nan],   # есть NaN
            'Rtgk': [np.nan, np.nan, np.nan],  # все NaN
        })
        masks = self.mod._compute_param_masks(mapped, spc_map)

        self.assertIn('Ftgk', masks)
        self.assertIn('Rtgk', masks)
        # информационные параметры всегда «годны»
        self.assertTrue(masks['Ftgk'].all())
        self.assertTrue(masks['Rtgk'].all())

        # общий статус не портится ТГК-столбцами
        overall = self.mod._compute_spec_status(mapped, spc_map)
        self.assertTrue(overall.all())

    def test_status_df_with_tgk(self):
        """build_archive_status_df: ТГК-столбцы не меняют статус изделия."""
        self.mod.set_tgk_columns_visible(True)
        self.set_db(make_spec_row(), make_spc_map_table())
        spc_map = self.mod.load_spc_map_for_archive('S1')

        df = pd.DataFrame({
            'Position': ['A1', 'A2'],
            'N': ['XL1', 'XL2'],
            'F': [1.0, 100.0],               # вторая строка вне нормы
            'Ftgk': [np.nan, 5.0],
            'Rtgk': [np.nan, np.nan],
        })
        status = self.mod.build_archive_status_df(df, spc_map)
        self.assertEqual(status['Status'].tolist(), [True, False])
        # при этом per-param статус ТГК не False из-за NaN
        self.assertTrue(status['Ftgk_status'].all())
        self.assertTrue(status['Rtgk_status'].all())


# ----------------------------------------------------------------------------
# Правило отображения ТГК: |значение| > 10000 -> пустая строка
# ----------------------------------------------------------------------------
class TestTgkBlankOverLimit(ArchiveDataTestCase):
    """|значение| Ftgk/Rtgk > 10000 -> пустая строка в выводе."""

    def test_mask_helper_basics(self):
        """_mask_tgk_out_of_limit: гасит только |v| > 10000."""
        mod = self.mod
        s = pd.Series([5.55, 12345.67, -20000.1, 10000.0, -10000.0, np.nan])
        out = mod._mask_tgk_out_of_limit(s)
        self.assertEqual(out.iloc[0], 5.55)          # малое значение
        self.assertEqual(out.iloc[1], '')            # > 10000
        self.assertEqual(out.iloc[2], '')            # <-10000 по модулю
        self.assertEqual(out.iloc[3], 10000.0)       # ровно 10000 — остаётся
        self.assertEqual(out.iloc[4], -10000.0)      # ровно -10000 — остаётся
        self.assertTrue(pd.isna(out.iloc[5]))        # NaN не трогаем

        # идемпотентность: '' при повторном вызове остаётся ''
        again = mod._mask_tgk_out_of_limit(out)
        self.assertEqual(again.iloc[1], '')
        self.assertEqual(again.iloc[0], 5.55)

    def test_apply_rounding_blanks_tgk(self):
        """apply_rounding: ТГК-значения с |v| > 10000 -> ''."""
        self.mod.set_tgk_columns_visible(True)
        self.set_db(make_spec_row(), make_spc_map_table())
        spc_map = self.mod.load_spc_map_for_archive('S1')

        df = pd.DataFrame({
            'F': [1.0, 2.0, 3.0, 4.0],
            'Ftgk': [5.55, 12345.67, -20000.1, np.nan],
            'Rtgk': [100.0, 99999.0, 100.0, 100.0],
        })
        out = self.mod.apply_rounding(df, spc_map)
        self.assertEqual(out['Ftgk'].iloc[0], 5.6)   # округление по Round=1
        self.assertEqual(out['Ftgk'].iloc[1], '')    # |v| > 10000
        self.assertEqual(out['Ftgk'].iloc[2], '')
        self.assertTrue(pd.isna(out['Ftgk'].iloc[3]))
        self.assertEqual(out['Rtgk'].iloc[1], '')
        # исходный df не изменён
        self.assertEqual(df['Ftgk'].iloc[1], 12345.67)

    def test_apply_rounding_does_not_blank_other_params(self):
        """apply_rounding: правило только для ТГК — F=20000 остаётся."""
        self.mod.set_tgk_columns_visible(True)
        self.set_db(make_spec_row(), make_spc_map_table())
        spc_map = self.mod.load_spc_map_for_archive('S1')

        df = pd.DataFrame({'F': [20000.0], 'Ftgk': [5.0], 'Rtgk': [6.0]})
        out = self.mod.apply_rounding(df, spc_map)
        self.assertEqual(out['F'].iloc[0], 20000.0)
        self.assertEqual(out['Ftgk'].iloc[0], 5.0)

    def test_archive_print_data_blanks_tgk(self):
        """build_archive_print_data: ТГК > 10000 -> '' в данных протокола."""
        self.mod.set_tgk_columns_visible(True)
        self.set_db(make_spec_row(), make_spc_map_table())
        spc_map = self.mod.load_spc_map_for_archive('S1')

        df = pd.DataFrame({
            'Position': ['A1', 'A2', 'A3'],
            'N': ['XL1', 'XL2', 'XL3'],
            'F': [1.0, 20000.0, 3.0],            # F — не ТГК, не гасится
            'Ftgk': [5.55, 12345.67, np.nan],
            'Rtgk': [10000.0, -99999.0, 7.8],
        })
        out = self.mod.build_archive_print_data(df, spc_map)

        self.assertEqual(out['Ftgk'].iloc[0], 5.6)   # обычное значение
        self.assertEqual(out['Ftgk'].iloc[1], '')    # мусорное -> ''
        self.assertEqual(out['Ftgk'].iloc[2], '')    # NaN -> '' (fillna)
        self.assertEqual(out['Rtgk'].iloc[0], 10000.0)  # граница — остаётся
        self.assertEqual(out['Rtgk'].iloc[1], '')
        self.assertEqual(out['Rtgk'].iloc[2], 7.8)
        # обычный параметр со значением > 10000 не гасится
        self.assertEqual(out['F'].iloc[1], 20000.0)

    def test_tgk_blank_mask_independent_of_columns_flag(self):
        """Маска мусорных значений действует всегда — независимо от
        галочки показа столбцов: при выключенном флаге столбцов нет
        вообще; при включённом мусор всё равно гасится в ''.
        """
        # флаг включён: столбцы есть, мусор гасится
        self.mod.set_tgk_columns_visible(True)
        self.set_db(make_spec_row(), make_spc_map_table())
        spc_map_on = self.mod.load_spc_map_for_archive('S1')

        df = pd.DataFrame({
            'Position': ['A1'], 'N': ['XL1'],
            'F': [1.0], 'Ftgk': [12345.67], 'Rtgk': [-99999.0],
        })
        out_on = self.mod.build_archive_print_data(df.copy(), spc_map_on)
        self.assertEqual(out_on['Ftgk'].iloc[0], '')    # мусор -> ''
        self.assertEqual(out_on['Rtgk'].iloc[0], '')
        # обычный параметр не затронут
        self.assertEqual(out_on['F'].iloc[0], 1.0)

        out_round = self.mod.apply_rounding(df.copy(), spc_map_on)
        self.assertEqual(out_round['Ftgk'].iloc[0], '')
        self.assertEqual(out_round['Rtgk'].iloc[0], '')

        # флаг выключен: ТГК-строк в spc_map нет, столбцов нет вообще
        self.mod.set_tgk_columns_visible(False)
        spc_map_off = self.mod.load_spc_map_for_archive('S1')
        params_off = set(spc_map_off['Parameter'])
        self.assertNotIn('Ftgk', params_off)
        self.assertNotIn('Rtgk', params_off)
        out_off = self.mod.build_archive_print_data(df.copy(), spc_map_off)
        self.assertNotIn('Ftgk', out_off.columns)
        self.assertNotIn('Rtgk', out_off.columns)


# ----------------------------------------------------------------------------
# Тесты протокола измерений (Temperature_Measure.Make_Measure)
# ----------------------------------------------------------------------------
class TestMeasureTgkColumns(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.mod = _load_make_measure()

    def _run_load_spc_map(self, spec_row, spc_table):
        orig_read_sql = pd.read_sql

        def _fake_read_sql(sql, con=None, *args, **kwargs):
            s = str(sql)
            if 'spc_map_table' in s:
                return spc_table.copy()
            if 'spc_dopusk_map_table' in s:
                return pd.DataFrame(
                    columns=['ID', 'Parameter', 'Dopusk_units', 'Dopusk_%'])
            return orig_read_sql(sql, con, *args, **kwargs)

        orig_engine = self.mod.get_shared_engine
        self.mod.get_shared_engine = lambda: object()
        pd.read_sql = _fake_read_sql
        try:
            return self.mod.load_spc_map(spec_row)
        finally:
            pd.read_sql = orig_read_sql
            self.mod.get_shared_engine = orig_engine

    def test_load_spc_map_adds_tgk(self):
        """Отметки в спецификации -> Ftgk/Rtgk в карте параметров."""
        spec_row = make_spec_row().drop(labels=['Ftgk', 'Rtgk'])
        spec_row['Ftgk'] = 1
        spec_row['Rtgk'] = 1
        result = self._run_load_spc_map(spec_row, make_spc_map_table())

        self.assertIn('Ftgk', set(result['Parameter']))
        self.assertIn('Rtgk', set(result['Parameter']))
        ftgk = result[result['Parameter'] == 'Ftgk'].iloc[0]
        self.assertTrue(pd.isna(ftgk['Max']))
        self.assertTrue(pd.isna(ftgk['Min']))
        self.assertEqual(str(ftgk['Code']), '0')

    def test_load_spc_map_no_tgk_when_unset(self):
        spec_row = make_spec_row(Ftgk=0, Rtgk=0)
        result = self._run_load_spc_map(spec_row, make_spc_map_table())
        params = set(result['Parameter'])
        self.assertNotIn('Ftgk', params)
        self.assertNotIn('Rtgk', params)

    def test_tgk_excluded_from_rejection(self):
        """exclude_spfr_from_rejection: ТГК-параметры всегда True."""
        import numpy as _np
        params = ['F', 'Ftgk', 'Rtgk']
        mask = pd.DataFrame({
            'F': [True, False],
            'Ftgk': [False, False],   # вне нормы / NaN — но должно стать True
            'Rtgk': [False, False],
        })
        result = self.mod.exclude_spfr_from_rejection(mask, params)
        self.assertTrue(result['Ftgk'].all())
        self.assertTrue(result['Rtgk'].all())
        # F не тронут
        self.assertEqual(result['F'].tolist(), [True, False])

    def test_nan_statuses_ignore_tgk(self):
        """update_statuses_based_on_nan: NaN в ТГК-столбцах не бракует."""
        result_df = pd.DataFrame({
            'Positions': ['A1'], 'Numbers': ['XL1'],
            'Status': [True], 'Status2': ['Good'], 'Anomal_Status': [False],
            'Ftgk_status': [True],
        })
        data_df = pd.DataFrame({
            'Positions': ['A1'], 'Numbers': ['XL1'],
            'Status': [True],
            'Ftgk': [np.nan],            # NaN только в ТГК-столбце
        })
        out_result, out_data = self.mod.update_statuses_based_on_nan(
            result_df, data_df, ['Ftgk'])
        self.assertTrue(out_result['Status'].iloc[0])
        self.assertFalse(out_result['Anomal_Status'].iloc[0])
        self.assertTrue(out_result['Ftgk_status'].iloc[0])

    def test_prepare_print_headers(self):
        """prepare_print(show_tgk_columns=True): столбцы ТГК выводятся
        с человекочитаемыми заголовками."""
        # как в реальном потоке: data = result_df2 (без Status),
        # Status приходит из data_status при merge внутри prepare_print
        data = pd.DataFrame({
            'SETUPNUM': [1],
            'Positions': ['A1'], 'Position_index': [1], 'Numbers': ['XL1'],
            'F': [1.5], 'Ftgk': [2.5], 'Rtgk': [3.5],
        })
        data_status = pd.DataFrame({
            'Positions': ['A1'], 'Numbers': ['XL1'],
            'Status': [True], 'Status2': ['Good'],
        })

        orig_read_sql = pd.read_sql
        orig_engine = self.mod.get_shared_engine

        def _fake_read_sql(sql, con=None, *args, **kwargs):
            s = str(sql)
            if 'spc_map_table' in s:
                return make_spc_map_table()
            return orig_read_sql(sql, con, *args, **kwargs)

        pd.read_sql = _fake_read_sql
        self.mod.get_shared_engine = lambda: object()
        try:
            print_data, rename_dict = self.mod.prepare_print(
                data.copy(), data_status, show_tgk_columns=True)
        finally:
            pd.read_sql = orig_read_sql
            self.mod.get_shared_engine = orig_engine

        self.assertIn('Ftgk', print_data.columns)
        self.assertIn('Rtgk', print_data.columns)
        self.assertEqual(rename_dict['Ftgk'], 'Точность настройки ТГК, ppm')
        self.assertEqual(rename_dict['Rtgk'], 'Сопротивление ТГК, Ом')

    def test_prepare_print_tgk_columns_gated_by_flag(self):
        """prepare_print: без show_tgk_columns (по умолчанию) ТГК-столбцов
        нет вообще; при True — выводятся."""
        data = pd.DataFrame({
            'SETUPNUM': [1],
            'Positions': ['A1'], 'Position_index': [1], 'Numbers': ['XL1'],
            'F': [1.5], 'Ftgk': [2.5], 'Rtgk': [3.5],
        })
        data_status = pd.DataFrame({
            'Positions': ['A1'], 'Numbers': ['XL1'],
            'Status': [True], 'Status2': ['Good'],
        })

        orig_read_sql = pd.read_sql
        orig_engine = self.mod.get_shared_engine

        def _fake_read_sql(sql, con=None, *args, **kwargs):
            s = str(sql)
            if 'spc_map_table' in s:
                return make_spc_map_table()
            return orig_read_sql(sql, con, *args, **kwargs)

        pd.read_sql = _fake_read_sql
        self.mod.get_shared_engine = lambda: object()
        try:
            # по умолчанию (флаг выключен) — столбцов нет вообще
            print_data_off, _ = self.mod.prepare_print(
                data.copy(), data_status)
            # флаг включён — столбцы добавляются
            print_data_on, _ = self.mod.prepare_print(
                data.copy(), data_status, show_tgk_columns=True)
        finally:
            pd.read_sql = orig_read_sql
            self.mod.get_shared_engine = orig_engine

        self.assertNotIn('Ftgk', print_data_off.columns)
        self.assertNotIn('Rtgk', print_data_off.columns)
        self.assertIn('F', print_data_off.columns)

        self.assertIn('Ftgk', print_data_on.columns)
        self.assertIn('Rtgk', print_data_on.columns)
        self.assertEqual(print_data_on['Ftgk'].iloc[0], 2.5)
        self.assertEqual(print_data_on['Rtgk'].iloc[0], 3.5)

    def test_prepare_print_blanks_tgk_over_limit(self):
        """prepare_print(show_tgk_columns=True): Ftgk/Rtgk с |v| > 10000 -> ''.

        Общее правило модуля (mask(abs >= 10000 -> NaN) для всех числовых
        колонок) уже превращает мусор в NaN; для ТГК NaN дополнительно
        гасится в '' — иначе reportlab печатает текст 'nan'. Маска
        действует всегда, независимо от галочки показа столбцов.
        """
        data = pd.DataFrame({
            'SETUPNUM': [1, 1, 1],
            'Positions': ['A1', 'A2', 'A3'],
            'Position_index': [1, 2, 3],
            'Numbers': ['XL1', 'XL2', 'XL3'],
            'F': [1.5, 20000.0, 2.5],            # F — не ТГК (см. прим. ниже)
            'Ftgk': [2.5, 99999.0, -123456.78],
            'Rtgk': [3.5, 10000.0, np.nan],
        })
        data_status = pd.DataFrame({
            'Positions': ['A1', 'A2', 'A3'],
            'Numbers': ['XL1', 'XL2', 'XL3'],
            'Status': [True, True, True],
            'Status2': ['Good', 'Good', 'Good'],
        })

        orig_read_sql = pd.read_sql
        orig_engine = self.mod.get_shared_engine

        def _fake_read_sql(sql, con=None, *args, **kwargs):
            s = str(sql)
            if 'spc_map_table' in s:
                return make_spc_map_table()
            return orig_read_sql(sql, con, *args, **kwargs)

        pd.read_sql = _fake_read_sql
        self.mod.get_shared_engine = lambda: object()
        try:
            print_data, _ = self.mod.prepare_print(
                data.copy(), data_status, show_tgk_columns=True)
        finally:
            pd.read_sql = orig_read_sql
            self.mod.get_shared_engine = orig_engine

        self.assertEqual(print_data['Ftgk'].iloc[0], 2.5)   # обычное
        self.assertEqual(print_data['Ftgk'].iloc[1], '')    # > 10000
        self.assertEqual(print_data['Ftgk'].iloc[2], '')    # <-10000
        self.assertEqual(print_data['Rtgk'].iloc[0], 3.5)
        # 10000.0: общее правило модуля (>= 10000 -> NaN для всех колонок)
        # плюс гашение NaN в '' у ТГК
        self.assertEqual(print_data['Rtgk'].iloc[1], '')
        self.assertEqual(print_data['Rtgk'].iloc[2], '')    # NaN -> ''
        # обычный параметр остаётся числом (общий mask даёт NaN, но не '')
        self.assertTrue(pd.isna(print_data['F'].iloc[1]))
        self.assertEqual(print_data['F'].iloc[0], 1.5)


if __name__ == '__main__':
    unittest.main(verbosity=2)
