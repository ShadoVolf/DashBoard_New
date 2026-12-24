"""Запись измерений нежелательных резонансов в БД.

Формат данных - тот же, что использует модуль Temperature_Measure
(см. Temperature_Measure/Save_To_mySql.py, Report_Export/spur_export.py):

* заголовок замера      - таблица psi_measure_id (новый Measure_ID);
* основные результаты   - таблица psidata (уровни нежелательных
                          резонансов в дБ: Rsp1..Rsp3, Spur);
* нежелательные резонансы - отдельная таблица psidata_spur
                          (строка на резонатор при одной температуре:
                           N, Temp, R, Spur_R_1..4, Spur_F_1..4).

Перед записью фактический состав колонок таблиц читается из
INFORMATION_SCHEMA (как в Virtual_Measure.Virtual_Data), поэтому
модуль устойчив к отличиям схемы на конкретном сервере.
"""
from __future__ import annotations

from typing import Optional

import pandas as pd
from sqlalchemy import Table, MetaData, text

from Options import get_shared_engine

# Колонки-первичные ключи, которые нельзя передавать во INSERT
_PK_COLUMNS = {'ID', 'id', 'RecordId', 'recordid'}

# Приложение-источник в psi_measure_id.Program_Type
PROGRAM_TYPE = 'Spur Import 1.0'

# ProtokolN в psi_measure_id (виден в списках замеров)
PROTOKOL_N = 'Нежелательные резонансы'


def _engine():
    return get_shared_engine()


# ============================================================================
#                         Справочники (для интерфейса)
# ============================================================================

def load_resonator_types() -> list:
    """Список типов резонаторов из справочника."""
    try:
        df = pd.read_sql('SELECT `Type` FROM ResonatorType', _engine())
        return df['Type'].dropna().tolist()
    except Exception as e:
        print(f'[Spur_Import] ResonatorType: {e}')
        return []


def load_specifications(resonator_type: str = '') -> list:
    """Спецификации по типу резонатора (или все, если тип не задан)."""
    try:
        if resonator_type:
            safe = str(resonator_type).replace("'", "''")
            df = pd.read_sql(
                "SELECT `Name` FROM specification "
                f"WHERE NameR = '{safe}' ORDER BY `Name`", _engine())
        else:
            df = pd.read_sql(
                'SELECT `Name` FROM specification ORDER BY `Name`', _engine())
        return df['Name'].dropna().tolist()
    except Exception as e:
        print(f'[Spur_Import] specification: {e}')
        return []


def load_spec_info(spc_name: str) -> dict:
    """Номинал и тип спецификации (NameR) по имени."""
    if not spc_name:
        return {}
    try:
        safe = str(spc_name).replace("'", "''")
        df = pd.read_sql(
            'SELECT `Name`, `NameR`, `Nominal` FROM specification '
            f"WHERE `Name` = '{safe}' LIMIT 1", _engine())
        if df.empty:
            return {}
        r = df.iloc[0]
        return {
            'name': r.get('Name'),
            'type': r.get('NameR'),
            'nominal': r.get('Nominal'),
        }
    except Exception as e:
        print(f'[Spur_Import] load_spec_info: {e}')
        return {}


def load_measure_ids(msk: str = '', limit: int = 200) -> list:
    """Список Measure_ID замеров (свежие первыми), опционально по МСК."""
    try:
        where = ''
        if msk:
            safe = str(msk).replace("'", "''")
            where = f"WHERE MSK = '{safe}' "
        df = pd.read_sql(
            'SELECT MeasureID, MSK, File, Program_Type FROM psi_measure_id '
            f"{where}ORDER BY MeasureID DESC LIMIT {int(limit)}", _engine())
        return df.to_dict('records')
    except Exception as e:
        print(f'[Spur_Import] load_measure_ids: {e}')
        return []


# ============================================================================
#                           Создание замера
# ============================================================================

def create_measure_id(msk: str, file_name: str, operator: str,
                      notes: str = '') -> Optional[int]:
    """Новый Measure_ID в psi_measure_id (заголовок замера).

    Возвращает ID или None при ошибке. Шаблон - Virtual_Measure.
    Virtual_Data.create_measure_id: реальные колонки таблицы
    определяются через autoload.
    """
    eng = _engine()
    try:
        tbl = Table('psi_measure_id', MetaData(), autoload_with=eng)
    except Exception as e:
        print(f'[Spur_Import] create_measure_id: таблица не загружена: {e}')
        return None

    col_names = {c.name for c in tbl.columns}
    values_full = {
        'MSK': msk or None,
        'File': file_name,
        'Operator': operator or None,
        'Program_Type': PROGRAM_TYPE,
        'ProtokolN': PROTOKOL_N,
        'Notes': notes or None,
    }
    values = {k: v for k, v in values_full.items() if k in col_names and v is not None}

    try:
        with eng.begin() as conn:
            res = conn.execute(tbl.insert().values(**values))
            pk = res.inserted_primary_key
            if pk and pk[0] is not None:
                new_id = int(pk[0])
            else:
                new_id = int(
                    conn.execute(text('SELECT LAST_INSERT_ID()')).scalar())
        if new_id <= 0:
            return None
        print(f'[Spur_Import] create_measure_id: ok, id={new_id}')
        return new_id
    except Exception as e:
        print(f'[Spur_Import] create_measure_id: {e}')
        return None


# ============================================================================
#                        Вставка строк в таблицы
# ============================================================================

def _table_columns(table: str) -> list:
    """Фактические колонки таблицы (кроме автоинкрементных ключей)."""
    eng = _engine()
    df = pd.read_sql(
        'SELECT COLUMN_NAME FROM INFORMATION_SCHEMA.COLUMNS '
        f"WHERE TABLE_NAME = '{table}' AND TABLE_SCHEMA = DATABASE() "
        'ORDER BY ORDINAL_POSITION', eng)
    return [c for c in df['COLUMN_NAME'].tolist() if c not in _PK_COLUMNS]


def insert_rows(rows: list, table: str) -> int:
    """INSERT строк в таблицу; возвращается число записанных строк.

    Строки - list[dict] (ключи = имена колонок). Записываются только
    существующие в таблице колонки; отсутствующие заполняются NULL.
    """
    if not rows:
        return 0
    eng = _engine()
    cols = _table_columns(table)
    if not cols:
        raise RuntimeError(f'Таблица {table} не найдена в БД')

    df = pd.DataFrame(rows)
    for c in cols:
        if c not in df.columns:
            df[c] = None
    df = df[cols]

    df.to_sql(table, eng, if_exists='append', index=False, method='multi')
    return len(df)


def insert_psidata_rows(rows: list) -> int:
    """Основные результаты замера (psidata)."""
    return insert_rows(rows, 'psidata')


def insert_psidata_spur_rows(rows: list) -> int:
    """Нежелательные резонансы (psidata_spur)."""
    return insert_rows(rows, 'psidata_spur')


# ============================================================================
#                     Обновление существующего замера
# ============================================================================

def delete_spur_rows(measure_id: int, serials: list, temp: float = 25.0) -> int:
    """Удаление прежних строк нежелательных резонансов.

    Повторный импорт не создаёт дублей: перед вставкой удаляются
    строки с тем же Measure_ID, серийным номером (N) и температурой.
    Тот же принцип, что в MeasureSQL/WriteBD (Saunders Spur).
    """
    if not serials:
        return 0
    eng = _engine()
    serials = [str(s).replace("'", "''") for s in serials if str(s).strip()]
    if not serials:
        return 0
    in_list = ', '.join(f"'{s}'" for s in serials)
    sql = (f'DELETE FROM psidata_spur WHERE Measure_ID = {int(measure_id)} '
           f'AND Temp = {float(temp)} AND N IN ({in_list})')
    try:
        with eng.begin() as conn:
            res = conn.execute(text(sql))
            return res.rowcount or 0
    except Exception as e:
        print(f'[Spur_Import] delete_spur_rows: {e}')
        return 0


def update_psidata_spur_fields(rows: list,
                               measure_id: int) -> int:
    """Обновление уровней нежелательных резонансов в psidata.

    Для каждой строки (dict с ключами N, Rsp1, Spur, Rsp2) выполняется
    UPDATE psidata SET Rsp1, Spur, Rsp2, Rsp3 WHERE Measure_ID AND N.
    Используется в режиме присоединения к существующему замеру.
    """
    if not rows:
        return 0
    eng = _engine()
    sql = ('UPDATE psidata SET Rsp1 = :rsp1, Spur = :spur, '
           'Rsp2 = :rsp2, Rsp3 = 0 '
           'WHERE Measure_ID = :mid AND N = :n')
    params = [
        {'rsp1': r.get('Rsp1', 0.0), 'spur': r.get('Spur', 0.0),
         'rsp2': r.get('Rsp2'), 'mid': int(measure_id), 'n': r.get('N')}
        for r in rows
    ]
    try:
        with eng.begin() as conn:
            conn.execute(text(sql), params)
        return len(params)
    except Exception as e:
        print(f'[Spur_Import] update_psidata_spur_fields: {e}')
        return 0


def fetch_measure_info(measure_id: int) -> dict:
    """Краткая информация о замере (МСК, файл) из psi_measure_id."""
    try:
        df = pd.read_sql(
            'SELECT MeasureID, MSK, File, Operator, Program_Type, ProtokolN '
            f'FROM psi_measure_id WHERE MeasureID = {int(measure_id)} '
            'LIMIT 1', _engine())
        if df.empty:
            return {}
        return df.iloc[0].to_dict()
    except Exception as e:
        print(f'[Spur_Import] fetch_measure_info: {e}')
        return {}
