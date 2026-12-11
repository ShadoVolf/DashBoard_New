"""Unit-тесты Temperature_Measure.Wheel_ID (ID измерительного круга).

Проверяется:
  * валидация ID — минимум 4 цифры (is_valid_wheel_id /
    normalize_wheel_id);
  * add_wheel_record — обязательность ID, длина, INSERT ...
    ON DUPLICATE KEY UPDATE в справочник measure_wheel_directory;
  * save_wheel_measure_log — журнал замеров measure_wheel_log
    (Measure_ID | Wheel_ID | MSK | Пользователь | Дата | Spc |
    годных | брак), Wheel_ID NULL, если круг не указан;
  * ensure_wheel_tables — CREATE TABLE IF NOT EXISTS обеих таблиц,
    один DDL на процесс;
  * get_wheel_directory — чтение справочника и фильтр по типу
    установки.

БД подменяется фейковым engine (запись SQL и параметров);
get_shared_engine патчится на уровне модуля, поэтому тест работает
и со stub-Options, и с настоящим (машина разработчика).

    python -m pytest tests/test_wheel_id.py -q
    python tests/test_wheel_id.py
"""
from __future__ import annotations

import os
import sys
import types
import unittest
from unittest import mock

import pandas as pd


def _install_stubs():
    """Stub только тех зависимостей, что реально недоступны."""
    try:
        import Options  # noqa: F401
        if not hasattr(Options, 'get_shared_engine'):
            raise ImportError('no get_shared_engine')
    except Exception:
        stub = types.ModuleType('Options')
        stub.get_shared_engine = lambda: None
        sys.modules['Options'] = stub
    try:
        import sqlalchemy  # noqa: F401
        if not hasattr(sqlalchemy, 'text'):
            raise ImportError('no text')
    except Exception:
        sa = types.ModuleType('sqlalchemy')
        sa.text = lambda s, *a, **k: s
        sys.modules['sqlalchemy'] = sa


_install_stubs()
ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

# Другие тесты в этом же процессе могли оставить стаб пакета
# Temperature_Measure без рабочего __path__ (например,
# test_spec_selection) — восстанавливаем путь к реальной папке,
# как это делает _load_measure_windows в test_result_table.
_pkg = sys.modules.get('Temperature_Measure')
if _pkg is None or not getattr(_pkg, '__path__', None):
    _pkg = types.ModuleType('Temperature_Measure')
    _pkg.__path__ = [os.path.join(ROOT, 'Temperature_Measure')]
    _pkg.__package__ = 'Temperature_Measure'
    sys.modules['Temperature_Measure'] = _pkg

import importlib  # noqa: E402

wi = sys.modules.get('Temperature_Measure.Wheel_ID') or \
    importlib.import_module('Temperature_Measure.Wheel_ID')


class _FakeConn:
    """Соединение: пишет (sql, params) в общий список движка."""

    def __init__(self, executed):
        self._executed = executed

    def execute(self, stmt, params=None):
        self._executed.append((str(stmt), params))


class _FakeEngine:
    def __init__(self):
        self.executed = []

    def begin(self):
        engine = self

        class _Ctx:
            def __enter__(self):
                return _FakeConn(engine.executed)

            def __exit__(self, *exc):
                return False

        return _Ctx()


class WheelIDTestBase(unittest.TestCase):
    def setUp(self):
        # DDL-флаг сбрасываем: каждый тест сам решает, когда создавать
        # таблицы (иначе первый ensure «съедает» CREATE TABLE)
        self._saved_ensured = wi._tables_ensured
        wi._tables_ensured = False
        self.engine = _FakeEngine()
        patcher = mock.patch.object(wi, 'get_shared_engine',
                                    lambda: self.engine)
        patcher.start()
        self.addCleanup(patcher.stop)

    def tearDown(self):
        wi._tables_ensured = self._saved_ensured

    def sql_log(self):
        return [sql for sql, _ in self.engine.executed]


class TestWheelIdValidation(unittest.TestCase):
    def test_valid_ids(self):
        for v in ('4567', '1207', '0123456789', ' 4567 '):
            self.assertTrue(wi.is_valid_wheel_id(v), v)

    def test_invalid_ids(self):
        for v in ('456', '123', '45a7', '12-07', '', None, 'ID4567',
                  '4567-', 'три цифры'):
            self.assertFalse(wi.is_valid_wheel_id(v), v)

    def test_normalize(self):
        self.assertEqual(wi.normalize_wheel_id(' 1207 '), '1207')
        self.assertEqual(wi.normalize_wheel_id('12 07'), '1207')
        self.assertEqual(wi.normalize_wheel_id('id-1207'), '1207')
        self.assertIsNone(wi.normalize_wheel_id(''))
        self.assertIsNone(wi.normalize_wheel_id(None))
        self.assertIsNone(wi.normalize_wheel_id('abc'))


class TestAddWheelRecord(WheelIDTestBase):
    def test_requires_id(self):
        ok, msg = wi.add_wheel_record('ТЧХ2200', 'А', '90', '', '', '',
                                       '')
        self.assertFalse(ok)
        self.assertIn('ID', msg)

    def test_min_four_digits(self):
        for bad in ('123', '12', '1'):
            ok, msg = wi.add_wheel_record('ТЧХ2200', 'А', '90', bad,
                                          'Годен', '', '')
            self.assertFalse(ok, bad)
            self.assertIn('4 цифры', msg)

    def test_inserts_into_directory(self):
        ok, msg = wi.add_wheel_record('ТЧХ2200', 'Корпус-1', '90',
                                      '1207', 'Годен', '11.12.2026',
                                      'чистка')
        self.assertTrue(ok, msg)
        insert = [s for s in self.sql_log()
                  if s.startswith('INSERT INTO `measure_wheel_directory`')]
        self.assertTrue(insert)
        self.assertIn('ON DUPLICATE KEY UPDATE', insert[0])
        # параметры INSERT (последний execute до INSERT — DDL create)
        params = [p for s, p in self.engine.executed
                  if s.startswith('INSERT INTO `measure_wheel_directory`')
                  and p is not None][0]
        self.assertEqual(params['wid'], '1207')
        self.assertEqual(params['st'], 'ТЧХ2200')
        self.assertEqual(params['hs'], 'Корпус-1')
        self.assertEqual(params['pos'], 90)
        self.assertEqual(params['stat'], 'Годен')
        self.assertEqual(params['rd'], '11.12.2026')
        self.assertEqual(params['note'], 'чистка')

    def test_positions_not_number(self):
        ok, msg = wi.add_wheel_record('ТЧХ2200', '', '—', '1207', '', '',
                                       '')
        self.assertTrue(ok, msg)
        params = [p for s, p in self.engine.executed
                  if s.startswith('INSERT INTO `measure_wheel_directory`')
                  and p is not None][0]
        self.assertIsNone(params['pos'])


class TestSaveWheelMeasureLog(WheelIDTestBase):
    def test_requires_measure_id(self):
        ok, msg = wi.save_wheel_measure_log(None, '1207', '25-24', 'И И',
                                            '11.12.2026', 'Spc-1', 10, 2)
        self.assertFalse(ok)

    def test_writes_log_row(self):
        ok, msg = wi.save_wheel_measure_log(312494, '1207', '25-24',
                                            'Иванов И.', '11.12.2026',
                                            'РК507-98.415М-220', 88, 2)
        self.assertTrue(ok, msg)
        insert = [s for s in self.sql_log()
                  if s.startswith('INSERT INTO `measure_wheel_log`')]
        self.assertTrue(insert)
        self.assertIn('ON DUPLICATE KEY UPDATE', insert[0])
        for col in ('`Measure_ID`', '`Wheel_ID`', '`MSK`', '`Operator`',
                    '`Date`', '`Spc`', '`Good`', '`Bad`'):
            self.assertIn(col, insert[0])
        sql, params = [(s, p) for s, p in self.engine.executed
                       if s.startswith('INSERT INTO `measure_wheel_log`')
                       and p is not None][0]
        self.assertEqual(params['mid'], 312494)
        self.assertEqual(params['wid'], '1207')
        self.assertEqual(params['msk'], '25-24')
        self.assertEqual(params['op'], 'Иванов И.')
        self.assertEqual(params['spc'], 'РК507-98.415М-220')
        self.assertEqual(params['good'], 88)
        self.assertEqual(params['bad'], 2)

    def test_wheel_optional(self):
        ok, msg = wi.save_wheel_measure_log(1, None, '25-24', 'Оператор',
                                            '11.12.2026', 'Spc', 10, 0)
        self.assertTrue(ok, msg)
        params = [p for s, p in self.engine.executed
                  if s.startswith('INSERT INTO `measure_wheel_log`')
                  and p is not None][0]
        self.assertIsNone(params['wid'])

    def test_invalid_wheel_rejected(self):
        ok, msg = wi.save_wheel_measure_log(1, '12', '25-24', 'О', '',
                                            '', 1, 0)
        self.assertFalse(ok)


class TestEnsureWheelTables(WheelIDTestBase):
    def test_creates_both_tables_once(self):
        wi.ensure_wheel_tables()
        ddl = [s for s in self.sql_log() if 'CREATE TABLE' in s]
        self.assertEqual(len(ddl), 2)
        self.assertTrue(any('measure_wheel_directory' in s for s in ddl))
        self.assertTrue(any('measure_wheel_log' in s for s in ddl))
        # второй вызов — no-op (DDL не повторяется)
        wi.ensure_wheel_tables()
        ddl2 = [s for s in self.sql_log() if 'CREATE TABLE' in s]
        self.assertEqual(len(ddl2), 2)

    def test_ensure_failure_not_fatal(self):
        with mock.patch.object(wi, 'get_shared_engine',
                               side_effect=RuntimeError('db down')):
            wi.ensure_wheel_tables()  # не должно поднимать
        self.assertFalse(wi._tables_ensured)


class TestGetWheelDirectory(WheelIDTestBase):
    def test_reads_directory(self):
        frame = pd.DataFrame({
            'Setup_Type': ['ТЧХ2200'], 'Housing': ['А'],
            'Positions': [90], 'Wheel_ID': ['1207'],
            'Status': ['Годен'], 'Repair_Date': [''],
            'Note': [''],
        })
        with mock.patch.object(wi.pd, 'read_sql', return_value=frame):
            df = wi.get_wheel_directory()
        self.assertEqual(len(df), 1)
        self.assertEqual(df.iloc[0]['Wheel_ID'], '1207')

    def test_filters_by_setup_type(self):
        captured = {}

        def fake_read_sql(sql, engine, params=None):
            captured['sql'] = str(sql)
            captured['params'] = params
            return pd.DataFrame(columns=wi.WHEEL_DIRECTORY_COLUMNS)

        with mock.patch.object(wi.pd, 'read_sql', fake_read_sql):
            wi.get_wheel_directory(setup_type='ТЧХ2200')
        self.assertIn('Setup_Type', captured['sql'])
        self.assertEqual(captured['params'], {'st': 'ТЧХ2200'})

    def test_db_error_returns_empty_frame(self):
        def boom(*a, **k):
            raise RuntimeError('db down')

        with mock.patch.object(wi.pd, 'read_sql', boom):
            df = wi.get_wheel_directory()
        self.assertIsInstance(df, pd.DataFrame)
        self.assertTrue(df.empty)
        self.assertEqual(list(df.columns), wi.WHEEL_DIRECTORY_COLUMNS)


if __name__ == '__main__':
    unittest.main(verbosity=2)
