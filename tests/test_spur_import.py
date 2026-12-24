"""
Тесты модуля Spur_Import (импорт нежелательных резонансов из QCC).

Проверяются чистые функции qcc_reader:
    * to_float - конвертация значений Access (None/'nan'/1e30 -> None);
    * rsp1_db - уровень 1-го нежелательного резонанса в дБ;
    * подсказки типа/номинала из имени файла;
    * build_spur_row / build_psidata_row - строки для psidata_spur/psidata
      в формате Temperature_Measure.

БД и dearpygui не нужны: qcc_reader импортируется напрямую из файла.
"""
import importlib.util
import math
import os
import sys
import unittest

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _load_qcc_reader():
    """Загрузка qcc_reader напрямую (без __init__ с dearpygui)."""
    path = os.path.join(REPO_ROOT, 'Spur_Import', 'qcc_reader.py')
    spec = importlib.util.spec_from_file_location('qcc_reader_isolated', path)
    mod = importlib.util.module_from_spec(spec)
    # модуль нужно зарегистрировать до exec: dataclass смотрит
    # sys.modules[cls.__module__] при разборе аннотаций
    sys.modules['qcc_reader_isolated'] = mod
    spec.loader.exec_module(mod)
    return mod


qr = _load_qcc_reader()


class TestToFloat(unittest.TestCase):
    """Конвертация значений Access в числа."""

    def test_plain_numbers(self):
        self.assertEqual(qr.to_float(372.09), 372.09)
        self.assertEqual(qr.to_float(42), 42.0)
        self.assertEqual(qr.to_float('12.5'), 12.5)

    def test_comma_separator(self):
        self.assertEqual(qr.to_float('12,5'), 12.5)

    def test_none_and_garbage(self):
        self.assertIsNone(qr.to_float(None))
        self.assertIsNone(qr.to_float(''))
        self.assertIsNone(qr.to_float('nan'))
        self.assertIsNone(qr.to_float('None'))
        self.assertIsNone(qr.to_float('abc'))
        self.assertIsNone(qr.to_float(True))

    def test_no_data_sentinel(self):
        # "нет данных" в файлах S&A - большое число ~1e30
        self.assertIsNone(qr.to_float(1.0e30))
        self.assertIsNone(qr.to_float('1E+30'))
        self.assertIsNone(qr.to_float(-1.0e30))


class TestRsp1Db(unittest.TestCase):
    """Уровень 1-го нежелательного резонанса, дБ.

    Формула: Rsp1 = 20*log10(SPRR), SPRR = SPUR/RR.
    """

    def test_from_sprr(self):
        # 20*log10(4.664) = 13.376 дБ - строка LQ1334 из РК475-16MHz.qcc
        self.assertAlmostEqual(qr.rsp1_db(4.66446039536245, None, None),
                               13.376028, places=4)

    def test_fallback_to_spur_over_rr(self):
        # SPRR нет - считается через SPUR/RR
        self.assertAlmostEqual(qr.rsp1_db(None, 372.09147386493237,
                                          79.77160106984232),
                               13.376028, places=4)

    def test_zero_and_negative(self):
        # некорректный SPRR -> пересчёт через SPUR/RR (fallback)
        self.assertAlmostEqual(qr.rsp1_db(0.0, 100.0, 50.0), 6.0206, places=3)
        self.assertAlmostEqual(qr.rsp1_db(-1.0, 100.0, 50.0), 6.0206, places=3)
        # совсем нет данных -> 0
        self.assertEqual(qr.rsp1_db(0.0, 0.0, 0.0), 0.0)
        self.assertEqual(qr.rsp1_db(None, 0.0, 50.0), 0.0)
        self.assertEqual(qr.rsp1_db(None, 100.0, 0.0), 0.0)
        self.assertEqual(qr.rsp1_db(None, None, None), 0.0)

    def test_matches_dashboard_formula(self):
        # та же величина, что Rsp = -20*log10(R_center/SPUR) в add_spur
        rr, spur = 79.77160106984232, 372.09147386493237
        dashboard = -20.0 * math.log10(rr / spur)
        self.assertAlmostEqual(qr.rsp1_db(None, spur, rr),
                               dashboard, places=5)


class TestFileNameHints(unittest.TestCase):
    """Подсказки из имени файла."""

    def test_type(self):
        self.assertEqual(qr.suggest_type_from_file_name(
            'РК475-16MHz ( 26-40_1).qcc'), 'РК475')
        self.assertEqual(qr.suggest_type_from_file_name('PK475-16MHz.qcc'),
                         'PK475')
        self.assertEqual(qr.suggest_type_from_file_name('abc.qcc'), '')

    def test_nominal(self):
        self.assertEqual(qr.suggest_nominal_from_file_name('РК475-16MHz.qcc'),
                         16.0)
        self.assertEqual(qr.suggest_nominal_from_file_name('РК504-56.0MHz.qcc'),
                         56.0)
        self.assertIsNone(qr.suggest_nominal_from_file_name('РК469-100Мгц.qcc'))


class TestBuildRows(unittest.TestCase):
    """Строки для записи в psidata / psidata_spur."""

    def _crystal(self):
        c = qr.QccCrystal(n='LQ1334', date_time='2026-03-16 06:34:16')
        c.fr_ppm = -0.0978
        c.c0_pf = 1.4990
        c.rr_ohm = 79.7716
        c.q_k = 743.8
        c.c1_ff = 0.16763
        c.l_mh = 590.2
        c.spur_ohm = 372.0914
        c.sprr = 4.66446
        c.ssdb_db = -16.2259
        c.first_failure = 'PASS'
        return c

    def test_spur_row_format(self):
        """psidata_spur: формат Temperature_Measure (spur_export.py)."""
        row = qr.build_spur_row(self._crystal(), 123, '22-2501', 25.0)
        expected_keys = {'Measure_ID', 'MSK', 'N', 'Temp', 'R',
                         'Spur_R_1', 'Spur_R_2', 'Spur_R_3', 'Spur_R_4',
                         'Spur_F_1', 'Spur_F_2', 'Spur_F_3', 'Spur_F_4'}
        self.assertEqual(set(row.keys()), expected_keys)
        self.assertEqual(row['Measure_ID'], 123)
        self.assertEqual(row['MSK'], '22-2501')
        self.assertEqual(row['N'], 'LQ1334')
        self.assertEqual(row['Temp'], 25.0)
        self.assertAlmostEqual(row['R'], 79.7716)
        self.assertAlmostEqual(row['Spur_R_1'], 372.0914)
        for k in ('Spur_R_2', 'Spur_R_3', 'Spur_R_4',
                  'Spur_F_1', 'Spur_F_2', 'Spur_F_3', 'Spur_F_4'):
            self.assertEqual(row[k], 0.0)

    def test_psidata_row_levels(self):
        """psidata: уровни в дБ - Rsp1=Spur=20*log10(SPRR), Rsp2=SSDB."""
        row = qr.build_psidata_row(
            self._crystal(), msk='22-2501', measure_id=5,
            spc='РК475-16', nominal=16.0, file_name='РК475-16MHz.qcc',
            operator='Иванов И', reference_frequency=16_000_000.0)
        self.assertAlmostEqual(row['Rsp1'], 13.376, places=3)
        self.assertAlmostEqual(row['Spur'], row['Rsp1'])
        self.assertAlmostEqual(row['Rsp2'], -16.2259)
        self.assertEqual(row['Rsp3'], 0.0)
        self.assertEqual(row['Status'], 'Годен')
        self.assertEqual(row['Status2'], 'Good')
        self.assertEqual(row['Date'], '16.03.2026')
        self.assertEqual(row['Time'], '06:34:16')
        self.assertEqual(row['REF_F'], 16_000_000.0)

    def test_psidata_row_bad_crystal(self):
        c = self._crystal()
        c.first_failure = 'Fail FR Low'
        row = qr.build_psidata_row(c, msk='m', measure_id=1)
        self.assertEqual(row['Status'], 'Брак')
        self.assertEqual(row['Status2'], 'BAD')

    def test_none_values_dropped(self):
        """None-значения не попадают в строку psidata (INSERT не упадёт)."""
        row = qr.build_psidata_row(qr.QccCrystal(n='X1'), msk='m',
                                   measure_id=1)
        self.assertNotIn('REF_F', row)
        self.assertNotIn('F', row)
        self.assertNotIn('Operator', row)
        self.assertIn('Rsp1', row)
        self.assertEqual(row['Rsp1'], 0.0)


class TestDateTime(unittest.TestCase):
    def test_parse(self):
        d, t = qr._date_time_to_db('2026-03-16 06:34:16')
        self.assertEqual(d, '16.03.2026')
        self.assertEqual(t, '06:34:16')

    def test_parse_empty(self):
        self.assertEqual(qr._date_time_to_db(None), (None, None))
        self.assertEqual(qr._date_time_to_db(''), (None, None))


if __name__ == '__main__':
    unittest.main()
