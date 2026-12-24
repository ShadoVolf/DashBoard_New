"""
Тесты логики выбора номинальной частоты (Fn) в Virtual_Measure.

Логика перенесена из PM.cpp / Main.cpp (MeasureSQL, ветка KH7700):
    * TCHType == 'Fs(Fr)'                -> номинал от F;
    * TCHType in ('FL', 'FL0')            -> номинал от FL;
    * TCHType == 'по замеру' и прочие     -> по типу измерения:
          Series / Saunders(FR)            -> F (послед. резонанс),
          EqReact и прочие                -> FL (нагруз. резонанс);
    * приоритет — готовый Fn из psidatatemp (центральная частота ТЧХ);
    * точка настройки Tnastr приравнивается к номиналу;
    * Fmax/Fmin/Fptp/Fptp_2/Fmaxm — отклонения от номинала.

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

# Настройки без случайных отклонений: generate_value -> base_val,
# F_ratio = R_ratio = 1.0 — проверяем чистую логику номинала.
NO_VARIANCE_SETTINGS = {
    'variance': {
        'preserve_status': False,
        'max_delta_percent': 0,
        'max_delta_absolute': 0,
    },
    'nn': {},
}


# ----------------------------------------------------------------------------
# Тесты правила PM.cpp: выбор поля ТЧХ
# ----------------------------------------------------------------------------
class TestTchFrequencyField(unittest.TestCase):

    def test_po_zameru_by_load_type(self):
        # 'по замеру': Series/Saunders(FR) -> F
        self.assertEqual(
            VD._tch_frequency_field('по замеру', 'Series'), 'F')
        self.assertEqual(
            VD._tch_frequency_field('по замеру', 'Saunders(FR)'), 'F')
        # EqReact и прочие -> FL
        self.assertEqual(
            VD._tch_frequency_field('по замеру', 'EqReact'), 'FL')
        self.assertEqual(
            VD._tch_frequency_field('по замеру', 'Saunders (FR+FL)'), 'FL')
        self.assertEqual(
            VD._tch_frequency_field('по замеру', 'Saunders(FL)'), 'FL')
        self.assertEqual(
            VD._tch_frequency_field('по замеру', 'Physical'), 'FL')

    def test_tch_type_overrides_load_type(self):
        # TCHType главнее типа измерения (как в PM.cpp)
        self.assertEqual(
            VD._tch_frequency_field('Fs(Fr)', 'EqReact'), 'F')
        self.assertEqual(
            VD._tch_frequency_field('FL', 'Series'), 'FL')
        self.assertEqual(
            VD._tch_frequency_field('FL0', 'Saunders(FR)'), 'FL')

    def test_empty_and_unknown(self):
        # пустые/неизвестные значения -> дефолт Series -> F
        self.assertEqual(VD._tch_frequency_field('', ''), 'F')
        self.assertEqual(VD._tch_frequency_field(None, None), 'F')
        self.assertEqual(VD._tch_frequency_field('по замеру', '0'), 'F')
        # неизвестный LoadType трактуется как не-Series (else в PM.cpp)
        self.assertEqual(
            VD._tch_frequency_field('по замеру', 'Saunders(FL)'), 'FL')
        self.assertEqual(
            VD._tch_frequency_field('', 'EqReact'), 'FL')


class TestSameFrequencyDomain(unittest.TestCase):

    def test_same_scale(self):
        self.assertTrue(
            VD._same_frequency_domain(10_000_000.0, 10_000_020.0))

    def test_different_scale(self):
        # Fn в ppm против частоты в Гц
        self.assertFalse(VD._same_frequency_domain(10_000_000.0, 50.0))
        self.assertFalse(VD._same_frequency_domain(50.0, 10_000_000.0))

    def test_none_and_zero(self):
        self.assertFalse(VD._same_frequency_domain(None, 5.0))
        self.assertFalse(VD._same_frequency_domain(5.0, None))
        self.assertTrue(VD._same_frequency_domain(0.0, 0.0))


# ----------------------------------------------------------------------------
# Тесты выбора базового номинала (приоритет Fn из psidatatemp)
# ----------------------------------------------------------------------------
def _temp_df(rows):
    return pd.DataFrame([
        {'Temp': t, 'F': f, 'FL': fl, 'Fn': fn}
        for (t, f, fl, fn) in rows
    ])


class TestSelectBaseNominal(unittest.TestCase):

    def test_fn_from_psidatatemp_tnastr_first(self):
        # приоритет 1: Fn из psidatatemp в точке Tnastr
        tg = _temp_df([
            (-40, 9_999_990.0, 10_003_990.0, 10_004_000.0),
            (25,  10_000_000.0, 10_004_000.0, 10_004_000.0),
            (85,  10_000_020.0, 10_004_020.0, 10_004_000.0),
        ])
        base_row = {'Fn': 10_004_555.0, 'F': 10_000_000.0}
        got = VD._select_base_nominal(base_row, tg, 'FL', 25.0)
        self.assertEqual(got, 10_004_000.0)

    def test_fn_from_any_temp_row_without_tnastr(self):
        # приоритет 2: Fn из любой точки, если Tnastr нет
        tg = _temp_df([
            (-40, 9_999_990.0, 10_003_990.0, 10_004_000.0),
            (85,  10_000_020.0, 10_004_020.0, 10_004_000.0),
        ])
        got = VD._select_base_nominal({'Fn': 1.0}, tg, 'F', 25.0)
        self.assertEqual(got, 10_004_000.0)

    def test_tch_field_at_tnastr_when_no_fn(self):
        # приоритет 3: Series -> F@Tnastr; EqReact -> FL@Tnastr (PM.cpp)
        tg = _temp_df([
            (25,  10_000_000.0, 10_004_000.0, None),
            (85,  10_000_020.0, 10_004_020.0, None),
        ])
        self.assertEqual(
            VD._select_base_nominal({}, tg, 'F', 25.0), 10_000_000.0)
        self.assertEqual(
            VD._select_base_nominal({}, tg, 'FL', 25.0), 10_004_000.0)

    def test_psidata_fallbacks(self):
        # приоритет 4-5: Fn из psidata, затем поле ТЧХ из psidata
        self.assertEqual(
            VD._select_base_nominal({'Fn': 5.0}, None, 'F', 25.0), 5.0)
        self.assertEqual(
            VD._select_base_nominal({'FL': 7.0}, None, 'FL', 25.0), 7.0)
        self.assertIsNone(
            VD._select_base_nominal({}, None, 'F', 25.0))


# ----------------------------------------------------------------------------
# Тесты пересчёта производных: отклонения от номинала (PM.cpp)
# ----------------------------------------------------------------------------
class TestRecomputeDerived(unittest.TestCase):

    SERIES_TEMPS = [
        {'Temp': -40, 'F': 9_999_990.0, 'FL': 10_003_990.0},
        {'Temp': 25,  'F': 10_000_000.0, 'FL': 10_004_000.0},
        {'Temp': 85,  'F': 10_000_020.0, 'FL': 10_004_020.0},
    ]

    def test_series_deviations_from_nominal(self):
        row = {'F': 10_000_000.0, 'Fn': 10_000_000.0}
        out = {}
        VD._recompute_derived_from_temps(
            out, self.SERIES_TEMPS, row, {}, None, 25.0,
            tch_field='F', new_nom=10_000_000.0)
        # отклонения F от номинала: -10, 0, +20
        self.assertAlmostEqual(out['Fmax'], 20.0)
        self.assertAlmostEqual(out['Fmin'], -10.0)
        self.assertAlmostEqual(out['Fptp'], 30.0)
        self.assertAlmostEqual(out['Fptp_2'], 15.0)
        self.assertAlmostEqual(out['Fmaxm'], 20.0)   # |+20| > |-10|

    def test_eqreact_deviations_from_fl(self):
        # EqReact: отклонения считаются по FL, а не по F (PM.cpp)
        row = {'F': 10_000_000.0, 'Fn': 10_004_000.0}
        out = {}
        VD._recompute_derived_from_temps(
            out, self.SERIES_TEMPS, row, {}, None, 25.0,
            tch_field='FL', new_nom=10_004_000.0)
        # отклонения FL от номинала: -10, 0, +20
        self.assertAlmostEqual(out['Fmax'], 20.0)
        self.assertAlmostEqual(out['Fmin'], -10.0)
        self.assertAlmostEqual(out['Fptp'], 30.0)
        self.assertAlmostEqual(out['Fmaxm'], 20.0)

    def test_fmaxm_negative_when_min_deviation_dominates(self):
        temps = [
            {'Temp': -60, 'F': 9_999_960.0},
            {'Temp': 25,  'F': 10_000_000.0},
            {'Temp': 85,  'F': 10_000_005.0},
        ]
        out = {}
        VD._recompute_derived_from_temps(
            out, temps, {'F': 10_000_000.0}, {}, None, 25.0,
            tch_field='F', new_nom=10_000_000.0)
        # |−40| > |+5| -> Fmaxm = Fmin (как fabs-правило PM.cpp)
        self.assertAlmostEqual(out['Fmax'], 5.0)
        self.assertAlmostEqual(out['Fmin'], -40.0)
        self.assertAlmostEqual(out['Fmaxm'], -40.0)

    def test_fl_missing_falls_back_to_f(self):
        temps = [
            {'Temp': -40, 'F': 9_999_990.0, 'FL': None},
            {'Temp': 25,  'F': 10_000_000.0, 'FL': None},
            {'Temp': 85,  'F': 10_000_020.0, 'FL': None},
        ]
        out = {}
        VD._recompute_derived_from_temps(
            out, temps, {'F': 10_000_000.0}, {}, None, 25.0,
            tch_field='FL', new_nom=10_000_000.0)
        self.assertAlmostEqual(out['Fmax'], 20.0)
        self.assertAlmostEqual(out['Fmin'], -10.0)

    def test_nominal_in_foreign_scale_not_used_as_ref(self):
        # Fn записан в ppm (50) — не должен стать центром для частот в Гц
        out = {}
        VD._recompute_derived_from_temps(
            out, self.SERIES_TEMPS, {'F': 10_000_000.0}, {}, None, 25.0,
            tch_field='F', new_nom=50.0)
        # центр — значение F в точке настройки (PM.cpp), а не 50 ppm
        self.assertAlmostEqual(out['Fmax'], 20.0)
        self.assertAlmostEqual(out['Fmin'], -10.0)


# ----------------------------------------------------------------------------
# Интеграционные тесты: generate_virtual_data с заменёнными загрузчиками
# ----------------------------------------------------------------------------
def _make_spec(load_type, tch_type='по замеру'):
    return pd.Series({
        'NameR': 'RK179', 'Name': 'SPC1', 'Tnastr': 25.0,
        'LoadType': load_type, 'TCHType': tch_type,
        'F': 'True', 'R': 'True', 'Fmin': None, 'Fmax': None,
        'Rmin': None, 'Rmax': None,
    })


def _make_base_psidata(fn=10_004_000.0):
    return pd.DataFrame([{
        'Measure_ID': 7, 'MSK': 'M1', 'File_ID': '', 'Spc': 'SPC1',
        'N': '1', 'F': 10_000_000.0, 'R': 100.0, 'Fn': fn,
        'Status': 'Годен', 'Status2': 'Good', 'Virtual_Data': 0,
    }])


def _make_base_temp(fn=10_004_000.0):
    """fn — номинал в psidatatemp: для Series ~ F@Tnastr,
    для EqReact/FL ~ FL@Tnastr (как пишут PM/Main.cpp)."""
    return pd.DataFrame([
        {'Measure_ID': 7, 'MSK': 'M1', 'N': '1', 'Temp': -40,
         'F': 9_999_990.0, 'FL': 10_003_990.0, 'Fn': fn,
         'R': 100.0, 'Rb': 100.0, 'C0': 3.0, 'Cq': 0.02, 'Q': 1000.0,
         'L': 0.01},
        {'Measure_ID': 7, 'MSK': 'M1', 'N': '1', 'Temp': 25,
         'F': 10_000_000.0, 'FL': 10_004_000.0, 'Fn': fn,
         'R': 100.0, 'Rb': 100.0, 'C0': 3.0, 'Cq': 0.02, 'Q': 1000.0,
         'L': 0.01},
        {'Measure_ID': 7, 'MSK': 'M1', 'N': '1', 'Temp': 85,
         'F': 10_000_020.0, 'FL': 10_004_020.0, 'Fn': fn,
         'R': 100.0, 'Rb': 100.0, 'C0': 3.0, 'Cq': 0.02, 'Q': 1000.0,
         'L': 0.01},
    ])


class TestGenerateVirtualNominal(unittest.TestCase):
    """Сквозная проверка присвоения Fn в generate_virtual_data."""

    def _run(self, load_type, tch_type='по замеру',
             temp_fn=10_004_000.0, psi_fn=10_004_000.0):
        saved = {
            'load_base_psidata': VD.load_base_psidata,
            'load_base_temp': VD.load_base_temp,
            'load_spec': VD.load_spec,
            '_param_table': VD._param_table,
            '_field_map': VD._field_map,
        }
        try:
            VD.load_base_psidata = lambda mid: _make_base_psidata(psi_fn)
            VD.load_base_temp = lambda mid: _make_base_temp(temp_fn)
            VD.load_spec = lambda spc: _make_spec(load_type, tch_type)
            VD._param_table = lambda: pd.DataFrame([
                {'ID': 1, 'Use': 'F', 'Parameter_Name': 'F',
                 'Min': 'Fmin', 'Max': 'Fmax'},
                {'ID': 2, 'Use': 'R', 'Parameter_Name': 'R',
                 'Min': 'Rmin', 'Max': 'Rmax'},
            ])
            VD._field_map = lambda: {'F': 'F', 'R': 'R'}
            return VD.generate_virtual_data(
                7, 'VIRT_TEST', settings=NO_VARIANCE_SETTINGS)
        finally:
            for k, v in saved.items():
                setattr(VD, k, v)

    def test_eqreact_nominal_from_fl(self):
        res = self._run('EqReact')
        self.assertIsNotNone(res)
        row = res['psidata_rows'][0]
        # Fn = номинал от FL (Fn из psidatatemp), а не F (10 000 000)
        self.assertAlmostEqual(row['Fn'], 10_004_000.0)
        # Fmax/Fmin — отклонения FL от номинала: -10, 0, +20
        self.assertAlmostEqual(row['Fmax'], 20.0)
        self.assertAlmostEqual(row['Fmin'], -10.0)
        self.assertAlmostEqual(row['Fptp'], 30.0)
        self.assertAlmostEqual(row['Fmaxm'], 20.0)
        # все temp-точки несут новый номинал
        for t in res['temp_rows']:
            self.assertAlmostEqual(t['Fn'], 10_004_000.0)
        # точка настройки: FL приравнена к номиналу (PM.cpp)
        t25 = [t for t in res['temp_rows'] if abs(t['Temp'] - 25) < 0.1][0]
        self.assertAlmostEqual(t25['FL'], 10_004_000.0)

    def test_series_nominal_from_f(self):
        # для Series-замера Fn в таблице — частотного домена (F@Tnastr)
        res = self._run('Series', temp_fn=10_000_000.0,
                        psi_fn=10_000_005.0)
        self.assertIsNotNone(res)
        row = res['psidata_rows'][0]
        # Fn = номинал от F в точке Tnastr (Fn из psidatatemp)
        self.assertAlmostEqual(row['Fn'], 10_000_000.0)
        # Series: отклонения считаются по F: -10, 0, +20
        self.assertAlmostEqual(row['Fmax'], 20.0)
        self.assertAlmostEqual(row['Fmin'], -10.0)
        # точка настройки: F приравнена к номиналу
        t25 = [t for t in res['temp_rows'] if abs(t['Temp'] - 25) < 0.1][0]
        self.assertAlmostEqual(t25['F'], 10_000_000.0)

    def test_series_without_fn_in_temp_uses_psidata_fn(self):
        # в psidatatemp нет Fn — номинал берётся из psidata.Fn (stored-номинал
        # прибора: FT/Fmax/Fmin в приборе считаются относительно него)
        base_temp = _make_base_temp(10_000_000.0)
        base_temp = base_temp.drop(columns=['Fn'])

        saved = (VD.load_base_psidata, VD.load_base_temp,
                 VD.load_spec, VD._param_table, VD._field_map)
        try:
            VD.load_base_psidata = lambda mid: _make_base_psidata(10_000_005.0)
            VD.load_base_temp = lambda mid: base_temp
            VD.load_spec = lambda spc: _make_spec('Series')
            VD._param_table = lambda: pd.DataFrame([
                {'ID': 1, 'Use': 'F', 'Parameter_Name': 'F',
                 'Min': 'Fmin', 'Max': 'Fmax'},
            ])
            VD._field_map = lambda: {'F': 'F'}
            res = VD.generate_virtual_data(
                7, 'VIRT_TEST2', settings=NO_VARIANCE_SETTINGS)
        finally:
            (VD.load_base_psidata, VD.load_base_temp, VD.load_spec,
             VD._param_table, VD._field_map) = saved

        row = res['psidata_rows'][0]
        # номинал = Fn из psidata (10 000 005); отклонения F(T) — от него:
        # F: -15/-5/+15 -> Fmax=15, Fmin=-15
        self.assertAlmostEqual(row['Fn'], 10_000_005.0)
        self.assertAlmostEqual(row['Fmax'], 15.0)
        self.assertAlmostEqual(row['Fmin'], -15.0)

    def test_tch_type_fl_overrides_series_load(self):
        # TCHType='FL' главнее LoadType='Series' -> номинал от FL
        res = self._run('Series', tch_type='FL')
        row = res['psidata_rows'][0]
        # Fn из psidatatemp (10 004 000), отклонения по FL
        self.assertAlmostEqual(row['Fn'], 10_004_000.0)
        self.assertAlmostEqual(row['Fmax'], 20.0)
        self.assertAlmostEqual(row['Fmin'], -10.0)


# ----------------------------------------------------------------------------
# Тесты пересчёта FT/Ft1..Ft4 по PM.cpp: FT = FF при Temp == FTxt
# ----------------------------------------------------------------------------
class TestRecomputeFT(unittest.TestCase):
    """FT/Ft* — отклонение поля ТЧХ (F/FL по типу измерения) от номинала
    в заданной спецификацией точке температуры (PM.cpp, строки с FTxt)."""

    TEMPS = [
        {'Temp': -60, 'F': 9_999_960.0, 'FL': 10_003_960.0},
        {'Temp': 25,  'F': 10_000_000.0, 'FL': 10_004_000.0},
        {'Temp': 85,  'F': 10_000_020.0, 'FL': 10_004_020.0},
    ]

    def test_physical_ft_from_fl_deviation(self):
        # Physical: поле ТЧХ — FL; FT = FL(FTxt) - номинал
        out = {}
        VD._recompute_derived_from_temps(
            out, self.TEMPS, {'F': 10_000_000.0}, {}, None, 25.0,
            tch_field='FL', new_nom=10_004_000.0,
            ft_temps={'FT': 85.0, 'Ft1': -60.0})
        # FL(85) - nom = 10 004 020 - 10 004 000 = +20
        self.assertAlmostEqual(out['FT'], 20.0)
        # FL(-60) - nom = -40
        self.assertAlmostEqual(out['Ft1'], -40.0)

    def test_physical_ft_at_tnastr_is_zero(self):
        # точка настройки приравнена номиналу -> FT при FTxt==Tnastr равен 0
        out = {}
        VD._recompute_derived_from_temps(
            out, self.TEMPS, {'F': 10_000_000.0}, {}, None, 25.0,
            tch_field='FL', new_nom=10_004_000.0,
            ft_temps={'FT': 25.0})
        self.assertAlmostEqual(out['FT'], 0.0)

    def test_series_ft_from_f_deviation(self):
        # Series: поле ТЧХ — F; FT = F(FTxt) - номинал
        out = {}
        VD._recompute_derived_from_temps(
            out, self.TEMPS, {'F': 10_000_000.0}, {}, None, 25.0,
            tch_field='F', new_nom=10_000_000.0,
            ft_temps={'FT': -60.0})
        # F(-60) - nom = 9 999 960 - 10 000 000 = -40
        self.assertAlmostEqual(out['FT'], -40.0)

    def test_ft_not_scaled_by_f_ratio_in_physical(self):
        # регресс: мусорное базовое FT не переносится масштабом по F,
        # а заменяется пересчётом по полю ТЧХ (FL в режиме Physical)
        base_row = {'F': 10_000_000.0, 'FT': 999.0}
        out = {}
        VD._recompute_derived_from_temps(
            out, self.TEMPS, base_row, {}, 10_000_010.0, 25.0,
            tch_field='FL', new_nom=10_004_000.0,
            ft_temps={'FT': 85.0})
        self.assertAlmostEqual(out['FT'], 20.0)

    def test_ft_fallback_scaling_when_no_point(self):
        # температуры FTxt нет среди точек -> прежнее поведение:
        # базовое значение масштабируется коэффициентом F
        base_row = {'F': 10_000_000.0, 'FT': 5.0}
        out = {}
        VD._recompute_derived_from_temps(
            out, self.TEMPS, base_row, {}, 10_000_010.0, 25.0,
            tch_field='F', new_nom=10_000_010.0,
            ft_temps={'FT': 125.0})
        self.assertAlmostEqual(
            out['FT'], 5.0 * (10_000_010.0 / 10_000_000.0))

    def test_no_ft_temps_keeps_old_behavior(self):
        # ft_temps не передан -> только масштабирование (совместимость)
        base_row = {'F': 10_000_000.0, 'FT': 7.0, 'Ft1': 3.0}
        out = {}
        VD._recompute_derived_from_temps(
            out, self.TEMPS, base_row, {}, 10_000_010.0, 25.0,
            tch_field='F', new_nom=10_000_010.0)
        self.assertAlmostEqual(
            out['FT'], 7.0 * (10_000_010.0 / 10_000_000.0))
        self.assertAlmostEqual(
            out['Ft1'], 3.0 * (10_000_010.0 / 10_000_000.0))

    def test_ft_temp_match_tolerance(self):
        # допуск сопоставления температуры — 0.1 C (как для Tnastr)
        out = {}
        VD._recompute_derived_from_temps(
            out, self.TEMPS, {'F': 10_000_000.0}, {}, None, 25.0,
            tch_field='F', new_nom=10_000_000.0,
            ft_temps={'FT': 84.95})
        self.assertAlmostEqual(out['FT'], 20.0)


class TestGenerateVirtualFT(unittest.TestCase):
    """Сквозная проверка FT в generate_virtual_data (режим Physical)."""

    def _run_physical(self, ft_xt=85.0, ft1_t=None, base_ft=777.0):
        def _spec(spc):
            s = _make_spec('Physical')
            s['FTxt'] = ft_xt
            if ft1_t is not None:
                s['Ft1t'] = ft1_t
            return s

        def _psidata(mid):
            df = _make_base_psidata(10_004_000.0)
            df['FT'] = base_ft           # мусорное/старое значение
            df['Ft1'] = 555.0
            return df

        saved = {
            'load_base_psidata': VD.load_base_psidata,
            'load_base_temp': VD.load_base_temp,
            'load_spec': VD.load_spec,
            '_param_table': VD._param_table,
            '_field_map': VD._field_map,
        }
        try:
            VD.load_base_psidata = _psidata
            VD.load_base_temp = lambda mid: _make_base_temp(10_004_000.0)
            VD.load_spec = _spec
            VD._param_table = lambda: pd.DataFrame([
                {'ID': 1, 'Use': 'F', 'Parameter_Name': 'F',
                 'Min': 'Fmin', 'Max': 'Fmax'},
                {'ID': 2, 'Use': 'R', 'Parameter_Name': 'R',
                 'Min': 'Rmin', 'Max': 'Rmax'},
            ])
            VD._field_map = lambda: {'F': 'F', 'R': 'R'}
            return VD.generate_virtual_data(
                7, 'VIRT_FT', settings=NO_VARIANCE_SETTINGS)
        finally:
            for k, v in saved.items():
                setattr(VD, k, v)

    def test_physical_ft_recomputed_from_fl(self):
        # Physical: FT = отклонение FL(85) от номинала = +20,
        # а не базовый FT (777) и не масштаб по F
        res = self._run_physical()
        self.assertIsNotNone(res)
        row = res['psidata_rows'][0]
        self.assertAlmostEqual(row['FT'], 20.0)
        # Fmax/Fmin — тоже отклонения FL (как в предыдущем фиксе):
        # FL: -10 (-40C), 0 (25C), +20 (85C)
        self.assertAlmostEqual(row['Fmax'], 20.0)
        self.assertAlmostEqual(row['Fmin'], -10.0)

    def test_physical_ft_at_tnastr(self):
        # FTxt = Tnastr -> точка настройки приравнена номиналу -> FT = 0
        res = self._run_physical(ft_xt=25.0)
        row = res['psidata_rows'][0]
        self.assertAlmostEqual(row['FT'], 0.0)

    def test_physical_ft1_from_own_temperature(self):
        # Ft1 считается по своей температуре Ft1t, а не по FTxt
        res = self._run_physical(ft_xt=85.0, ft1_t=-40.0)
        row = res['psidata_rows'][0]
        self.assertAlmostEqual(row['FT'], 20.0)
        # FL(-40) - номинал = 10 003 990 - 10 004 000 = -10
        self.assertAlmostEqual(row['Ft1'], -10.0)


# ----------------------------------------------------------------------------
# Physical: точные значения FT/Fmax/Fmin относительно psidata.Fn,
# когда в psidatatemp нет Fn (реальный кейс: замер 281672, Physical,
# FL в ppm, Fn только в psidata; прибор считает FT = FL(FTxt) - Fn).
# ----------------------------------------------------------------------------
class TestPhysicalFTFromPsidataFn(unittest.TestCase):

    def _run_physical_ppm(self, fl_values=None):
        temps = [-50, 25, 70]
        if fl_values is None:
            fl_values = [-39.409, 8.749, 27.501]
        f_values = [-292.884, -248.909, -232.675]
        base_temp = pd.DataFrame([
            {'Measure_ID': 7, 'MSK': 'M1', 'N': '1', 'Temp': t,
             'F': fv, 'FL': flv, 'R': 2.0, 'Rb': 2.0,
             'C0': 4.183, 'Cq': 17.3341, 'Q': 85.94, 'L': 0.002}
            for t, fv, flv in zip(temps, f_values, fl_values)
        ])
        base_psi = pd.DataFrame([{
            'Measure_ID': 7, 'MSK': 'M1', 'File_ID': '', 'Spc': 'SPC1',
            'N': '1', 'F': 14.84, 'R': 2.022, 'Fn': 8.77258,
            'Fmax': 18.73, 'Fmin': -48.18, 'Fptp': 66.91, 'FT': -48.182,
            'Status': 'Годен', 'Status2': 'Good', 'Virtual_Data': 0,
        }])
        spec = pd.Series({
            'NameR': 'RK386', 'Name': 'SPC1', 'Tnastr': 25.0,
            'LoadType': 'Physical', 'TCHType': 'по замеру',
            'FTxt': -50.0,
            'F': 'True', 'R': 'True',
            'Fmin': None, 'Fmax': None, 'Rmin': None, 'Rmax': None,
        })

        saved = {
            'load_base_psidata': VD.load_base_psidata,
            'load_base_temp': VD.load_base_temp,
            'load_spec': VD.load_spec,
            '_param_table': VD._param_table,
            '_field_map': VD._field_map,
        }
        try:
            VD.load_base_psidata = lambda mid: base_psi
            VD.load_base_temp = lambda mid: base_temp
            VD.load_spec = lambda spc: spec
            VD._param_table = lambda: pd.DataFrame([
                {'ID': 1, 'Use': 'F', 'Parameter_Name': 'F',
                 'Min': 'Fmin', 'Max': 'Fmax'},
                {'ID': 2, 'Use': 'R', 'Parameter_Name': 'R',
                 'Min': 'Rmin', 'Max': 'Rmax'},
            ])
            VD._field_map = lambda: {'F': 'F', 'R': 'R'}
            return VD.generate_virtual_data(
                7, 'VIRT_PPM', settings=NO_VARIANCE_SETTINGS)
        finally:
            for k, v in saved.items():
                setattr(VD, k, v)

    def test_ft_fmax_fmin_exact_from_psidata_fn(self):
        # FL в ppm, Fn только в psidata: FT = FL(-50) - Fn = -48.18158
        res = self._run_physical_ppm()
        self.assertIsNotNone(res)
        row = res['psidata_rows'][0]
        self.assertAlmostEqual(row['Fn'], 8.77258, places=5)
        self.assertAlmostEqual(row['FT'], -48.18158, places=4)
        self.assertAlmostEqual(row['Fmax'], 18.72842, places=4)
        self.assertAlmostEqual(row['Fmin'], -48.18158, places=4)
        # Ft1 (точка по умолчанию = Tnastr): FL(25) - Fn = -0.02358
        self.assertAlmostEqual(row['Ft1'], -0.02358, places=4)

    def test_scale_mismatch_falls_back_to_scaling(self):
        # FL в psidatatemp в другой шкале (абсолютные Гц вместо ppm):
        # пересчитанные отклонения грубо расходятся с базовыми ->
        # откат к масштабированию базовых значений (без мусора в протоколе)
        fl_hz = [28_516_876.6, 28_518_249.5, 28_518_784.2]
        res = self._run_physical_ppm(fl_values=fl_hz)
        self.assertIsNotNone(res)
        row = res['psidata_rows'][0]
        self.assertAlmostEqual(row['FT'], -48.182, places=3)
        self.assertAlmostEqual(row['Fmax'], 18.73, places=3)
        self.assertAlmostEqual(row['Fmin'], -48.18, places=3)
        self.assertAlmostEqual(row['Fptp'], 66.91, places=3)


# ----------------------------------------------------------------------------
# Шкала колонки F в psidatatemp: точка T=Tnastr должна лежать на кривой
# (реальный кейс из psidatatemp.xlsx: у виртуального замера 284700 все
# точки отмасштабированы x1.008, а при T=25 было +14.96 (psidata.F в МГц)
# вместо -250.9 ppm — «нормальна только точка измерения параметров»).
# ----------------------------------------------------------------------------
class TestTempCurveFScaleAtTnastr(unittest.TestCase):
    """F в точке настройки пишется из psidata.F только при совпадении
    шкалы с кривой psidatatemp (Series); при Physical/EqReact шкалы
    разные (МГц против ppm) — точка масштабируется общей F_ratio."""

    def _run(self, load_type, spec_ftxt=None):
        # кривая psidatatemp в ppm (замер 281672, позиция A1), F@25=-248.909
        temps = [-50, 25, 70]
        f_values = [-292.884, -248.909, -232.675]
        fl_values = [-39.409, 8.749, 27.501]
        base_temp = pd.DataFrame([
            {'Measure_ID': 7, 'MSK': 'M1', 'N': '1', 'Temp': t,
             'F': fv, 'FL': flv, 'R': 2.0, 'Rb': 2.0,
             'C0': 4.183, 'Cq': 17.3341, 'Q': 85.94, 'L': 0.002}
            for t, fv, flv in zip(temps, f_values, fl_values)
        ])
        base_psi = pd.DataFrame([{
            'Measure_ID': 7, 'MSK': 'M1', 'File_ID': '', 'Spc': 'SPC1',
            'N': '1', 'F': 14.84, 'R': 2.022, 'Fn': 8.77258,
            'Status': 'Годен', 'Status2': 'Good', 'Virtual_Data': 0,
        }])
        spec = pd.Series({
            'NameR': 'RK386', 'Name': 'SPC1', 'Tnastr': 25.0,
            'LoadType': load_type, 'TCHType': 'по замеру',
            'FTxt': spec_ftxt,
            'F': 'True', 'R': 'True',
            'Fmin': None, 'Fmax': None, 'Rmin': None, 'Rmax': None,
        })

        saved = {
            'load_base_psidata': VD.load_base_psidata,
            'load_base_temp': VD.load_base_temp,
            'load_spec': VD.load_spec,
            '_param_table': VD._param_table,
            '_field_map': VD._field_map,
        }
        try:
            VD.load_base_psidata = lambda mid: base_psi
            VD.load_base_temp = lambda mid: base_temp
            VD.load_spec = lambda spc: spec
            VD._param_table = lambda: pd.DataFrame([
                {'ID': 1, 'Use': 'F', 'Parameter_Name': 'F',
                 'Min': 'Fmin', 'Max': 'Fmax'},
                {'ID': 2, 'Use': 'R', 'Parameter_Name': 'R',
                 'Min': 'Rmin', 'Max': 'Rmax'},
            ])
            VD._field_map = lambda: {'F': 'F', 'R': 'R'}
            return VD.generate_virtual_data(
                7, 'VIRT_FSCALE', settings=NO_VARIANCE_SETTINGS)
        finally:
            for k, v in saved.items():
                setattr(VD, k, v)

    def _t25(self, res):
        return [t for t in res['temp_rows']
                if abs(t['Temp'] - 25.0) < 0.1][0]

    def test_physical_f_at_tnastr_on_curve(self):
        # Physical без вариации: вся кривая F переносится как есть,
        # точка 25C лежит на кривой (-248.909), а не 14.84 (psidata.F)
        res = self._run('Physical', spec_ftxt=-50.0)
        self.assertIsNotNone(res)
        t25 = self._t25(res)
        self.assertAlmostEqual(t25['F'], -248.909, places=3)
        # кривая монотонна и без скачков между соседними точками
        fs = {t['Temp']: t['F'] for t in res['temp_rows']}
        self.assertGreater(fs[25.0], fs[-50.0])    # рост с температурой
        self.assertLess(fs[25.0] - fs[-50.0], 50.0)  # шаг ~44, не ~265

    def test_physical_f_curve_scaled_with_ratio(self):
        # Physical с вариацией (0.8% как у замера 284700): точка Tnastr
        # масштабируется той же F_ratio, что и остальные точки кривой,
        # а не подстановкой psidata.F из другой шкалы
        import random

        temps = [-50, 25, 70]
        f_values = [-292.884, -248.909, -232.675]
        fl_values = [-39.409, 8.749, 27.501]
        base_temp = pd.DataFrame([
            {'Measure_ID': 7, 'MSK': 'M1', 'N': '1', 'Temp': t,
             'F': fv, 'FL': flv, 'R': 2.0, 'Rb': 2.0,
             'C0': 4.183, 'Cq': 17.3341, 'Q': 85.94, 'L': 0.002}
            for t, fv, flv in zip(temps, f_values, fl_values)
        ])
        base_psi = pd.DataFrame([{
            'Measure_ID': 7, 'MSK': 'M1', 'File_ID': '', 'Spc': 'SPC1',
            'N': '1', 'F': 14.84, 'R': 2.022, 'Fn': 8.77258,
            'Status': 'Годен', 'Status2': 'Good', 'Virtual_Data': 0,
        }])
        spec = pd.Series({
            'NameR': 'RK386', 'Name': 'SPC1', 'Tnastr': 25.0,
            'LoadType': 'Physical', 'TCHType': 'по замеру',
            'FTxt': -50.0,
            'F': 'True', 'R': 'True',
            'Fmin': None, 'Fmax': None, 'Rmin': None, 'Rmax': None,
        })
        settings = {
            'variance': {
                'preserve_status': False,
                'max_delta_percent': 0.8,
                'max_delta_absolute': 0.0,
                'use_absolute': False,
                'max_attempts': 1,
            },
            'nn': {'mlp_enabled': False, 'autoenc_enabled': False},
        }

        saved = {
            'load_base_psidata': VD.load_base_psidata,
            'load_base_temp': VD.load_base_temp,
            'load_spec': VD.load_spec,
            '_param_table': VD._param_table,
            '_field_map': VD._field_map,
        }
        try:
            VD.load_base_psidata = lambda mid: base_psi
            VD.load_base_temp = lambda mid: base_temp
            VD.load_spec = lambda spc: spec
            VD._param_table = lambda: pd.DataFrame([
                {'ID': 1, 'Use': 'F', 'Parameter_Name': 'F',
                 'Min': 'Fmin', 'Max': 'Fmax'},
                {'ID': 2, 'Use': 'R', 'Parameter_Name': 'R',
                 'Min': 'Rmin', 'Max': 'Rmax'},
            ])
            VD._field_map = lambda: {'F': 'F', 'R': 'R'}
            random.seed(42)
            res = VD.generate_virtual_data(
                7, 'VIRT_FSCALE_VAR', settings=settings)
        finally:
            for k, v in saved.items():
                setattr(VD, k, v)

        self.assertIsNotNone(res)
        # F_ratio из точки -50 (где подстановки нет): F(-50)/базовое
        f_m50 = [t for t in res['temp_rows']
                 if abs(t['Temp'] + 50.0) < 0.1][0]['F']
        ratio = f_m50 / -292.884
        self.assertGreater(ratio, 0.99)
        self.assertLess(ratio, 1.01)
        # точка Tnastr масштабирована тем же ratio (в ppm-шкале кривой)
        t25 = self._t25(res)
        self.assertAlmostEqual(t25['F'], -248.909 * ratio, places=3)
        # а не psidata.F * ratio (~+15, чужая шкала)
        self.assertLess(t25['F'], 0.0)

    def test_series_f_at_tnastr_keeps_substitution(self):
        # Series: psidata.F и кривая psidatatemp.F в одной шкале (Гц) —
        # подстановка new_F в точке Tnastr сохраняется
        temps = [-40, 25, 85]
        base_temp = pd.DataFrame([
            {'Measure_ID': 7, 'MSK': 'M1', 'N': '1', 'Temp': t,
             'F': fv, 'FL': fv + 4_000.0, 'R': 100.0, 'Rb': 100.0,
             'C0': 3.0, 'Cq': 0.02, 'Q': 1000.0, 'L': 0.01}
            for t, fv in zip(temps, (9_999_990.0, 10_000_000.0,
                                     10_000_020.0))
        ])
        base_psi = pd.DataFrame([{
            'Measure_ID': 7, 'MSK': 'M1', 'File_ID': '', 'Spc': 'SPC1',
            'N': '1', 'F': 10_000_000.0, 'R': 100.0, 'Fn': 10_000_000.0,
            'Status': 'Годен', 'Status2': 'Good', 'Virtual_Data': 0,
        }])
        spec = pd.Series({
            'NameR': 'RK', 'Name': 'SPC1', 'Tnastr': 25.0,
            'LoadType': 'Series', 'TCHType': 'по замеру',
            'FTxt': -40.0,
            'F': 'True', 'R': 'True',
            'Fmin': None, 'Fmax': None, 'Rmin': None, 'Rmax': None,
        })
        saved = {
            'load_base_psidata': VD.load_base_psidata,
            'load_base_temp': VD.load_base_temp,
            'load_spec': VD.load_spec,
            '_param_table': VD._param_table,
            '_field_map': VD._field_map,
        }
        try:
            VD.load_base_psidata = lambda mid: base_psi
            VD.load_base_temp = lambda mid: base_temp
            VD.load_spec = lambda spc: spec
            VD._param_table = lambda: pd.DataFrame([
                {'ID': 1, 'Use': 'F', 'Parameter_Name': 'F',
                 'Min': 'Fmin', 'Max': 'Fmax'},
                {'ID': 2, 'Use': 'R', 'Parameter_Name': 'R',
                 'Min': 'Rmin', 'Max': 'Rmax'},
            ])
            VD._field_map = lambda: {'F': 'F', 'R': 'R'}
            res = VD.generate_virtual_data(
                7, 'VIRT_FSCALE_SERIES', settings=NO_VARIANCE_SETTINGS)
        finally:
            for k, v in saved.items():
                setattr(VD, k, v)

        self.assertIsNotNone(res)
        t25 = [t for t in res['temp_rows']
               if abs(t['Temp'] - 25.0) < 0.1][0]
        # одна шкала -> new_F (=10 000 000) подставляется как раньше
        self.assertAlmostEqual(t25['F'], 10_000_000.0, places=3)


# ----------------------------------------------------------------------------
# Двойной критерий выбросов: край монотонной ТЧХ не «лечится»,
# маркер 100000 и локальный прокол — лечатся.
# ----------------------------------------------------------------------------
class TestOutlierDualCriterion(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        import importlib.util
        path = os.path.join(REPO_ROOT, 'Virtual_Measure',
                            'temp_outlier_correction.py')
        spec = importlib.util.spec_from_file_location(
            'Virtual_Measure.temp_outlier_correction', path)
        mod = importlib.util.module_from_spec(spec)
        sys.modules['Virtual_Measure.temp_outlier_correction'] = mod
        spec.loader.exec_module(mod)
        cls.correct = staticmethod(mod.correct_temperature_outliers)

    def test_monotonic_edge_not_corrected(self):
        # Реальная ТЧХ (позиция A1 замера 281672): холодная точка -50
        # аномальна глобально, но плавно продолжает кривую локально —
        # заменять её нельзя (на ней стоит Fmin/FT протокола)
        temps = [-50, -40, -30, -20, -10, 0, 10, 20, 25,
                 30, 40, 50, 60, 70]
        fl = [-39.409, -30.577, -18.413, -9.625, -2.696, 1.804, 5.213,
              7.728, 8.749, 9.847, 12.282, 15.707, 20.703, 27.501]
        df = pd.DataFrame({'Temp': temps, 'FL': fl, 'F': 0.0, 'R': 2.0})
        corrected, corrs = self.correct(
            df, {'Status': 'Годен'}, [], 25.0)
        fl_corrs = [c for c in corrs if c['Param'] == 'FL']
        self.assertEqual(fl_corrs, [])
        self.assertAlmostEqual(corrected['FL'].iloc[0], -39.409)
        self.assertAlmostEqual(corrected['FL'].iloc[-1], 27.501)

    def test_marker_and_local_spike_corrected(self):
        temps = [-50, -40, -30, -20, -10, 0, 10, 20, 25,
                 30, 40, 50, 60, 70]
        fl = [-39.409, -30.577, -18.413, -9.625, -2.696, 1.804, 5.213,
              7.728, 8.749, 9.847, 12.282, 15.707, 20.703, 27.501]
        # 1) маркер 100000
        df = pd.DataFrame({'Temp': temps, 'FL': fl, 'F': 0.0, 'R': 2.0})
        df.loc[3, 'FL'] = 100000.0
        corrected, corrs = self.correct(
            df, {'Status': 'Годен'}, [], 25.0)
        self.assertTrue(any(c['Param'] == 'FL' for c in corrs))
        self.assertNotEqual(corrected['FL'].iloc[3], 100000.0)
        self.assertLess(abs(corrected['FL'].iloc[3]), 100.0)

        # 2) одиночный локальный прокол на ровной кривой
        flat = [5.0, 5.1, 5.0, 5.2, 90.0, 5.1, 5.0, 5.3]
        df2 = pd.DataFrame({'Temp': list(range(8)), 'FL': flat,
                            'F': 0.0, 'R': 2.0})
        corrected2, corrs2 = self.correct(
            df2, {'Status': 'Годен'}, [], 25.0)
        self.assertTrue(any(c['Param'] == 'FL' for c in corrs2))
        self.assertLess(abs(corrected2['FL'].iloc[4]), 10.0)


# ----------------------------------------------------------------------------
# Санкция статуса для FT/Ft1..Ft4: пересчёт от номинала не должен
# выводить годное изделие за норму спецификации (кейс РК507-98,415М-220,
# параметр 'Ft' = "Точность настройки" с нормой [-13, -7]).
# ----------------------------------------------------------------------------
PRESERVE_SETTINGS = {
    'variance': {
        'preserve_status': True,
        'max_delta_percent': 0,
        'max_delta_absolute': 0,
        'use_absolute': False,
        'max_attempts': 8,
    },
    'nn': {'mlp_enabled': False, 'autoenc_enabled': False},
}


class TestFTStatusPreserve(unittest.TestCase):
    """Если базовое значение FT/Ft* в норме, а пересчитанное от номинала
    (Fn) — вне нормы (опорные точки базы и пересчёта расходятся),
    пересчёт не принимается: берётся базовое значение с коэффициентом F."""

    TEMPS = [
        {'Temp': -40, 'F': 9_999_990.0, 'FL': 10_003_960.0},
        {'Temp': 25,  'F': 10_000_000.0, 'FL': 10_004_000.0},
        {'Temp': 87,  'F': 10_000_018.0, 'FL': 10_004_018.0},
    ]
    # Параметр 'Ft' спецификации указывает на psidata-поле 'Ft1'
    # (psidata_map_table), норма — [-13, -7]
    FT_RANGE = {'Ft': {'param': 'Ft', 'field': 'Ft1',
                       'min': -13.0, 'max': -7.0,
                       'has_min': True, 'has_max': True}}

    def test_recomputed_out_of_spec_falls_back_to_base(self):
        # пересчёт FL(87) - Fn = +18 вне нормы, база -9.4 в норме
        out = {}
        VD._recompute_derived_from_temps(
            out, self.TEMPS, {'F': 10_000_000.0, 'Ft1': -9.4},
            self.FT_RANGE, None, 25.0,
            tch_field='FL', new_nom=10_004_000.0,
            ft_temps={'Ft1': 87.0})
        self.assertAlmostEqual(out['Ft1'], -9.4)

    def test_recomputed_out_of_spec_scaled_by_f_ratio(self):
        # new_F отличается от базового -> откат к базе * F_ratio
        out = {}
        VD._recompute_derived_from_temps(
            out, self.TEMPS, {'F': 10_000_000.0, 'Ft1': -9.4},
            self.FT_RANGE, 10_000_080.0, 25.0,
            tch_field='FL', new_nom=10_004_000.0,
            ft_temps={'Ft1': 87.0})
        self.assertAlmostEqual(
            out['Ft1'], -9.4 * (10_000_080.0 / 10_000_000.0), places=6)
        self.assertTrue(-13.0 <= out['Ft1'] <= -7.0)

    def test_recomputed_in_spec_wins(self):
        # пересчёт в норме -> принимается пересчёт (PM.cpp)
        temps = list(self.TEMPS)
        temps[2] = {'Temp': 87, 'F': 10_000_018.0, 'FL': 10_003_990.9}
        out = {}
        VD._recompute_derived_from_temps(
            out, temps, {'F': 10_000_000.0, 'Ft1': -9.4},
            self.FT_RANGE, None, 25.0,
            tch_field='FL', new_nom=10_004_000.0,
            ft_temps={'Ft1': 87.0})
        self.assertAlmostEqual(out['Ft1'], -9.1)

    def test_base_out_of_spec_keeps_recompute(self):
        # мусорное/старое базовое значение (вне нормы) -> пересчёт принят
        out = {}
        VD._recompute_derived_from_temps(
            out, self.TEMPS, {'F': 10_000_000.0, 'Ft1': 999.0},
            self.FT_RANGE, None, 25.0,
            tch_field='FL', new_nom=10_004_000.0,
            ft_temps={'Ft1': 87.0})
        self.assertAlmostEqual(out['Ft1'], 18.0)

    def test_no_spec_range_keeps_recompute(self):
        # параметр Ft не проверяется спецификацией — санкции нет
        out = {}
        VD._recompute_derived_from_temps(
            out, self.TEMPS, {'F': 10_000_000.0, 'Ft1': -9.4},
            {}, None, 25.0,
            tch_field='FL', new_nom=10_004_000.0,
            ft_temps={'Ft1': 87.0})
        self.assertAlmostEqual(out['Ft1'], 18.0)

    def test_preserve_off_keeps_recompute(self):
        out = {}
        VD._recompute_derived_from_temps(
            out, self.TEMPS, {'F': 10_000_000.0, 'Ft1': -9.4},
            self.FT_RANGE, None, 25.0,
            tch_field='FL', new_nom=10_004_000.0,
            ft_temps={'Ft1': 87.0},
            settings={'variance': {'preserve_status': False}})
        self.assertAlmostEqual(out['Ft1'], 18.0)

    def test_base_value_missing_keeps_recompute(self):
        out = {}
        VD._recompute_derived_from_temps(
            out, self.TEMPS, {'F': 10_000_000.0},
            self.FT_RANGE, None, 25.0,
            tch_field='FL', new_nom=10_004_000.0,
            ft_temps={'Ft1': 87.0})
        self.assertAlmostEqual(out['Ft1'], 18.0)

    def test_range_found_by_param_name(self):
        # параметр в range_by_param задан своим именем 'Ft1'
        rng = {'Ft1': {'param': 'Ft1', 'field': 'Ft1',
                       'min': -13.0, 'max': -7.0,
                       'has_min': True, 'has_max': True}}
        out = {}
        VD._recompute_derived_from_temps(
            out, self.TEMPS, {'F': 10_000_000.0, 'Ft1': -9.4},
            rng, None, 25.0,
            tch_field='FL', new_nom=10_004_000.0,
            ft_temps={'Ft1': 87.0})
        self.assertAlmostEqual(out['Ft1'], -9.4)


class TestGenerateVirtualFTPreserve(unittest.TestCase):
    """Сквозной кейс: параметр 'Ft' (норма [-13, -7], поле Ft1), кривая
    FL, пересчёт от номинала даёт значение вне нормы — годное изделие
    должно остаться годным (сохранение статуса)."""

    def _run(self, settings):
        temps = [-40, 25, 87]
        base_temp = pd.DataFrame([
            {'Measure_ID': 7, 'MSK': 'M1', 'N': '1', 'Temp': t,
             'F': fv, 'FL': flv, 'Fn': 10_004_000.0,
             'R': 100.0, 'Rb': 100.0, 'C0': 3.0, 'Cq': 0.02,
             'Q': 1000.0, 'L': 0.01}
            for t, fv, flv in zip(
                temps,
                (9_999_990.0, 10_000_000.0, 10_000_018.0),
                (10_003_960.0, 10_004_000.0, 10_004_018.0))
        ])
        base_psi = pd.DataFrame([{
            'Measure_ID': 7, 'MSK': 'M1', 'File_ID': '', 'Spc': 'SPC1',
            'N': '1', 'F': 10_000_000.0, 'R': 100.0,
            'Fn': 10_004_000.0, 'Ft1': -9.4,
            'Status': 'Годен', 'Status2': 'Good', 'Virtual_Data': 0,
        }])
        spec = pd.Series({
            'NameR': 'RK507', 'Name': 'SPC1', 'Tnastr': 25.0,
            'LoadType': 'EqReact', 'TCHType': 'по замеру',
            'Ft1t': 87.0,
            'F': 'True', 'R': 'True', 'Ft': 'True',
            'Fmin': -13.0, 'Fmax': -7.0,
            'Rmin': None, 'Rmax': None,
        })

        saved = {
            'load_base_psidata': VD.load_base_psidata,
            'load_base_temp': VD.load_base_temp,
            'load_spec': VD.load_spec,
            '_param_table': VD._param_table,
            '_field_map': VD._field_map,
        }
        try:
            VD.load_base_psidata = lambda mid: base_psi
            VD.load_base_temp = lambda mid: base_temp
            VD.load_spec = lambda spc: spec
            VD._param_table = lambda: pd.DataFrame([
                {'ID': 1, 'Use': 'F', 'Parameter_Name': 'F',
                 'Min': None, 'Max': None},
                {'ID': 2, 'Use': 'R', 'Parameter_Name': 'R',
                 'Min': 'Rmin', 'Max': 'Rmax'},
                {'ID': 3, 'Use': 'Ft', 'Parameter_Name': 'Ft',
                 'Min': 'Fmin', 'Max': 'Fmax'},
            ])
            VD._field_map = lambda: {'F': 'F', 'R': 'R', 'Ft': 'Ft1'}
            return VD.generate_virtual_data(
                7, 'VIRT_FT_PRESERVE', settings=settings)
        finally:
            for k, v in saved.items():
                setattr(VD, k, v)

    def test_good_item_stays_good_by_ft(self):
        res = self._run(PRESERVE_SETTINGS)
        self.assertIsNotNone(res)
        row = res['psidata_rows'][0]
        # пересчёт FL(87)-Fn = +18 (вне нормы) не принят: база -9.4
        self.assertAlmostEqual(row['Ft1'], -9.4, places=6)
        # изделие осталось годным по параметру Ft и в целом
        self.assertTrue(res['spec_per_row'][0]['Ft1'])
        self.assertEqual(row['Status2'], 'Good')

    def test_recompute_without_preserve_old_behavior(self):
        res = self._run(NO_VARIANCE_SETTINGS)
        self.assertIsNotNone(res)
        row = res['psidata_rows'][0]
        # прежнее поведение (preserve_status=False): пересчёт
        # перекрывает базу -> изделие уходит в брак по Ft
        self.assertAlmostEqual(row['Ft1'], 18.0, places=6)
        self.assertEqual(row['Status2'], 'Bad')


if __name__ == '__main__':
    unittest.main()
