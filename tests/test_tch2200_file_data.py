"""
Тесты загрузки данных ТЧХ2200 в Make_Measure.get_file_data.

Проблема: sync-сервис ТЧХ2200 пишет измерения в tch2200_measurement_data
без колонки File_ID (ключи msk_name/batch_id/RunId/serial). Отбор по
File_ID возвращал 0 строк ("нет данных для профиля") либо посторонний
набор с одной температурой ("РЕЖИМ ОДНОЙ ТОЧКИ").

Фикс: для ТЧХ2200 данные читаются по msk_name+RunId из имени файла
(msk_RunId.db) - тот же ключ, что в get_file_inf_TCH2200 (Analyze_Data).
Fallback на File_ID - только если имя файла не разобралось.

Чистая логика без БД: pd.read_sql подменяется, SQL и параметры проверяются.
Модуль Make_Measure загружается напрямую из файла: другие тесты могут
оставлять в sys.modules свои стабы Temperature_Measure.*.
"""
import importlib.util
import sys
import types
import unittest
from pathlib import Path
from unittest.mock import patch

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

# --- Stubs до загрузки Make_Measure (тяжёлые зависимости не нужны) ---

opt = types.ModuleType('Options')
opt.get_connection_string = lambda: 'sqlite:///:memory:'
opt.get_shared_engine = lambda *a, **k: object()

ctrl = types.ModuleType('Temperature_Measure.Control_RK')
ctrl.find_temperature_correction = lambda *a, **k: (None, None)
ctrl.find_temperature_correction_network = lambda *a, **k: (None, None)
ctrl.calculate_corrections = lambda *a, **k: (None, None)
ctrl.calculate_temperature_correction = lambda *a, **k: (None, None)
ctrl.calculate_rq_corrections = lambda *a, **k: (None, None)

mdc = types.ModuleType('Temperature_Measure.measure_data_class')


class _FakeMeasureData:
    measure_file = {
        'FileName': '', 'File_ID': '', 'Machine_Type': '',
        'Machine_Type_ID': 0, 'Archive': 0,
    }

    @staticmethod
    def get_data():
        return _FakeMeasureData.measure_file


mdc.MEASURE_DATA = _FakeMeasureData

_SAVED_MODULES = {}


def _swap_module(key, mod):
    """Временно подменяет sys.modules[key], запоминая прежнее значение."""
    _SAVED_MODULES[key] = sys.modules.get(key)
    sys.modules[key] = mod


_swap_module('Options', opt)
_swap_module('Temperature_Measure.Control_RK', ctrl)
_swap_module('Temperature_Measure.measure_data_class', mdc)


def _load_make_measure():
    """Загружает Make_Measure напрямую из исходника под уникальным именем."""
    spec = importlib.util.spec_from_file_location(
        'dashboard_test_make_measure_tch2200',
        ROOT / 'Temperature_Measure' / 'Make_Measure.py')
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


try:
    mm = _load_make_measure()
finally:
    # восстанавливаем sys.modules: подмена не должна влиять на другие тесты,
    # которые импортируют настоящие модули позже (например, test_tgk_columns)
    for key, prev in _SAVED_MODULES.items():
        if prev is None:
            sys.modules.pop(key, None)
        else:
            sys.modules[key] = prev


def _install_fake_read_sql(captured):
    """Подменяет pd.read_sql: пишет (sql, params) в captured, возвращает заготовку."""

    def fake_read_sql(sql, engine, params=None):
        captured.append({'sql': sql, 'params': params})
        return pd.DataFrame({'stub': [1]})

    return patch.object(mm.pd, 'read_sql', side_effect=fake_read_sql)


class TestParseTch2200FileName(unittest.TestCase):
    def test_normal_name(self):
        self.assertEqual(mm.parse_tch2200_file_name('РК549_26.db'), ('РК549', 26))

    def test_msk_with_underscores(self):
        # msk_name может содержать '_', RunId - последний токен
        self.assertEqual(
            mm.parse_tch2200_file_name('РК549B-20.0М_3EX1_26.db'),
            ('РК549B-20.0М_3EX1', 26))

    def test_no_run_id(self):
        self.assertEqual(mm.parse_tch2200_file_name('msk_without_run.db'), (None, None))

    def test_run_id_not_a_number(self):
        self.assertEqual(mm.parse_tch2200_file_name('msk_abc.db'), (None, None))

    def test_empty_name(self):
        self.assertEqual(mm.parse_tch2200_file_name(''), (None, None))

    def test_none_name(self):
        self.assertEqual(mm.parse_tch2200_file_name(None), (None, None))


class TestGetFileDataTCH2200(unittest.TestCase):
    def _set_file(self, file_name='РК549_26.db', file_id='123'):
        _FakeMeasureData.measure_file.update({
            'FileName': file_name,
            'File_ID': file_id,
            'Machine_Type': 'ТЧХ2200',
            'Archive': 0,
        })

    def test_reads_by_msk_name_and_run_id(self):
        self._set_file('РК549B-20.0М-3EX1-L10-T0.5_26.db', file_id='987')
        captured = []
        with _install_fake_read_sql(captured):
            df_data, df_data1 = mm.get_file_data()

        self.assertEqual(len(captured), 1)
        call = captured[0]
        self.assertIn('tch2200_measurement_data', call['sql'])
        # ключ msk_name+RunId, как в get_file_inf_TCH2200
        self.assertIn('`msk_name`=%s', call['sql'])
        self.assertIn('`RunId`=%s', call['sql'])
        self.assertEqual(call['params'], ('РК549B-20.0М-3EX1-L10-T0.5', 26))
        # отбор по File_ID не выполняется
        self.assertNotIn('File_ID=', call['sql'].replace('`File_ID`=%s', ''))
        self.assertIn('ORDER BY `TimeStamp`', call['sql'])
        self.assertFalse(df_data.empty)
        self.assertTrue(df_data1.empty)

    def test_fallback_to_file_id_when_name_unparseable(self):
        self._set_file('setup_file.db', file_id='555')
        captured = []
        with _install_fake_read_sql(captured):
            df_data, df_data1 = mm.get_file_data()

        self.assertEqual(len(captured), 1)
        call = captured[0]
        self.assertIn("File_ID='555'", call['sql'])
        self.assertNotIn('msk_name', call['sql'])

    def test_file_id_query_not_used_when_name_ok(self):
        # даже при наличии File_ID в данных файла корректное имя файла
        # должно уводить запрос на msk_name+RunId
        self._set_file('msk_1_45.db', file_id='42')
        captured = []
        with _install_fake_read_sql(captured):
            mm.get_file_data()
        self.assertEqual(captured[0]['params'], ('msk_1', 45))
        self.assertNotIn("File_ID='42'", captured[0]['sql'])


class TestGetFileDataOtherMachines(unittest.TestCase):
    def test_saunders_still_uses_file_id(self):
        _FakeMeasureData.measure_file.update({
            'FileName': 'whatever.db',
            'File_ID': '77',
            'Machine_Type': 'Saunders',
            'Archive': 0,
        })
        captured = []
        with _install_fake_read_sql(captured):
            df_data, df_data1 = mm.get_file_data()

        # Crystal Data + Setup Data - оба запроса по File_ID
        self.assertEqual(len(captured), 2)
        self.assertIn('Crystal Data', captured[0]['sql'])
        self.assertIn("File_ID='77'", captured[0]['sql'])
        self.assertIn('Setup Data', captured[1]['sql'])
        self.assertIn("File_ID='77'", captured[1]['sql'])

    def test_unknown_machine_returns_empty(self):
        _FakeMeasureData.measure_file.update({
            'FileName': 'x.db', 'File_ID': '1',
            'Machine_Type': 'Неизвестная', 'Archive': 0,
        })
        df_data, df_data1 = mm.get_file_data()
        self.assertTrue(df_data.empty)
        self.assertTrue(df_data1.empty)


if __name__ == '__main__':
    unittest.main()
