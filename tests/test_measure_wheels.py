"""
Тесты измерительных кругов (Utils/measure_wheels.py).

Проверяются:
    * parse_wheel_ids - разбор ввода оператора (целые числа через
      запятую/пробел/точку с запятой, дубликаты, мусор);
    * save_measure_wheels / register_wheels / get_measure_wheels -
      SQL-запросы и параметры на фиктивном engine (БД не нужна);
    * ensure_wheels_tables - DDL обеих таблиц и одноразовая инициализация.

Модуль загружается напрямую из файла (как qcc_reader в
test_spur_import), engine подменяется на записывающий вызовы.
"""
import importlib.util
import os
import sys
import unittest
from unittest.mock import patch

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _load_measure_wheels():
    """Загрузка measure_wheels напрямую (без Options и pyserial)."""
    path = os.path.join(REPO_ROOT, 'Utils', 'measure_wheels.py')
    spec = importlib.util.spec_from_file_location('measure_wheels_isolated',
                                                  path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules['measure_wheels_isolated'] = mod
    spec.loader.exec_module(mod)
    return mod


mw = _load_measure_wheels()


# ===========================================================================
# Фиктивный engine: записывает SQL и параметры вместо выполнения
# ===========================================================================

class FakeResult:
    def __init__(self, rows):
        self._rows = rows

    def fetchall(self):
        return self._rows

    def fetchone(self):
        return self._rows[0] if self._rows else None


class FakeConnection:
    """Соединение: SQL/параметры запоминаются, SELECT возвращает rows."""

    def __init__(self, rows=None):
        self.rows = rows or []
        self.statements = []          # (sql, params) по порядку

    def execute(self, sql, params=None):
        self.statements.append((str(sql), params))
        return FakeResult(self.rows)


class FakeEngine:
    def __init__(self, conn):
        self.conn = conn
        self.begin_count = 0

    def begin(self):
        self.begin_count += 1
        return self

    def __enter__(self):
        return self.conn

    def __exit__(self, *exc):
        return False


def _isolated(fake):
    """Сброс одноразовой инициализации + подмена engine."""
    mw._initialized = False
    return patch.object(mw, '_engine', lambda: fake)


class TestParseWheelIds(unittest.TestCase):
    """Разбор ввода оператора в номера кругов."""

    def test_empty(self):
        self.assertEqual(mw.parse_wheel_ids(None), [])
        self.assertEqual(mw.parse_wheel_ids(''), [])
        self.assertEqual(mw.parse_wheel_ids('   '), [])
        self.assertEqual(mw.parse_wheel_ids([]), [])

    def test_single_number(self):
        self.assertEqual(mw.parse_wheel_ids('12'), [12])
        self.assertEqual(mw.parse_wheel_ids(' 12 '), [12])

    def test_separators(self):
        self.assertEqual(mw.parse_wheel_ids('12, 15'), [12, 15])
        self.assertEqual(mw.parse_wheel_ids('12;15'), [12, 15])
        self.assertEqual(mw.parse_wheel_ids('12 15'), [12, 15])
        self.assertEqual(mw.parse_wheel_ids('12\n15'), [12, 15])
        self.assertEqual(mw.parse_wheel_ids('12,15;17 19'), [12, 15, 17, 19])

    def test_duplicates_removed(self):
        self.assertEqual(mw.parse_wheel_ids('12, 12, 15, 12'), [12, 15])

    def test_garbage_skipped(self):
        self.assertEqual(mw.parse_wheel_ids('abc'), [])
        self.assertEqual(mw.parse_wheel_ids('12.5'), [])
        self.assertEqual(mw.parse_wheel_ids('abc, 12, 2.5'), [12])
        # дефис - не разделитель: токен 12-15 не число и пропускается
        self.assertEqual(mw.parse_wheel_ids('12-15'), [])

    def test_non_positive_skipped(self):
        self.assertEqual(mw.parse_wheel_ids('0'), [])
        self.assertEqual(mw.parse_wheel_ids('0, 12, -3'), [12])

    def test_list_input(self):
        self.assertEqual(mw.parse_wheel_ids([12, '15', 17]), [12, 15, 17])
        self.assertEqual(mw.parse_wheel_ids([12, 12]), [12])
        self.assertEqual(mw.parse_wheel_ids([True, 2.5, None, 'abc']), [])
        self.assertEqual(mw.parse_wheel_ids((12,)), [12])


class TestSaveMeasureWheels(unittest.TestCase):
    """Привязка кругов к замеру на фиктивном engine."""

    def test_no_wheels_no_write(self):
        # «если номер не внесен - не добавляем»: пустой ввод,
        # ни одного обращения к БД
        fake = FakeEngine(FakeConnection())
        with _isolated(fake):
            self.assertEqual(mw.save_measure_wheels(5, ''), 0)
            self.assertEqual(mw.save_measure_wheels(5, None), 0)
            self.assertEqual(mw.save_measure_wheels(5, 'abc'), 0)
        self.assertEqual(fake.begin_count, 0)

    def test_bad_measure_id(self):
        fake = FakeEngine(FakeConnection())
        with _isolated(fake):
            self.assertEqual(mw.save_measure_wheels(0, [12]), 0)
            self.assertEqual(mw.save_measure_wheels(-1, [12]), 0)
            self.assertEqual(mw.save_measure_wheels('abc', [12]), 0)
            self.assertEqual(mw.save_measure_wheels(None, [12]), 0)
        self.assertEqual(fake.begin_count, 0)

    def test_save_links_and_registers_wheels(self):
        # замер + два круга: DDL, справочник wheels, привязка measure_wheels
        fake = FakeEngine(FakeConnection())
        with _isolated(fake):
            count = mw.save_measure_wheels(77, '12, 15')
        self.assertEqual(count, 2)
        sqls = [s for s, _ in fake.conn.statements]
        # DDL обеих таблиц
        self.assertTrue(any('CREATE TABLE IF NOT EXISTS `wheels`' in s
                            for s in sqls))
        self.assertTrue(any('CREATE TABLE IF NOT EXISTS `measure_wheels`' in s
                            for s in sqls))
        # справочник: оба новых Wheel_ID
        reg = [p for s, p in fake.conn.statements
               if s.startswith('INSERT IGNORE INTO `wheels`')]
        self.assertEqual(reg, [[{'wid': 12}, {'wid': 15}]])
        # привязка: обе пары Measure_ID + Wheel_ID
        link = [p for s, p in fake.conn.statements
                if s.startswith('INSERT IGNORE INTO `measure_wheels`')]
        self.assertEqual(link, [[{'mid': 77, 'wid': 12},
                                  {'mid': 77, 'wid': 15}]])

    def test_save_accepts_string_measure_id(self):
        fake = FakeEngine(FakeConnection())
        with _isolated(fake):
            self.assertEqual(mw.save_measure_wheels('77', [12]), 1)

    def test_error_returns_zero(self):
        # ошибка БД не поднимается, возвращает 0
        fake = FakeEngine(FakeConnection())
        fake.begin = lambda: (_ for _ in ()).throw(RuntimeError('БД недоступна'))
        with _isolated(fake):
            self.assertEqual(mw.save_measure_wheels(5, [12]), 0)


class TestWheelsQueries(unittest.TestCase):
    """Чтение привязок и справочника."""

    def test_get_measure_wheels(self):
        conn = FakeConnection(rows=[(12,), (15,)])
        fake = FakeEngine(conn)
        with _isolated(fake):
            self.assertEqual(mw.get_measure_wheels(77), [12, 15])
        sql, params = conn.statements[-1]
        self.assertIn('SELECT `Wheel_ID` FROM `measure_wheels`', sql)
        self.assertIn('ORDER BY `Wheel_ID`', sql)
        self.assertEqual(params, {'mid': 77})

    def test_get_measure_wheels_bad_id(self):
        self.assertEqual(mw.get_measure_wheels('abc'), [])

    def test_get_wheel_info(self):
        row = (12, 42, '2026-01-10', '2026-05-20', 'свободен', 'годен')
        conn = FakeConnection(rows=[row])
        fake = FakeEngine(conn)
        with _isolated(fake):
            info = mw.get_wheel_info(12)
        self.assertEqual(info, {
            'Wheel_ID': 12, 'Pos_Count': 42, 'test_date': '2026-01-10',
            'clean_date': '2026-05-20', 'status': 'свободен',
            'Status_stat': 'годен'})

    def test_get_wheel_info_missing(self):
        conn = FakeConnection(rows=[])
        fake = FakeEngine(conn)
        with _isolated(fake):
            self.assertIsNone(mw.get_wheel_info(12))


class TestEnsureTables(unittest.TestCase):
    """Создание таблиц и одноразовая инициализация."""

    def test_ddl_structure(self):
        fake = FakeEngine(FakeConnection())
        with _isolated(fake):
            self.assertTrue(mw.ensure_wheels_tables())
        # DDL-строки начинаются с перевода строки и отступа
        ddl = [s for s, _ in fake.conn.statements
               if s.lstrip().startswith('CREATE')]
        self.assertEqual(len(ddl), 2)
        wheels = ddl[0]
        self.assertIn('`Wheel_ID` INT NOT NULL', wheels)
        self.assertIn('PRIMARY KEY (`Wheel_ID`)', wheels)
        for col in ('`Pos_Count` INT NULL', '`test_date` DATETIME NULL',
                    '`clean_date` DATETIME NULL', '`status` VARCHAR(64) NULL',
                    '`Status_stat` VARCHAR(64) NULL'):
            self.assertIn(col, wheels)
        links = ddl[1]
        self.assertIn('`Measure_ID` INT NOT NULL', links)
        self.assertIn('`Wheel_ID` INT NOT NULL', links)
        self.assertIn('UNIQUE KEY `mw_pair` (`Measure_ID`, `Wheel_ID`)', links)

    def test_once_per_session(self):
        # повторные вызовы не выполняют DDL заново
        fake = FakeEngine(FakeConnection())
        with _isolated(fake):
            self.assertTrue(mw.ensure_wheels_tables())
            self.assertTrue(mw.ensure_wheels_tables())
        ddl = [s for s, _ in fake.conn.statements
               if s.lstrip().startswith('CREATE')]
        self.assertEqual(len(ddl), 2)

    def test_failure_returns_false(self):
        fake = FakeEngine(FakeConnection())
        fake.begin = lambda: (_ for _ in ()).throw(RuntimeError('нет БД'))
        with _isolated(fake):
            self.assertFalse(mw.ensure_wheels_tables())
            self.assertFalse(mw._initialized)


if __name__ == '__main__':
    unittest.main()
