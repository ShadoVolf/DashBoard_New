"""
Тесты выбора колонки частоты ТЧХ (F/FL) для режима PHYSICAL.

Проблема: распечатка температур в Archive_View
(prepare_temperatures_for_pdf) и метрики кривой в TempOutlier_Correction
для резонаторов с физической нагрузочной ёмкостью (LoadType=Physical)
использовали колонку F psidatatemp вместо FL.

Эталон - Temperature_Measure: MEASURE_DATA.LoadType_Dict +
add_f_25 (Make_Measure.py): PHYSICAL/Physical -> Fl_ppm (колонка FL),
остальные режимы -> Fs_ppm (колонка F).

Модули загружаются напрямую из файлов со стабами Options/пакетов,
чтобы не тянуть dearpygui и GUI-окна (как в test_virtual_nominal.py).
"""
import importlib
import importlib.util
import os
import sys
import types
import unittest

import numpy as np
import pandas as pd

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _install_stub_module(name, **attrs):
    mod = types.ModuleType(name)
    for k, v in attrs.items():
        setattr(mod, k, v)
    sys.modules[name] = mod
    return mod


def _install_stub_package(name, real_path):
    """Пакет-заглушка с __path__ на реальный каталог:
    относительные импорты работают, __init__.py не выполняется."""
    pkg = types.ModuleType(name)
    pkg.__path__ = [real_path]
    pkg.__package__ = name
    sys.modules[name] = pkg
    return pkg


def _load_from_package(pkg_name: str, file_name: str, py_name: str):
    _install_stub_package(pkg_name, os.path.join(REPO_ROOT, pkg_name))
    # Всегда загружаем СВЕЖИЙ модуль под уникальным именем: соседние
    # тесты (test_virtual_nominal) могут уже положить в sys.modules
    # неполную заглушку 'pkg.sub', перетирающую реальный модуль.
    full = f'{pkg_name}.{py_name}'
    path = os.path.join(REPO_ROOT, pkg_name, file_name)
    spec = importlib.util.spec_from_file_location(full, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[full] = mod
    spec.loader.exec_module(mod)
    return mod


def _load_utils():
    return _load_from_package('Utils', 'LoadType_Utils.py', 'LoadType_Utils')


def _ensure_mod(name, **attrs):
    """Стаб «если модуля нет - создать, иначе дополнить недостающими
    именами» - как в test_auto_protocol_processing.py: при совместном
    запуске с соседними тестами их стабы остаются рабочими объектами."""
    module = sys.modules.get(name)
    if module is None:
        module = types.ModuleType(name)
        sys.modules[name] = module
    for key, value in attrs.items():
        if not hasattr(module, key):
            setattr(module, key, value)
    return module


def _ensure_options_stub():
    """Options для Archive_Data: достаточно get_connection_string.
    Недостающие имена (get_shared_engine, _fast-протокол и т.д.)
    добавляем по образцу test_auto_protocol_processing.py - они нужны
    соседним тестам (test_spec_selection), которые не ставят свой стаб,
    если Options уже в sys.modules."""
    opt = _ensure_mod(
        'Options',
        get_connection_string=lambda: 'sqlite:///:memory:',
        get_shared_engine=lambda *a, **k: None,
        is_ai_spec_enabled=lambda: False,
        load_app_settings=lambda force=False: {},
        get_app_directory=lambda: '',
        get_app_settings_path=lambda: 'app_settings.json',
    )
    if not hasattr(opt, '_fast'):
        opt._fast = True
    if not hasattr(opt, 'is_fast_spec_search_enabled'):
        opt.is_fast_spec_search_enabled = \
            lambda: bool(getattr(sys.modules['Options'], '_fast', True))
    if not hasattr(opt, 'set_fast_spec_search'):
        opt.set_fast_spec_search = \
            lambda v: setattr(sys.modules['Options'], '_fast', bool(v)) or True
    return opt


def _ensure_real_sqlalchemy():
    """Соседние тесты (test_spec_selection) кладут в sys.modules голую
    заглушку sqlalchemy без text/create_engine. Возвращаем реальный модуль:
    Archive_Data импортирует create_engine и text на уровне модуля."""
    sa = sys.modules.get('sqlalchemy')
    if sa is not None and hasattr(sa, 'create_engine') and hasattr(sa, 'text'):
        return
    sys.modules.pop('sqlalchemy', None)
    importlib.import_module('sqlalchemy')


def _load_archive_data():
    _ensure_options_stub()
    _ensure_real_sqlalchemy()
    return _load_from_package(
        'Archive_View', 'Archive_Data.py', 'Archive_Data')


def _load_toc_metrics():
    return _load_from_package(
        'TempOutlier_Correction', 'metrics.py', 'metrics')


sys.path.insert(0, REPO_ROOT)
LT = _load_utils()
_ensure_real_sqlalchemy()
AD = _load_archive_data()
TM = _load_toc_metrics()


def _make_spc_row(load_type):
    """Строка specification (как в Archive_Print.print_archive_temperatures)."""
    return pd.Series({'Name': 'SPC_PHYS', 'LoadType': load_type,
                      'Tnastr': 25})


def _make_temps(fl_values):
    """Таблица psidatatemp для одной позиции: колонки F и FL (ppm)."""
    rows = []
    curves = {'F': [-10.0, 0.0, 20.0], 'FL': [-30.0, 0.0, 60.0]}
    for i, temp in enumerate((-40, 25, 85)):
        row = {'Measure_ID': 7, 'MSK': 'M1', 'N': 'TX0001', 'Temp': temp,
               'R': 100.0}
        if fl_values is None:
            # колонки FL нет вовсе
            row['F'] = curves['F'][i]
        else:
            row['F'] = curves['F'][i]
            row['FL'] = fl_values[i]
        rows.append(row)
    return pd.DataFrame(rows)


# ----------------------------------------------------------------------------
# Utils.LoadType_Utils
# ----------------------------------------------------------------------------
class TestNormalizeLoadType(unittest.TestCase):

    def test_physical_variants(self):
        for raw in ('PHYSICAL', 'Physical', 'physical', 'Phisical',
                    'Saunders(FL)', 'Saunders (FL)'):
            self.assertEqual(LT.normalize_load_type(raw), 'PHYSICAL', raw)

    def test_series_variants(self):
        for raw in ('SERIES', 'Series', 'Saunders(FR)', 'Saunders (FR)',
                    '0', '', None):
            self.assertEqual(LT.normalize_load_type(raw), 'SERIES', raw)

    def test_eqreact_and_numerical(self):
        self.assertEqual(LT.normalize_load_type('EqReact'), 'EQREACT')
        self.assertEqual(
            LT.normalize_load_type('Saunders (FR+FL)'), 'EQREACT')
        self.assertEqual(LT.normalize_load_type('NUMERICAL'), 'NUMERICAL')

    def test_unknown_passthrough(self):
        self.assertEqual(LT.normalize_load_type('Strange Mode'),
                         'STRANGE MODE')

    def test_uses_loaded_frequency(self):
        for raw in ('PHYSICAL', 'Physical', 'Phisical', 'Saunders(FL)'):
            self.assertTrue(LT.uses_loaded_frequency(raw), raw)
        for raw in ('Series', 'SERIES', 'EqReact', 'NUMERICAL', '0', '',
                    None, 'Saunders(FR)', 'Saunders (FR+FL)'):
            self.assertFalse(LT.uses_loaded_frequency(raw), raw)


class TestPickFrequencyColumn(unittest.TestCase):

    def test_physical_picks_fl(self):
        df = _make_temps([-30.0, 0.0, 60.0])
        col, note = LT.pick_frequency_column(df, 'Physical')
        self.assertEqual(col, 'FL')
        self.assertIn('physical', note.lower())

    def test_series_keeps_f(self):
        df = _make_temps([-30.0, 0.0, 60.0])
        col, note = LT.pick_frequency_column(df, 'Series')
        self.assertEqual(col, 'F')
        self.assertEqual(note, '')

    def test_series_without_f_falls_back_to_fl(self):
        df = _make_temps([-30.0, 0.0, 60.0]).drop(columns=['F'])
        col, _ = LT.pick_frequency_column(df, 'Series')
        self.assertEqual(col, 'FL')

    def test_physical_with_empty_fl_falls_back_to_f(self):
        df = _make_temps([np.nan, np.nan, np.nan])
        col, note = LT.pick_frequency_column(df, 'PHYSICAL')
        self.assertEqual(col, 'F')
        self.assertIn('фолбэк', note)

    def test_physical_without_fl_column_falls_back_to_f(self):
        df = _make_temps(None)
        col, note = LT.pick_frequency_column(df, 'Physical')
        self.assertEqual(col, 'F')
        self.assertIn('фолбэк', note)

    def test_missing_spec_defaults_to_f(self):
        df = _make_temps([-30.0, 0.0, 60.0])
        col, _ = LT.pick_frequency_column(df, None)
        self.assertEqual(col, 'F')
        col, _ = LT.pick_frequency_column(df, '')
        self.assertEqual(col, 'F')


# ----------------------------------------------------------------------------
# Archive_View.prepare_temperatures_for_pdf
# ----------------------------------------------------------------------------
class TestArchivePrepareTemperatures(unittest.TestCase):

    def test_physical_uses_fl_column(self):
        df = _make_temps([-30.0, 0.0, 60.0])
        spc = _make_spc_row('Physical')
        out = AD.prepare_temperatures_for_pdf(df, 25.0, spc)
        self.assertFalse(out.empty)
        # F_ переименован из FL: кривая -30/0/+60, а не F (-10/0/+20)
        self.assertAlmostEqual(float(out['F_'].min()), -30.0)
        self.assertAlmostEqual(float(out['F_'].max()), 60.0)
        # f_center - значение FL в точке настройки (25 C)
        self.assertAlmostEqual(float(out['f_center'].iloc[0]), 0.0)

    def test_series_keeps_f_column(self):
        df = _make_temps([-30.0, 0.0, 60.0])
        spc = _make_spc_row('Series')
        out = AD.prepare_temperatures_for_pdf(df, 25.0, spc)
        self.assertFalse(out.empty)
        self.assertAlmostEqual(float(out['F_'].min()), -10.0)
        self.assertAlmostEqual(float(out['F_'].max()), 20.0)

    def test_physical_empty_fl_falls_back_to_f(self):
        df = _make_temps([np.nan, np.nan, np.nan])
        spc = _make_spc_row('PHYSICAL')
        out = AD.prepare_temperatures_for_pdf(df, 25.0, spc)
        self.assertFalse(out.empty)
        self.assertAlmostEqual(float(out['F_'].min()), -10.0)
        self.assertAlmostEqual(float(out['F_'].max()), 20.0)

    def test_saunders_fl_is_physical(self):
        df = _make_temps([-30.0, 0.0, 60.0])
        spc = _make_spc_row('Saunders(FL)')
        out = AD.prepare_temperatures_for_pdf(df, 25.0, spc)
        self.assertAlmostEqual(float(out['F_'].min()), -30.0)
        self.assertAlmostEqual(float(out['F_'].max()), 60.0)

    def test_without_spec_keeps_f(self):
        df = _make_temps([-30.0, 0.0, 60.0])
        out = AD.prepare_temperatures_for_pdf(df, 25.0, None)
        self.assertAlmostEqual(float(out['F_'].min()), -10.0)
        self.assertAlmostEqual(float(out['F_'].max()), 20.0)


# ----------------------------------------------------------------------------
# Нормировка значений к температуре настройки (Fn)
# ----------------------------------------------------------------------------
class TestTnastrNormalization(unittest.TestCase):
    """Распечатка температур: значения нормируются к Fn.

    Как в Temperature_Measure (add_f_25): на температуре настройки
    должно получаться значение, близкое к 0, остальные точки -
    относительно температуры настройки.
    """

    def test_values_normalized_to_tnastr(self):
        # Кривая FL со сдвигом +5 ppm при 25 C (статическое отклонение
        # от номинала): до исправления печатались сырые значения,
        # в точке настройки 5.0 вместо ~0.
        df = _make_temps([-25.0, 5.0, 65.0])
        spc = _make_spc_row('Physical')
        out = AD.prepare_temperatures_for_pdf(df, 25.0, spc)
        self.assertFalse(out.empty)
        by_temp = dict(zip(out['Temps'].round(0), out['F_']))
        # в точке настройки - близкое к 0
        self.assertAlmostEqual(by_temp[25.0], 0.0, places=6)
        # остальные точки - относительно температуры настройки
        self.assertAlmostEqual(by_temp[-40.0], -30.0, places=6)
        self.assertAlmostEqual(by_temp[85.0], 60.0, places=6)
        # f_center - опорное значение кривой на температуре настройки
        self.assertAlmostEqual(float(out['f_center'].iloc[0]), 5.0, places=6)

    def test_series_curve_normalized(self):
        df = _make_temps([-10.0, 0.0, 20.0])
        df['F'] = [-5.0, 3.0, 17.0]   # кривая F со сдвигом +3 при 25 C
        spc = _make_spc_row('Series')
        out = AD.prepare_temperatures_for_pdf(df, 25.0, spc)
        by_temp = dict(zip(out['Temps'].round(0), out['F_']))
        self.assertAlmostEqual(by_temp[25.0], 0.0, places=6)
        self.assertAlmostEqual(by_temp[-40.0], -8.0, places=6)
        self.assertAlmostEqual(by_temp[85.0], 14.0, places=6)

    def test_normalized_series_f_column_unchanged(self):
        # F_ в psidatatemp уже нормирован (Temperature_Measure):
        # повторная нормировка ничего не меняет (в точке опоры ~0).
        df = _make_temps([-30.0, 0.0, 60.0]).rename(columns={'F': 'F_'})
        df['F_'] = [-30.0, 0.0, 60.0]
        spc = _make_spc_row('Series')
        out = AD.prepare_temperatures_for_pdf(df, 25.0, spc)
        by_temp = dict(zip(out['Temps'].round(0), out['F_']))
        self.assertAlmostEqual(by_temp[25.0], 0.0, places=6)
        self.assertAlmostEqual(by_temp[-40.0], -30.0, places=6)
        self.assertAlmostEqual(by_temp[85.0], 60.0, places=6)

    def test_tnastr_point_missing_interpolated(self):
        # Точки настройки (25 C) в профиле нет: опора берётся из
        # полинома аппроксимации (как в add_f_25), значения в точке
        # настройки всё равно ~0.
        rows = []
        curves = {'F': [-15.0, 25.0]}
        for i, temp in enumerate((-40, 85)):
            rows.append({'Measure_ID': 7, 'MSK': 'M1', 'N': 'TX0001',
                         'Temp': temp, 'R': 100.0,
                         'F': curves['F'][i]})
        df = pd.DataFrame(rows)
        out = AD.prepare_temperatures_for_pdf(df, 25.0,
                                              _make_spc_row('Series'))
        self.assertFalse(out.empty)
        # линейная интерполяция в 25 C: -15 + (25+40)/(85+40)*40 = 5.8
        self.assertAlmostEqual(float(out['f_center'].iloc[0]), 5.8, places=6)
        for _, row in out.iterrows():
            self.assertAlmostEqual(
                row['F_'],
                (curves['F'][0] if row['Temps'] == -40 else curves['F'][1])
                - 5.8, places=6)

    def test_single_point_zeroed(self):
        # Одна точка - принимается за опору, значение становится 0
        # (как в add_f_25: "одна точка: берём её как опорную, F_ = 0").
        df = _make_temps([0.0, 0.0, 0.0]).iloc[[1]].reset_index(drop=True)
        df['Temps'] = 25.0
        out = AD.prepare_temperatures_for_pdf(df, 25.0,
                                              _make_spc_row('Series'))
        self.assertFalse(out.empty)
        self.assertAlmostEqual(float(out['F_'].iloc[0]), 0.0, places=6)

    def test_same_positions_different_measures_not_mixed(self):
        # Распечатка по нескольким замерам: одинаковые позиции разных
        # замеров нормируются независимо (Measure_ID в ключе группы).
        rows = []
        for mid, offset in ((1, 0.0), (2, 10.0)):
            for i, temp in enumerate((-40, 25, 85)):
                rows.append({'Measure_ID': mid, 'MSK': 'M1',
                             'N': 'TX0001', 'Temp': temp, 'R': 100.0,
                             'F': [-10.0 + offset, 0.0 + offset,
                                   20.0 + offset][i]})
        df = pd.DataFrame(rows)
        out = AD.prepare_temperatures_for_pdf(df, 25.0,
                                              _make_spc_row('Series'))
        self.assertFalse(out.empty)
        for mid, grp in out.groupby('Measure_ID'):
            at_nastr = grp.loc[grp['Temps'].round(0) == 25.0, 'F_']
            self.assertAlmostEqual(float(at_nastr.iloc[0]), 0.0, places=6,
                                   msg=f'Measure_ID={mid}')
            self.assertAlmostEqual(
                float(grp.loc[grp['Temps'].round(0) == -40.0, 'F_'].iloc[0]),
                -10.0, places=6, msg=f'Measure_ID={mid}')

    def test_polynom_degree_from_spec(self):
        # Степень полинома берётся из поля polinom спецификации:
        # парабола (polinom=2) на 3 точках проходит через них точно,
        # и опора на 25 C ровно 0; МНК-прямая (polinom=1) даёт другую
        # опору - значение LSQ-линии в точке 25 C.
        df = _make_temps([-30.0, 0.0, 60.0])
        spc = _make_spc_row('Physical')

        spc['polinom'] = 2
        out2 = AD.prepare_temperatures_for_pdf(df, 25.0, spc)
        self.assertAlmostEqual(float(out2['f_center'].iloc[0]), 0.0,
                               places=6)

        # МНК-прямая по точкам (-40,-30), (25,0), (85,60):
        # b = 16800/23450, f(25) = 5250/469 ~= 11.194
        spc['polinom'] = 1
        out1 = AD.prepare_temperatures_for_pdf(df, 25.0, spc)
        self.assertAlmostEqual(float(out1['f_center'].iloc[0]),
                               5250.0 / 469.0, places=6)


# ----------------------------------------------------------------------------
# TempOutlier_Correction.metrics
# ----------------------------------------------------------------------------
class TestTocCurveMetrics(unittest.TestCase):

    SPEC_BASE = {'t_nakl': None, 't_nastr': 25.0, 'degree': 1,
                 'ta': -40.0, 'tb': 85.0}

    def _spec(self, load_type):
        spec = dict(self.SPEC_BASE)
        spec['load_type'] = load_type
        return spec

    def test_physical_metrics_from_fl(self):
        temps = _make_temps([-30.0, 0.0, 60.0])
        temps['Measure_ID'] = 7
        m = TM.compute_curve_metrics(temps, f_col=TM.resolve_curve_f_col(
            temps, self._spec('Physical')), spec=self._spec('Physical'))
        self.assertAlmostEqual(m['Fmax'], 60.0)
        self.assertAlmostEqual(m['Fmin'], -30.0)
        self.assertAlmostEqual(m['Fptp'], 90.0)

    def test_series_metrics_from_f(self):
        temps = _make_temps([-30.0, 0.0, 60.0])
        temps['Measure_ID'] = 7
        m = TM.compute_curve_metrics(temps, f_col=TM.resolve_curve_f_col(
            temps, self._spec('Series')), spec=self._spec('Series'))
        self.assertAlmostEqual(m['Fmax'], 20.0)
        self.assertAlmostEqual(m['Fmin'], -10.0)
        self.assertAlmostEqual(m['Fptp'], 30.0)

    def test_build_summary_table_physical_uses_fl(self):
        temps = _make_temps([-30.0, 0.0, 60.0])
        temps['Measure_ID'] = 7
        summary = TM.build_summary_table(pd.DataFrame(), temps, 7,
                                         spec=self._spec('Physical'))
        self.assertAlmostEqual(float(summary['Fmax'].iloc[0]), 60.0)
        self.assertAlmostEqual(float(summary['Fmin'].iloc[0]), -30.0)

    def test_build_summary_table_series_uses_f(self):
        temps = _make_temps([-30.0, 0.0, 60.0])
        temps['Measure_ID'] = 7
        summary = TM.build_summary_table(pd.DataFrame(), temps, 7,
                                         spec=self._spec('Series'))
        self.assertAlmostEqual(float(summary['Fmax'].iloc[0]), 20.0)
        self.assertAlmostEqual(float(summary['Fmin'].iloc[0]), -10.0)

    def test_apply_metrics_to_psidata_physical_uses_fl(self):
        temps = _make_temps([-30.0, 0.0, 60.0])
        temps['Measure_ID'] = 7
        psi = pd.DataFrame([{'Measure_ID': 7, 'N': 'TX0001',
                             'Fmax': np.nan, 'Fmin': np.nan}])
        out = TM.apply_metrics_to_psidata(psi, temps, 7,
                                          spec=self._spec('Physical'))
        self.assertAlmostEqual(float(out['Fmax'].iloc[0]), 60.0)
        self.assertAlmostEqual(float(out['Fmin'].iloc[0]), -30.0)

    def test_apply_metrics_to_psidata_series_uses_f(self):
        temps = _make_temps([-30.0, 0.0, 60.0])
        temps['Measure_ID'] = 7
        psi = pd.DataFrame([{'Measure_ID': 7, 'N': 'TX0001',
                             'Fmax': np.nan, 'Fmin': np.nan}])
        out = TM.apply_metrics_to_psidata(psi, temps, 7,
                                          spec=self._spec('Series'))
        self.assertAlmostEqual(float(out['Fmax'].iloc[0]), 20.0)
        self.assertAlmostEqual(float(out['Fmin'].iloc[0]), -10.0)


if __name__ == '__main__':
    unittest.main()
