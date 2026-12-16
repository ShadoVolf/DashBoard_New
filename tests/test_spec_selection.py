"""
Тесты автоподбора спецификаций (варианты 1 и 2):
  - гибкий порог ppm (все кандидаты ≤ threshold, не только min);
  - score-ранжирование;
  - capacity-фильтр PHYSICAL;
  - classify_temp_match;
  - порядок итогового списка.

Чистая логика без БД — импорт функций из Analyze_Data.
"""
import os
import sys
import unittest
from pathlib import Path

import numpy as np
import pandas as pd

# Корень патча: artifacts/ рядом с Temperature_Measure-совместимой структурой
ROOT = Path(__file__).resolve().parents[1]
# Позволяем импортировать Analyze_Data как модуль: sys.path → artifacts
sys.path.insert(0, str(ROOT))

# Analyze_Data тянет Options / MEASURE_DATA — подменяем лёгкими stubs до импорта
import types

if 'Options' not in sys.modules:
    opt = types.ModuleType('Options')
    opt.get_connection_string = lambda: 'sqlite:///:memory:'
    opt.get_shared_engine = lambda *a, **k: None
    opt.is_ai_spec_enabled = lambda: False
    opt._fast = True
    opt.is_fast_spec_search_enabled = lambda: bool(getattr(opt, '_fast', True))
    opt.set_fast_spec_search = lambda v: setattr(opt, '_fast', bool(v)) or True
    opt.load_app_settings = lambda force=False: {'fast_spec_search': opt._fast}
    opt.get_app_directory = lambda: str(ROOT)
    opt.get_app_settings_path = lambda: str(ROOT / 'app_settings.json')
    sys.modules['Options'] = opt

# Лёгкие stubs внешних зависимостей Analyze_Data
if 'sqlalchemy' not in sys.modules:
    sa = types.ModuleType('sqlalchemy')
    sa.create_engine = lambda *a, **k: None
    sys.modules['sqlalchemy'] = sa

if 'tabulate' not in sys.modules:
    tab = types.ModuleType('tabulate')
    tab.tabulate = lambda *a, **k: ''
    sys.modules['tabulate'] = tab

if 'Temperature_Measure' not in sys.modules:
    pkg = types.ModuleType('Temperature_Measure')
    pkg.__path__ = []
    sys.modules['Temperature_Measure'] = pkg

if 'Temperature_Measure.measure_data_class' not in sys.modules:
    mdc = types.ModuleType('Temperature_Measure.measure_data_class')

    class MEASURE_DATA:
        measure_file = {}

    mdc.MEASURE_DATA = MEASURE_DATA
    sys.modules['Temperature_Measure.measure_data_class'] = mdc

# Analyze_Data.py лежит в Temperature_Measure/ (структура репозитория)
import importlib.util

spec = importlib.util.spec_from_file_location(
    'Analyze_Data', ROOT / 'Temperature_Measure' / 'Analyze_Data.py'
)
Analyze_Data = importlib.util.module_from_spec(spec)
sys.modules['Analyze_Data'] = Analyze_Data
spec.loader.exec_module(Analyze_Data)

compute_freq_diff_ppm = Analyze_Data.compute_freq_diff_ppm
capacity_matches = Analyze_Data.capacity_matches
score_nomenclature_candidate = Analyze_Data.score_nomenclature_candidate
score_with_temp_match = Analyze_Data.score_with_temp_match
classify_temp_match = Analyze_Data.classify_temp_match
filter_and_rank_nomenclature = Analyze_Data.filter_and_rank_nomenclature
get_ppm_threshold = Analyze_Data.get_ppm_threshold
set_ppm_threshold = Analyze_Data.set_ppm_threshold
PPM_THRESHOLD_DEFAULT = Analyze_Data.PPM_THRESHOLD_DEFAULT
SCORE_BASE = Analyze_Data.SCORE_BASE
SCORE_CAPACITY_MATCH = Analyze_Data.SCORE_CAPACITY_MATCH
SCORE_TEMP_EXACT = Analyze_Data.SCORE_TEMP_EXACT
SCORE_TEMP_SUBSET = Analyze_Data.SCORE_TEMP_SUBSET
SpecRefCache = Analyze_Data.SpecRefCache
get_spec_cache = Analyze_Data.get_spec_cache
clear_spec_cache = Analyze_Data.clear_spec_cache
get_psi_specification = Analyze_Data.get_psi_specification


def _nom_df(rows):
    """rows: list of (name, nom_id, freq_hz, cn)"""
    return pd.DataFrame([
        {'наименование': n, 'номенклатура': i, 'частота': f, 'Cn(pF)': c}
        for n, i, f, c in rows
    ])


class TestPpmHelpers(unittest.TestCase):
    def test_zero_target(self):
        self.assertEqual(compute_freq_diff_ppm(10e6, 0), float('inf'))

    def test_exact_match(self):
        self.assertAlmostEqual(compute_freq_diff_ppm(10_000_000, 10_000_000), 0.0)

    def test_100_ppm(self):
        # 10 MHz + 1 kHz = 100 ppm
        self.assertAlmostEqual(
            compute_freq_diff_ppm(10_001_000, 10_000_000), 100.0, places=6
        )


class TestCapacity(unittest.TestCase):
    def test_non_physical_always_ok(self):
        ok, reason = capacity_matches('SERIES', 0, 0)
        self.assertTrue(ok)
        self.assertIsNone(reason)
        ok, reason = capacity_matches('EQREACT', 12, 0)
        self.assertTrue(ok)

    def test_physical_fl_needs_cn(self):
        ok, reason = capacity_matches('PHYSICAL', 12.0, 0)
        self.assertFalse(ok)
        self.assertIn('Cn', reason)

        ok, reason = capacity_matches('PHYSICAL', 12.0, 8.0)
        self.assertTrue(ok)

    def test_physical_series_needs_zero_cn(self):
        ok, reason = capacity_matches('PHYSICAL', 0, 5.0)
        self.assertFalse(ok)
        ok, reason = capacity_matches('PHYSICAL', 0, 0)
        self.assertTrue(ok)


class TestScore(unittest.TestCase):
    def test_lower_ppm_higher_score(self):
        s1 = score_nomenclature_candidate(10, True)
        s2 = score_nomenclature_candidate(50, True)
        self.assertGreater(s1, s2)

    def test_capacity_bonus(self):
        with_c = score_nomenclature_candidate(10, True)
        without = score_nomenclature_candidate(10, False)
        self.assertAlmostEqual(with_c - without, SCORE_CAPACITY_MATCH)

    def test_temp_bonus(self):
        base = 900.0
        self.assertAlmostEqual(
            score_with_temp_match(base, 'exact') - base, SCORE_TEMP_EXACT
        )
        self.assertAlmostEqual(
            score_with_temp_match(base, 'subset') - base, SCORE_TEMP_SUBSET
        )
        self.assertEqual(score_with_temp_match(base, 'none'), base)


class TestTempClassify(unittest.TestCase):
    def test_exact(self):
        self.assertEqual(
            classify_temp_match([-40, 25, 85], [-40, 25, 85]), 'exact'
        )

    def test_subset(self):
        self.assertEqual(
            classify_temp_match([-40, 0, 25, 85], [-40, 25, 85]), 'subset'
        )

    def test_none(self):
        self.assertEqual(
            classify_temp_match([-40, 25], [0, 50, 100]), 'none'
        )

    def test_covered_profile_wider_than_file(self):
        """Профиль спецификации шире файла: все точки файла нормированы."""
        self.assertEqual(
            classify_temp_match([-40, -10, 0, 25, 85], [-55, -40, -10, 0, 25, 85]),
            'covered'
        )


class TestTempClassifyLogCases(unittest.TestCase):
    """Кейсы из лога этапа 2 автоподбора (файл -40..85 с шагом 5)."""

    FILE_TEMPS = [
        -40.0, -35.0, -30.0, -25.0, -20.0, -15.0, -10.0, -5.0, 0.0,
        5.0, 10.0, 15.0, 20.0, 25.0, 28.0, 30.0, 35.0, 40.0, 45.0,
        50.0, 55.0, 60.0, 65.0, 70.0, 75.0, 80.0, 85.0
    ]

    def test_rk549b_bx_profile_wider(self):
        """РК549B-...BX: профиль -55..85 шире файла -40..85 -> covered."""
        profile = [
            -55.0, -50.0, -45.0, -40.0, -35.0, -30.0, -25.0, -20.0,
            -15.0, -10.0, 0.0, 10.0, 15.0, 20.0, 25.0, 28.0, 30.0,
            35.0, 40.0, 45.0, 50.0, 55.0, 60.0, 65.0, 70.0, 75.0,
            80.0, 85.0
        ]
        self.assertEqual(
            classify_temp_match(self.FILE_TEMPS, profile), 'covered'
        )

    def test_rk386mm_c1_60_85(self):
        """РК386ММ6-С1: профиль -60..85, файл -40..85 -> covered."""
        profile = [
            -60.0, -50.0, -40.0, -30.0, -20.0, -10.0, 0.0, 10.0,
            20.0, 25.0, 30.0, 40.0, 50.0, 60.0, 70.0, 80.0, 85.0
        ]
        self.assertEqual(
            classify_temp_match(self.FILE_TEMPS, profile), 'covered'
        )

    def test_rk549b_bx1_from_log_is_now_kept(self):
        """Проверка в канале фильтра: раньше covered отсеивался как 'none'."""
        profile = [
            -55.0, -50.0, -45.0, -40.0, -35.0, -30.0, -25.0, -20.0,
            -15.0, -10.0, 0.0, 10.0, 15.0, 20.0, 25.0, 28.0, 30.0,
            35.0, 40.0, 45.0, 50.0, 55.0, 60.0, 65.0, 70.0, 75.0,
            80.0, 85.0
        ]
        match = classify_temp_match(self.FILE_TEMPS, profile)
        self.assertIn(match, ('exact', 'subset', 'covered'))

    def test_rk533_partial_rejection_stays(self):
        """РК533А-20М3-3: профиль 70..100 при файле -40..85 -> partial."""
        profile = [70.0, 75.0, 80.0, 85.0, 87.0, 90.0, 95.0, 100.0]
        self.assertEqual(
            classify_temp_match(self.FILE_TEMPS, profile), 'partial'
        )

    def test_rk547_disjoint_is_none(self):
        """РК547-20М-X: профиль 73..113, файла -40..85 -> none."""
        profile = [73.0, 83.0, 88.0, 93.0, 98.0, 103.0, 113.0]
        self.assertEqual(
            classify_temp_match(self.FILE_TEMPS, profile), 'none'
        )

    def test_tolerance_half_degree(self):
        """T0.5-спецификации: точки 0.0/0.5 и 25.0/25.5 считаются близкими."""
        self.assertEqual(
            classify_temp_match(
                [-40.0, 0.5, 25.5, 85.0], [-40.0, 0.0, 25.0, 85.0]
            ), 'exact'
        )

    def test_single_point_28c_exact(self):
        """Файл с одной точкой 28C против профиля 28C -> exact."""
        self.assertEqual(classify_temp_match([28.0], [28.0]), 'exact')

    def test_single_point_vs_wide_profile_covered(self):
        """Файл 28C против профиля -40..85 -> covered."""
        self.assertEqual(
            classify_temp_match([28.0], [-40.0, 0.0, 25.0, 28.0, 85.0]),
            'covered'
        )

    def test_subset_from_log_rk549a_kept(self):
        """РК549А-EX1: профиль -40..85 (25 точек) внутри файла (27 точек) ->
        subset, как в логе (OK [subset])."""
        profile = [
            -40.0, -35.0, -30.0, -25.0, -20.0, -15.0, -10.0, 0.0,
            10.0, 15.0, 20.0, 25.0, 28.0, 30.0, 35.0, 40.0, 45.0,
            50.0, 55.0, 60.0, 65.0, 70.0, 75.0, 80.0, 85.0
        ]
        self.assertEqual(
            classify_temp_match(self.FILE_TEMPS, profile), 'subset'
        )


class TestFilterAndRank(unittest.TestCase):
    def setUp(self):
        set_ppm_threshold(PPM_THRESHOLD_DEFAULT)

    def tearDown(self):
        set_ppm_threshold(PPM_THRESHOLD_DEFAULT)
        if 'SPEC_PPM_THRESHOLD' in os.environ:
            del os.environ['SPEC_PPM_THRESHOLD']

    def test_all_within_threshold_not_only_min(self):
        """Вариант 2: берутся ВСЕ ≤ threshold, не только с min ppm."""
        target = 10_000_000
        df = _nom_df([
            ('A-close', 'idA', 10_000_100, 0),   # 10 ppm
            ('B-mid', 'idB', 10_000_500, 0),     # 50 ppm
            ('C-far', 'idC', 10_002_000, 0),     # 200 ppm — отсев
        ])
        accepted, rejected = filter_and_rank_nomenclature(
            df, target, 'SERIES', 0, ppm_threshold=100
        )
        names = [a['наименование'] for a in accepted]
        self.assertEqual(names, ['A-close', 'B-mid'])  # score: A > B
        self.assertEqual(len(rejected), 1)
        self.assertIn('порог', rejected[0]['reason'])
        self.assertEqual(rejected[0]['наименование'], 'C-far')

    def test_ranking_order_by_score(self):
        target = 10_000_000
        df = _nom_df([
            ('worse', 'w', 10_000_800, 0),   # 80 ppm
            ('best', 'b', 10_000_050, 0),    # 5 ppm
            ('mid', 'm', 10_000_300, 0),     # 30 ppm
        ])
        accepted, _ = filter_and_rank_nomenclature(
            df, target, 'SERIES', 0, ppm_threshold=100
        )
        self.assertEqual(
            [a['наименование'] for a in accepted],
            ['best', 'mid', 'worse']
        )
        self.assertGreater(accepted[0]['score'], accepted[1]['score'])

    def test_physical_capacity_reject(self):
        target = 10_000_000
        df = _nom_df([
            ('with-cn', 'c1', 10_000_100, 8.0),   # ok for FL>0
            ('no-cn', 'c0', 10_000_050, 0.0),     # reject: FL>0 needs Cn>0
        ])
        accepted, rejected = filter_and_rank_nomenclature(
            df, target, 'PHYSICAL', fl_value=12.0, ppm_threshold=100
        )
        self.assertEqual([a['наименование'] for a in accepted], ['with-cn'])
        self.assertEqual(len(rejected), 1)
        self.assertIn('Cn', rejected[0]['reason'])
        # no-cn имел меньший ppm, но отсеян по ёмкости
        self.assertEqual(rejected[0]['наименование'], 'no-cn')

    def test_threshold_override_session(self):
        set_ppm_threshold(30)
        target = 10_000_000
        df = _nom_df([
            ('ok', 'a', 10_000_200, 0),    # 20 ppm
            ('out', 'b', 10_000_500, 0),   # 50 ppm
        ])
        accepted, rejected = filter_and_rank_nomenclature(
            df, target, 'SERIES', 0
        )
        self.assertEqual([a['наименование'] for a in accepted], ['ok'])
        self.assertEqual(rejected[0]['наименование'], 'out')

    def test_threshold_from_env(self):
        os.environ['SPEC_PPM_THRESHOLD'] = '50'
        self.assertEqual(get_ppm_threshold(), 50.0)
        target = 10_000_000
        df = _nom_df([
            ('in', 'a', 10_000_400, 0),   # 40 ppm
            ('out', 'b', 10_000_800, 0),  # 80 ppm
        ])
        accepted, rejected = filter_and_rank_nomenclature(
            df, target, 'SERIES', 0
        )
        self.assertEqual([a['наименование'] for a in accepted], ['in'])
        self.assertEqual(len(rejected), 1)

    def test_empty_when_all_rejected(self):
        target = 10_000_000
        df = _nom_df([
            ('far', 'f', 10_010_000, 0),  # 1000 ppm
        ])
        accepted, rejected = filter_and_rank_nomenclature(
            df, target, 'SERIES', 0, ppm_threshold=100
        )
        self.assertEqual(accepted, [])
        self.assertEqual(len(rejected), 1)

    def test_score_formula(self):
        ppm = 25.0
        expected = SCORE_BASE - ppm + SCORE_CAPACITY_MATCH
        self.assertAlmostEqual(
            score_nomenclature_candidate(ppm, True), expected
        )


class TestOldBehaviourRegression(unittest.TestCase):
    """Старое поведение брало только min ppm — убеждаемся, что новое шире."""

    def test_second_best_within_threshold_kept(self):
        target = 16_000_000
        df = _nom_df([
            ('N1', '1', 16_000_160, 0),  # 10 ppm
            ('N2', '2', 16_000_800, 0),  # 50 ppm — раньше отбрасывался
        ])
        accepted, _ = filter_and_rank_nomenclature(
            df, target, 'SERIES', 0, ppm_threshold=100
        )
        self.assertEqual(len(accepted), 2)



class TestSpecRefCache(unittest.TestCase):
    def setUp(self):
        clear_spec_cache()

    def tearDown(self):
        clear_spec_cache()

    def test_clear_resets(self):
        cache = get_spec_cache()
        cache.nomeklatura_rk = pd.DataFrame({'частота': [1.0]})
        cache._loaded.add('nomeklatura_rk')
        clear_spec_cache()
        self.assertIsNone(get_spec_cache().nomeklatura_rk)
        self.assertEqual(get_spec_cache()._loaded, set())

    def test_psi_filter_from_cache_no_sql(self):
        """get_psi_specification фильтрует кэш без обращения к БД."""
        cache = get_spec_cache()
        cache.nomeklatura_rk_psi = pd.DataFrame({
            'NomenklaturaID': ['A', 'A', 'B', 'C'],
            'SpcID': [1, 2, 3, 4],
            'SpcName': ['SpcA1', 'SpcA2', 'SpcB', 'SpcC'],
        })
        cache._loaded.add('nomeklatura_rk_psi')
        result = get_psi_specification(['A', 'C'])
        names = result['SpcName'].tolist()
        self.assertEqual(names, ['SpcA1', 'SpcA2', 'SpcC'])
        self.assertEqual(len(get_psi_specification([])), 0)

    def test_ensure_spec_profiles_uses_memory(self):
        cache = get_spec_cache()
        cache.spec_profiles['S1'] = ('P1', [-40.0, 25.0], '-40 25')
        # already present — ensure should not need SQL
        out = cache.ensure_spec_profiles(['S1'])
        self.assertEqual(out['S1'][1], [-40.0, 25.0])

    def test_multi_temps_key_match(self):
        """Логика ключа multi-spec: sorted string temps."""
        cache = get_spec_cache()
        cache.spc_special = pd.DataFrame({
            'Temps': ['-40 25 85', '0 50'],
            'Multy_Spc_Name': ['MULTI-A', 'MULTI-B'],
        })
        cache._loaded.add('spc_special')
        # emulate get_multy_spec key
        temp_list = [85.0, -40.0, 25.0]
        key = tuple(sorted(str(int(float(x))) for x in temp_list))
        found = []
        for _, row in cache.spc_special.iterrows():
            if tuple(sorted(str(row['Temps']).split())) == key:
                found.append(row['Multy_Spc_Name'])
        self.assertEqual(found, ['MULTI-A'])





class TestModeSwitch(unittest.TestCase):
    def setUp(self):
        self.opt = sys.modules['Options']
        self.opt._fast = True
        clear_spec_cache()

    def tearDown(self):
        self.opt._fast = True
        clear_spec_cache()

    def test_router_find_closest_dispatches(self):
        import Analyze_Data as ad
        target = 10_000_000
        df = _nom_df([
            ('A', 'a', 10_000_100, 0),  # 10 ppm
            ('B', 'b', 10_000_500, 0),  # 50 ppm — only in fast mode
        ])
        row = pd.Series({
            'Target_Hz': target,
            'CL_Metod': 'SERIES',
            'FL': 0,
        })
        cache = get_spec_cache()
        cache.nomeklatura_rk_psi = pd.DataFrame({
            'NomenklaturaID': ['a', 'b'],
            'SpcID': [1, 2],
            'SpcName': ['SpA', 'SpB'],
        })
        cache._loaded.add('nomeklatura_rk_psi')

        self.opt._fast = True
        res_fast = ad.find_closest_specs_fast(row, df)
        self.assertEqual(len(res_fast[1]), 2)  # A and B

        # legacy: only min ppm → только A; psi заглушаем
        def _psi_stub(ids):
            return pd.DataFrame({
                'NomenklaturaID': list(ids),
                'SpcID': list(range(len(ids))),
                'SpcName': [f'Sp{x}' for x in ids],
            })
        ad.get_psi_specification_legacy = _psi_stub
        res_leg = ad.find_closest_specs_legacy(row, df)
        self.assertEqual(res_leg[1], ['A'])

    def test_build_spc_combo_list_routes(self):
        import Analyze_Data as ad
        row = pd.Series({
            'SpcName': ['Z-spec', 'A-spec'],
            'Temp_List': [25.0],
        })
        # fast path with empty profiles in cache → all dropped → «Нет»
        self.opt._fast = True
        cache = get_spec_cache()
        cache.spec_profiles['Z-spec'] = ('P', [25.0], '25')
        cache.spec_profiles['A-spec'] = ('P', [25.0], '25')
        cache.spc_special = pd.DataFrame({'Temps': [], 'Multy_Spc_Name': []})
        cache._loaded.add('spc_special')
        out_fast = ad.build_spc_combo_list(row)
        self.assertIn(out_fast[0], ('A-spec', 'Z-spec'))  # ranking order preserved from SpcName

        self.opt._fast = False
        ad.test_temp_interval_points_legacy = lambda data, lst: list(lst)
        ad.get_multy_spec_legacy = lambda r: []
        out_leg = ad.build_spc_combo_list(row)
        self.assertEqual(out_leg, ['A-spec', 'Z-spec'])  # sorted by name


class TestNormalizeNomId(unittest.TestCase):
    """Канонизация ID номенклатуры (TM-003)."""

    def setUp(self):
        self.f = Analyze_Data._normalize_nom_id

    def test_numeric_variants_to_same_string(self):
        variants = [7279, np.int64(7279), 7279.0, np.float64(7279.0),
                    '7279', '7279.0', ' 7279 ']
        normalized = {self.f(v) for v in variants}
        self.assertEqual(normalized, {'7279'})

    def test_none_and_nan(self):
        self.assertIsNone(self.f(None))
        self.assertIsNone(self.f(float('nan')))
        self.assertIsNone(self.f(np.float64('nan')))

    def test_non_numeric_kept_as_str(self):
        self.assertEqual(self.f('abc'), 'abc')
        self.assertEqual(self.f('A-1'), 'A-1')

    def test_fractional_float(self):
        self.assertEqual(self.f(7279.5), '7279.5')


class TestPsiMapDtype(unittest.TestCase):
    """
    TM-003: NomenklaturaID в БД - VARCHAR, `номенклатура` из nomeklatura_rk -
    число. Строгий pandas isin отбрасывал все связки молча
    (лог: 'номенклатур=6, спецификаций ПСИ=0: []' -> combo 'Нет').
    """

    def setUp(self):
        clear_spec_cache()

    def tearDown(self):
        clear_spec_cache()

    def _cache_with(self, id_values):
        cache = get_spec_cache()
        cache.nomeklatura_rk_psi = pd.DataFrame({
            'NomenklaturaID': id_values,
            'SpcID': list(range(1, len(id_values) + 1)),
            'SpcName': [f'Spc{i:02d}' for i in range(1, len(id_values) + 1)],
        })
        cache._loaded.add('nomeklatura_rk_psi')

    def test_int_ids_vs_str_column(self):
        # Воспроизведение дефекта: числовые ids против VARCHAR-колонки.
        self._cache_with(['7279', '6256', '5390'])
        res = get_psi_specification([7279, 6256])
        self.assertEqual(set(res['SpcName']), {'Spc01', 'Spc02'})

    def test_str_ids_vs_int_column(self):
        # Зеркальный случай: строковые ids, числовая колонка.
        self._cache_with([7279, 6256])
        res = get_psi_specification(['7279', '6256'])
        self.assertEqual(set(res['SpcName']), {'Spc01', 'Spc02'})

    def test_float_string_values_in_column(self):
        # '7279.0' в VARCHAR (запись через to_sql из float64).
        self._cache_with(['7279.0', '6256.0'])
        res = get_psi_specification([7279, 6256])
        self.assertEqual(set(res['SpcName']), {'Spc01', 'Spc02'})

    def test_no_match_returns_empty_without_crash(self):
        # Связок действительно нет: пусто, без исключений (фолбэк-SQL
        # недоступен в тестовом окружении и глотается).
        self._cache_with(['111', '222'])
        res = get_psi_specification([7279])
        self.assertTrue(res.empty)

    def test_result_keeps_requested_order_single_id(self):
        # Каждая номенклатура находит свою связку.
        self._cache_with(['7279', '963'])
        res = get_psi_specification([963, 7279])
        by_id = dict(zip(res['NomenklaturaID'].map(
            Analyze_Data._normalize_nom_id), res['SpcName']))
        self.assertEqual(by_id, {'963': 'Spc02', '7279': 'Spc01'})


class TestFindClosestPsiOrder(unittest.TestCase):
    """find_closest_specs_fast: порядок SpcName по score при разных типах ID."""

    def setUp(self):
        clear_spec_cache()

    def tearDown(self):
        clear_spec_cache()

    def test_psi_found_for_int_ids_and_str_column(self):
        import Analyze_Data as ad
        df = _nom_df([
            ('SMD РК379ММ-П-6ДР-32000К Сн=10пФ', 7279, 32_000_000, 10),
            ('РК379ММ-П-9ДР-32М-3 Сн=20пФ', 5390, 32_000_000, 20),
            ('РК379М-9АУ-32М', 560, 32_000_000, 0),   # Cn=0 -> отсев PHYSICAL
        ])
        row = pd.Series({
            'Target_Hz': 31_999_834.164,
            'CL_Metod': 'PHYSICAL',
            'FL': 31.999834164,
        })
        cache = get_spec_cache()
        cache.nomeklatura_rk_psi = pd.DataFrame({
            'NomenklaturaID': ['7279', '5390', '560'],
            'SpcID': [101, 102, 103],
            'SpcName': ['Спецификация ПСИ 6ДР', 'Спецификация ПСИ 9ДР',
                        'Спецификация ПСИ серии'],
        })
        cache._loaded.add('nomeklatura_rk_psi')
        res = ad.find_closest_specs_fast(row, df)
        # Связки ПСИ найдены для обеих принятых номенклатур, порядок по score
        # (Series позиционный: [0]=Номинал, [1]=Spec_list, [2]=Specs_ID,
        #  [3]=SpcID, [4]=SpcName)
        self.assertEqual(res[4],
                         ['Спецификация ПСИ 6ДР', 'Спецификация ПСИ 9ДР'])
        self.assertEqual(res[3], [101, 102])
        # Отсеянная по Cn номенклатура в связки не попадает
        self.assertNotIn('Спецификация ПСИ серии', res[4])

    def test_psi_miss_logs_and_returns_empty(self):
        import Analyze_Data as ad
        df = _nom_df([('A', 7279, 32_000_000, 10)])
        row = pd.Series({
            'Target_Hz': 32_000_000,
            'CL_Metod': 'SERIES',
            'FL': 0,
        })
        cache = get_spec_cache()
        cache.nomeklatura_rk_psi = pd.DataFrame({
            'NomenklaturaID': ['111'],
            'SpcID': [1],
            'SpcName': ['Other'],
        })
        cache._loaded.add('nomeklatura_rk_psi')
        res = ad.find_closest_specs_fast(row, df)
        # Номенклатура принята, но связки нет: SpcName пустой список, без краша
        self.assertEqual(res[1], ['A'])
        self.assertEqual(res[2], [7279])
        self.assertEqual(res[4], [])


if __name__ == '__main__':
    unittest.main(verbosity=2)
