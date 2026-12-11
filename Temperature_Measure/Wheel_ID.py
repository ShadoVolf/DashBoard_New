"""ID измерительного круга (Wheel_ID) — справочник и журнал замеров.

Измерительный круг — оснастка измерительной установки (карусель с
позициями под резонаторы). При обработке измерений оператор
опционально указывает ID круга: выбирает строку из справочника
(ПКМ по ячейке ID в таблице кругов) либо вводит номер вручную
(минимум 4 цифры).

Таблицы БД coordinator (создаются автоматически при первом
обращении, если их нет):

``measure_wheel_directory`` — справочник измерительных кругов
(колонки соответствуют таблице в окне выбора круга):

  ==============  =====================================
  Wheel_ID        ID (минимум 4 цифры), первичный ключ
  Setup_Type      Тип установки (например «ТЧХ2200»)
  Housing         Корпус
  Positions       Количество позиций
  Status          Статус (Годен / В ремонте / Очистка)
  Repair_Date     Дата ремонта (Очистки)
  Note            note — примечание
  ==============  =====================================

``measure_wheel_log`` — журнал замеров по кругам, заполняется при
сохранении результатов обработки в основную БД:

  ==========  ====================================================
  Measure_ID  идентификатор замера (psi_measure_id.Measure_ID)
  Wheel_ID    ID измерительного круга (NULL, если не указан)
  MSK         МСК замера
  Operator    Пользователь
  Date        Дата сохранения
  Spc         Спецификация
  Good        годных
  Bad         брак
  ==========  ====================================================
"""
from __future__ import annotations

import re

import pandas as pd
from sqlalchemy import text

from Options import get_shared_engine

# Справочник измерительных кругов
WHEEL_DIRECTORY_TABLE = 'measure_wheel_directory'
# Журнал замеров: Measure_ID | Wheel_ID | MSK | Пользователь | Дата
#                  | Spc | годных | брак
WHEEL_LOG_TABLE = 'measure_wheel_log'

# Колонки справочника в порядке таблицы окна выбора
WHEEL_DIRECTORY_COLUMNS = [
    'Setup_Type', 'Housing', 'Positions',
    'Wheel_ID', 'Status', 'Repair_Date', 'Note',
]

# Статусы круга в справочнике
WHEEL_STATUSES = ('Годен', 'В ремонте', 'Очистка')

# ID круга: минимум 4 цифры («ID (минимум 4 цифры)»)
_WHEEL_ID_RE = re.compile(r'^\d{4,}$')

_tables_ensured = False


def is_valid_wheel_id(value) -> bool:
    """True, если value — корректный ID круга (минимум 4 цифры)."""
    return bool(_WHEEL_ID_RE.fullmatch(str(value or '').strip()))


def normalize_wheel_id(value):
    """Нормализовать ввод оператора: убрать пробелы и не-цифры.

    Возвращает строку цифр или None, если цифр нет.
    """
    s = re.sub(r'[^\d]', '', str(value or ''))
    return s or None


def ensure_wheel_tables():
    """Создать таблицы справочника и журнала, если их ещё нет.

    Идемпотентно: один DDL на процесс, повторные вызовы — no-op.
    Ошибка DDL не должна ронять обработку измерений.
    """
    global _tables_ensured
    if _tables_ensured:
        return
    try:
        engine = get_shared_engine()
        with engine.begin() as conn:
            conn.execute(text(f"""
                CREATE TABLE IF NOT EXISTS `{WHEEL_DIRECTORY_TABLE}` (
                    `Wheel_ID`    VARCHAR(16)  NOT NULL,
                    `Setup_Type`  VARCHAR(64)  NULL,
                    `Housing`     VARCHAR(64)  NULL,
                    `Positions`   INT          NULL,
                    `Status`      VARCHAR(32)  NULL,
                    `Repair_Date` VARCHAR(32)  NULL,
                    `Note`        VARCHAR(255) NULL,
                    PRIMARY KEY (`Wheel_ID`)
                ) ENGINE=InnoDB DEFAULT CHARSET=utf8
            """.strip()))
            conn.execute(text(f"""
                CREATE TABLE IF NOT EXISTS `{WHEEL_LOG_TABLE}` (
                    `Measure_ID` INT          NOT NULL,
                    `Wheel_ID`   VARCHAR(16)  NULL,
                    `MSK`        VARCHAR(64)  NULL,
                    `Operator`   VARCHAR(128) NULL,
                    `Date`       VARCHAR(32)  NULL,
                    `Spc`        VARCHAR(255) NULL,
                    `Good`       INT          NULL,
                    `Bad`        INT          NULL,
                    PRIMARY KEY (`Measure_ID`)
                ) ENGINE=InnoDB DEFAULT CHARSET=utf8
            """.strip()))
        _tables_ensured = True
    except Exception as e:
        print(f'[Wheel_ID] ensure_wheel_tables: {e}')


def get_wheel_directory(setup_type=None) -> pd.DataFrame:
    """Справочник измерительных кругов.

    setup_type — необязательный фильтр «Тип установки». Возвращает
    DataFrame с колонками WHEEL_DIRECTORY_COLUMNS (пустой при ошибке).
    """
    ensure_wheel_tables()
    try:
        engine = get_shared_engine()
        cond = ''
        params = {}
        if setup_type:
            cond = ' WHERE `Setup_Type` = :st'
            params['st'] = str(setup_type)
        df = pd.read_sql(
            text(f'SELECT {", ".join(f"`{c}`" for c in WHEEL_DIRECTORY_COLUMNS)}'
                 f' FROM `{WHEEL_DIRECTORY_TABLE}`{cond}'
                 f' ORDER BY `Wheel_ID`'),
            engine, params=params,
        )
        return df
    except Exception as e:
        print(f'[Wheel_ID] get_wheel_directory: {e}')
        return pd.DataFrame(columns=WHEEL_DIRECTORY_COLUMNS)


def add_wheel_record(setup_type, housing, positions, wheel_id,
                     status, repair_date, note):
    """Добавить/обновить круг в справочнике.

    Возвращает (ok: bool, message: str). Существующий Wheel_ID
    обновляется (ON DUPLICATE KEY UPDATE).
    """
    wheel_id = normalize_wheel_id(wheel_id)
    if not wheel_id:
        return False, 'ID круга обязателен'
    if not is_valid_wheel_id(wheel_id):
        return False, 'ID круга — минимум 4 цифры'

    ensure_wheel_tables()
    try:
        pos = None
        if str(positions or '').strip():
            pos = int(re.sub(r'[^\d]', '', str(positions)) or 0) or None
        engine = get_shared_engine()
        with engine.begin() as conn:
            conn.execute(
                text(f"""
                    INSERT INTO `{WHEEL_DIRECTORY_TABLE}`
                        (`Wheel_ID`, `Setup_Type`, `Housing`, `Positions`,
                         `Status`, `Repair_Date`, `Note`)
                    VALUES (:wid, :st, :hs, :pos, :stat, :rd, :note)
                    ON DUPLICATE KEY UPDATE
                        `Setup_Type` = :st, `Housing` = :hs,
                        `Positions` = :pos, `Status` = :stat,
                        `Repair_Date` = :rd, `Note` = :note
                """.strip()),
                {
                    'wid': wheel_id,
                    'st': str(setup_type or '') or None,
                    'hs': str(housing or '') or None,
                    'pos': pos,
                    'stat': str(status or '') or None,
                    'rd': str(repair_date or '') or None,
                    'note': str(note or '') or None,
                },
            )
        return True, f'Круг {wheel_id} сохранён в справочнике'
    except Exception as e:
        print(f'[Wheel_ID] add_wheel_record: {e}')
        return False, f'Ошибка сохранения: {e}'


def save_wheel_measure_log(measure_id, wheel_id, msk, operator, date,
                           spc, good, bad):
    """Записать строку журнала замеров по кругу.

    Measure_ID | Wheel_ID | MSK | Пользователь | Дата | Spc | годных
    | брак. Повторное сохранение того же замера обновляет строку
    (ON DUPLICATE KEY UPDATE по Measure_ID), поэтому журнал не
    дублируется при повторной обработке слота.

    Возвращает (ok: bool, message: str).
    """
    if measure_id is None:
        return False, 'measure_id не задан'
    wheel_id = normalize_wheel_id(wheel_id)
    if wheel_id and not is_valid_wheel_id(wheel_id):
        return False, 'ID круга — минимум 4 цифры'

    ensure_wheel_tables()
    try:
        engine = get_shared_engine()
        with engine.begin() as conn:
            conn.execute(
                text(f"""
                    INSERT INTO `{WHEEL_LOG_TABLE}`
                        (`Measure_ID`, `Wheel_ID`, `MSK`, `Operator`,
                         `Date`, `Spc`, `Good`, `Bad`)
                    VALUES (:mid, :wid, :msk, :op, :dt, :spc, :good, :bad)
                    ON DUPLICATE KEY UPDATE
                        `Wheel_ID` = :wid, `MSK` = :msk,
                        `Operator` = :op, `Date` = :dt, `Spc` = :spc,
                        `Good` = :good, `Bad` = :bad
                """.strip()),
                {
                    'mid': int(measure_id),
                    'wid': wheel_id,
                    'msk': str(msk) if msk else None,
                    'op': str(operator or '') or None,
                    'dt': str(date or '') or None,
                    'spc': str(spc or '') or None,
                    'good': int(good or 0),
                    'bad': int(bad or 0),
                },
            )
        return True, (f'Журнал кругов: замер {measure_id}'
                      + (f', круг {wheel_id}' if wheel_id else ''))
    except Exception as e:
        print(f'[Wheel_ID] save_wheel_measure_log: {e}')
        return False, f'Ошибка записи журнала: {e}'
