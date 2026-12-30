"""Тесты FrequencyMeasure: спецификация, точность 25°C, удаление.

Логика без GUI/MySQL: dearpygui/pyvisa/serial подменяются стабами,
БД — SQLite in-memory. Проверяется:
  * нормы и номинал из строки specification (specs.SpecInfo);
  * цикл ACCURACY_25 → колонка «25°C, ppm» в сводной таблице;
  * разбраковка по нормам спецификации (точность 25°C, Fmax/Fmin
    в интервале, монотонность и скачки);
  * смена спецификации с пересчётом метрик (в т.ч. во время замера);
  * удаление резонатора (память + БД);
  * PDF-протокол со спецификацией и колонкой 25°C.
"""
import importlib.util
import os
import sys
import types
import unittest

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO_ROOT)


def _install_stub_module(name, **attrs):
    mod = types.ModuleType(name)
    for k, v in attrs.items():
        setattr(mod, k, v)
    sys.modules[name] = mod
    return mod


def _ensure_stub_deps():
    """Тяжёлых зависимостей в тестовом окружении нет."""
    pkg = sys.modules.get('pyvisa')
    if pkg is None or not hasattr(pkg, '__path__'):
        pkg = _install_stub_module('pyvisa', __path__=[])
        pkg.ResourceManager = lambda *a, **k: None
    _install_stub_module('pyvisa.constants',
                         Parity=type('Parity', (), {'none': 0}),
                         StopBits=type('StopBits', (), {'one': 0}),
                         ControlFlow=type('ControlFlow', (), {'none': 0}))
    _install_stub_module('pyvisa.errors', VisaIOError=Exception)

    dpg = sys.modules.get('dearpygui')
    if dpg is None:
        inner = _install_stub_module('dearpygui.dearpygui')
        _install_stub_module('dearpygui', dearpygui=inner)
    ui = _install_stub_module('theme_settings.ui_theme')
    for fn in ('ensure', 'bind', 'bind_primary', 'register_theme_callback',
               'color_for', 'is_light', 'section', 'text'):
        setattr(ui, fn, lambda *a, **k: None)
    _install_stub_module('theme_settings', ui_theme=ui)


_ensure_stub_deps()

from sqlalchemy import create_engine  # noqa: E402

from FrequencyMeasure import specs  # noqa: E402
from FrequencyMeasure.controller import MeasurementController  # noqa: E402
from FrequencyMeasure.models import init_db  # noqa: E402

SPEC_ROW = {
    'Name': 'ТГК 10М ТУ-10', 'NameR': 'ТГК', 'Nominal': '10М', 'Tnastr': 25,
    'Ft': 1, 'Fmax': 20.0, 'Fmin': -20.0,
    'Fmx': 1, 'Fmaxmax': 150.0, 'Fmaxmin': -150.0,
    'Fmn': 1, 'Fminmax': -30.0, 'Fminmin': -200.0,
    'M': 1, 'Mmax': 10.0, 'Mmin': 0.0,
    'Fmax_int': 0, 'Fmax_int_Max': None, 'Fmax_int_Min': None,
    'Fmin_int': 0, 'Fmin_int_Max': None, 'Fmin_int_Min': None,
}

F25 = 10000e3 * (1 + 15e-6)   # 15 ppm выше номинала при 25°C


def ppm(f, x):
    return f * (1.0 + x * 1e-6)


class TestSpecInfo(unittest.TestCase):
    def test_nominal_parse(self):
        self.assertAlmostEqual(specs.parse_nominal_khz('10М'), 10000.0)
        self.assertAlmostEqual(specs.parse_nominal_khz('360К'), 360.0)
        self.assertAlmostEqual(specs.parse_nominal_khz('32.768К'), 32.768)
        self.assertAlmostEqual(specs.parse_nominal_khz('109,11М'), 109110.0)
        self.assertAlmostEqual(specs.parse_nominal_khz('10.0'), 10000.0)

    def test_norms(self):
        s = specs.SpecInfo(SPEC_ROW)
        self.assertEqual(s.norms['accuracy_25'], (-20.0, 20.0))
        self.assertEqual(s.norms['fmax'], (-150.0, 150.0))
        self.assertEqual(s.norms['fmin'], (-200.0, -30.0))
        self.assertEqual(s.norms['mono'], (0.0, 10.0))


class ControllerCase(unittest.TestCase):
    def setUp(self):
        import time
        self.time = time
        cfg = {
            'device': {}, 'database': {},
            'measurement': {'epsilon': 2.0, 'epsilon_window': 15,
                            'min_duration': 10.0, 'max_duration': 3600.0,
                            'min_frequency': 1000.0,
                            'signal_stable_time': 0.5},
            'pdf': {'output_dir': '/tmp/render', 'font_path': ''},
        }
        self.c = MeasurementController(cfg)
        self.c.on_log = lambda msg: None
        self.c.on_summary_updated = lambda: None
        self.c.on_plot_refresh = lambda: None
        self.c.on_mcu_labels = lambda m, n: None
        eng = create_engine('sqlite:///:memory:')
        self.c.engine = eng
        self.c.Session = init_db(eng)
        self.c.spec_info = specs.SpecInfo(SPEC_ROW)

    def feed(self, res, cyc, freqs):
        c = self.c
        c.current_mcu = '24-2501'
        c.current_mcu_nominal_khz = 10000.0
        c.current_resonator = res
        c.current_cycle = cyc
        c.cur_start = self.time.time()
        c.cur_t = [i * 0.1 for i in range(len(freqs))]
        c.cur_f = list(freqs)
        c.finish_measurement('epsilon')

    def test_accuracy_25(self):
        self.feed('R1', 'ACCURACY_25', [F25 + 5, F25 + 4, F25 + 2,
                                        F25 + 1, F25])
        self.feed('R1', 'MAX_TO_NORMAL',
                  [ppm(F25, 100), ppm(F25, 60), ppm(F25, 20), F25])
        self.feed('R1', 'MINUS60_TO_NORMAL',
                  [ppm(F25, -80), ppm(F25, -40), F25])
        r = self.c.build_summary_rows()[0]
        self.assertAlmostEqual(r['accuracy_25_ppm'], 15.0, delta=0.6)
        self.assertEqual(r['cycles_count'], 2)
        self.assertGreater(r['max_ppm'], 50)
        self.assertLess(r['min_ppm'], -50)
        self.assertEqual(r['status'], 'Годен')

    def test_reject_by_accuracy(self):
        self.feed('R2', 'ACCURACY_25', [ppm(F25, 25)] * 5)
        self.feed('R2', 'MAX_TO_NORMAL',
                  [ppm(F25, 100), ppm(F25, 60), ppm(F25, 20), F25])
        r = self.c.build_summary_rows()[0]
        self.assertEqual(r['status'], 'Брак')

    def test_no_spec_no_status(self):
        self.c.spec_info = None
        self.feed('R3', 'MAX_TO_NORMAL',
                  [ppm(F25, 100), ppm(F25, 60), ppm(F25, 20), F25])
        self.assertEqual(self.c.build_summary_rows()[0]['status'], '—')

    def test_reject_by_jump(self):
        self.feed('R4', 'MAX_TO_NORMAL',
                  [F25, ppm(F25, 1), ppm(F25, 50), ppm(F25, 1),
                   ppm(F25, 0.5), F25])
        r = self.c.build_summary_rows()[0]
        self.assertEqual(r['status'], 'Брак')
        self.assertGreater(r['max_outlier_ppm'], 0)

    def test_set_spec_recompute(self):
        self.feed('R5', 'ACCURACY_25', [ppm(F25, 15)] * 5)
        old = self.c.measurements[0]['accuracy_25_ppm']
        spec2 = specs.SpecInfo({**SPEC_ROW, 'Nominal': '10.0001М',
                                'Fmax': 10.0, 'Fmin': -10.0})
        self.c.set_spec(spec2)
        self.assertNotAlmostEqual(
            self.c.measurements[0]['accuracy_25_ppm'], old, delta=1)
        self.assertEqual(self.c.build_summary_rows()[0]['status'], 'Брак')

    def test_delete_resonator(self):
        self.feed('RA', 'MAX_TO_NORMAL', [F25, ppm(F25, 1), F25])
        self.feed('RA', 'MINUS60_TO_NORMAL', [ppm(F25, -5), F25])
        self.feed('RB', 'MAX_TO_NORMAL', [F25, ppm(F25, 2), F25])
        self.c.selected_resonator = 'RA'
        self.c.save_to_db(2.0)
        self.assertTrue(self.c.delete_resonator('RA'))
        self.assertIsNone(self.c.selected_resonator)
        rows = {r['resonator'] for r in self.c.build_summary_rows()}
        self.assertEqual(rows, {'RB'})
        from FrequencyMeasure.models import Measurement
        s = self.c.ensure_db()
        left = s.query(Measurement).filter_by(
            mcu_number='24-2501', resonator_number='RA').count()
        s.close()
        self.assertEqual(left, 0)

    def test_pdf(self):
        from FrequencyMeasure.pdf_report import export_summary_pdf
        self.feed('R1', 'ACCURACY_25', [F25 + 5, F25 + 4, F25 + 1, F25])
        path = '/tmp/render/freqmeasure_summary_test.pdf'
        export_summary_pdf(path, '24-2501', 10000.0,
                           self.c.build_summary_rows(), '',
                           spec_info=self.c.spec_info)
        self.assertGreater(os.path.getsize(path), 1000)


if __name__ == '__main__':
    unittest.main()
