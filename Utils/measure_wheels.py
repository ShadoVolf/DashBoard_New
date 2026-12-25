"""Измерительные круги (круги-носители) и их привязка к замерам.

Общий слой БД для модулей, в которых оператор создаёт замеры:
  * Temperature_Measure (окно «Выбор номеров»);
  * Spur_Import (импорт нежелательных резонансов из QCC).

Таблицы создаются автоматически при первом обращении:

  * ``wheels`` - справочник измерительных кругов:
      Wheel_ID   - номер круга (целое число, первичный ключ);
      Pos_Count  - число позиций в круге;
      test_date  - дата последней аттестации круга;
      clean_date - дата последней чистки круга;
      status     - текущее состояние круга (свободен/в работе/...);
      Status_stat - учётный статус (годен/брак/на проверке).
    При появлении нового Wheel_ID он добавляется сюда автоматически
    (INSERT IGNORE); сервисные поля остаются NULL и заполняются позже.

  * ``measure_wheels`` - привязка кругов к замерам:
      Measure_ID - замер (psi_measure_id.MeasureID);
      Wheel_ID   - круг (wheels.Wheel_ID).
    Один замер может быть привязан к нескольким кругам
    (Wheel_ID1, Wheel_ID2... - отдельные строки с тем же Measure_ID);
    пара (Measure_ID, Wheel_ID) уникальна, поэтому повторная запись
    не создаёт дублей.

Номер круга вносит оператор в форме добавления номеров (поле ввода
«Измерительный круг»); поле необязательное - если номер не внесён,
в measure_wheels ничего не добавляется.

Подключение - Options.get_shared_engine() (общий пул проекта).
Все запросы выполняются с bind-параметрами (защита от SQL-инъекций).
"""
from __future__ import annotations

import re
import threading
from typing import Optional

from sqlalchemy import text

# Имена таблиц
WHEELS_TABLE = 'wheels'
MEASURE_WHEELS_TABLE = 'measure_wheels'

_INIT_LOCK = threading.Lock()
_initialized = False

# Разделители в поле ввода оператора: запятая, точка с запятой, пробелы
_SPLIT_RE = re.compile(r'[,;\s]+')


def _engine():
    """Общий engine проекта (импорт внутри функции - модуль не тянет
    Options (и pyserial) при загрузке, что упрощает тестирование)."""
    from Options import get_shared_engine
    return get_shared_engine()


def ensure_wheels_tables() -> bool:
    """Создать таблицы wheels и measure_wheels, если их нет.

    Выполняется один раз за сеанс (потокобезопасно). Возвращает True,
    если таблицы готовы, False при ошибке подключения.
    """
    global _initialized
    if _initialized:
        return True
    with _INIT_LOCK:
        if _initialized:
            return True
        stmts = [
            # ------------------- справочник измерительных кругов -------------------
            f"""
            CREATE TABLE IF NOT EXISTS `{WHEELS_TABLE}` (
                `Wheel_ID` INT NOT NULL,
                `Pos_Count` INT NULL,
                `test_date` DATETIME NULL,
                `clean_date` DATETIME NULL,
                `status` VARCHAR(64) NULL,
                `Status_stat` VARCHAR(64) NULL,
                PRIMARY KEY (`Wheel_ID`)
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb3
            """,
            # ------------------- привязка кругов к замерам -------------------
            f"""
            CREATE TABLE IF NOT EXISTS `{MEASURE_WHEELS_TABLE}` (
                `ID` INT NOT NULL AUTO_INCREMENT,
                `Measure_ID` INT NOT NULL,
                `Wheel_ID` INT NOT NULL,
                PRIMARY KEY (`ID`),
                UNIQUE KEY `mw_pair` (`Measure_ID`, `Wheel_ID`),
                KEY `mw_wheel` (`Wheel_ID`)
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb3
            """,
        ]
        try:
            with _engine().begin() as conn:
                for stmt in stmts:
                    conn.execute(text(stmt))
        except Exception as e:
            print(f'[measure_wheels] создание таблиц: {e}')
            return False
        _initialized = True
        return True


# ============================================================================
#                         Разбор ввода оператора
# ============================================================================

def parse_wheel_ids(value) -> list:
    """Разбор строки оператора в список номеров кругов (целые числа).

    Разделители - запятая, точка с запятой, пробел/перевод строки:
    «12, 14» или «12 14» -> [12, 14]. Нецелые и отрицательные токены
    пропускаются, дубликаты убираются, порядок сохраняется.
    Список на входе принимается как есть (только целые > 0).
    """
    if value is None:
        return []
    if isinstance(value, (list, tuple, set)):
        result = []
        for item in value:
            if isinstance(item, bool):
                continue
            if isinstance(item, int):
                wid = item
            elif isinstance(item, str):
                try:
                    wid = int(item.strip())
                except ValueError:
                    continue
            else:
                # float и прочие типы не являются номером круга
                continue
            if wid > 0 and wid not in result:
                result.append(wid)
        return result

    tokens = _SPLIT_RE.split(str(value).strip())
    result = []
    for token in tokens:
        if not token:
            continue
        try:
            wid = int(token)
        except ValueError:
            continue
        if wid > 0 and wid not in result:
            result.append(wid)
    return result


# ============================================================================
#                        Привязка кругов к замеру
# ============================================================================

def register_wheels(wheel_ids) -> int:
    """Добавить новые Wheel_ID в справочник wheels (INSERT IGNORE).

    Сервисные поля (Pos_Count, test_date, clean_date, status,
    Status_stat) остаются NULL - их заполняет ответственный за круги.
    Возвращает число переданных номеров (включая уже существовавшие).
    """
    ids = parse_wheel_ids(wheel_ids)
    if not ids:
        return 0
    if not ensure_wheels_tables():
        return 0
    try:
        with _engine().begin() as conn:
            conn.execute(
                text(f'INSERT IGNORE INTO `{WHEELS_TABLE}` (`Wheel_ID`) '
                     'VALUES (:wid)'),
                [{'wid': int(wid)} for wid in ids])
    except Exception as e:
        print(f'[measure_wheels] register_wheels: {e}')
        return 0
    return len(ids)


def save_measure_wheels(measure_id, wheel_ids) -> int:
    """Привязать круги к замеру и зарегистрировать их в справочнике.

    Measure_ID | Wheel_ID1, Wheel_ID2... - каждый круг отдельной строкой
    в measure_wheels; пара (Measure_ID, Wheel_ID) уникальна, повторная
    запись (например, повторный импорт QCC) дублей не создаёт.

    Если номер круга не внесён (пустой ввод) - в таблицу ничего
    не добавляется (возврат 0). Возвращает число привязанных кругов.
    """
    ids = parse_wheel_ids(wheel_ids)
    if not ids:
        return 0
    try:
        mid = int(measure_id)
    except (TypeError, ValueError):
        print(f'[measure_wheels] save_measure_wheels: Measure_ID '
              f'не число: {measure_id!r}')
        return 0
    if mid <= 0:
        return 0

    if not ensure_wheels_tables():
        return 0

    # новый Wheel_ID появляется в справочнике при первом использовании
    register_wheels(ids)

    try:
        with _engine().begin() as conn:
            conn.execute(
                text(f'INSERT IGNORE INTO `{MEASURE_WHEELS_TABLE}` '
                     '(`Measure_ID`, `Wheel_ID`) VALUES (:mid, :wid)'),
                [{'mid': mid, 'wid': int(wid)} for wid in ids])
    except Exception as e:
        print(f'[measure_wheels] save_measure_wheels: {e}')
        return 0
    return len(ids)


def get_measure_wheels(measure_id) -> list:
    """Номера кругов, привязанных к замеру (по возрастанию Wheel_ID)."""
    try:
        mid = int(measure_id)
    except (TypeError, ValueError):
        return []
    if not ensure_wheels_tables():
        return []
    try:
        with _engine().begin() as conn:
            rows = conn.execute(
                text(f'SELECT `Wheel_ID` FROM `{MEASURE_WHEELS_TABLE}` '
                     'WHERE `Measure_ID` = :mid ORDER BY `Wheel_ID`'),
                {'mid': mid}).fetchall()
        return [int(r[0]) for r in rows]
    except Exception as e:
        print(f'[measure_wheels] get_measure_wheels: {e}')
        return []


def get_wheel_info(wheel_id) -> Optional[dict]:
    """Строка справочника wheels по номеру круга (или None)."""
    try:
        wid = int(wheel_id)
    except (TypeError, ValueError):
        return None
    if not ensure_wheels_tables():
        return None
    try:
        with _engine().begin() as conn:
            row = conn.execute(
                text(f'SELECT `Wheel_ID`, `Pos_Count`, `test_date`, '
                     '`clean_date`, `status`, `Status_stat` '
                     'FROM `{WHEELS_TABLE}` WHERE `Wheel_ID` = :wid'),
                {'wid': wid}).fetchone()
        if row is None:
            return None
        return {
            'Wheel_ID': row[0], 'Pos_Count': row[1], 'test_date': row[2],
            'clean_date': row[3], 'status': row[4], 'Status_stat': row[5],
        }
    except Exception as e:
        print(f'[measure_wheels] get_wheel_info: {e}')
        return None
