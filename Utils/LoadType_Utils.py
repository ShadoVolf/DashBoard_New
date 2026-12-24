"""Выбор колонки частоты ТЧХ (F или FL) по типу измерения спецификации.

Эталон поведения - Temperature_Measure:
    MEASURE_DATA.LoadType_Dict (measure_data_class.py) + add_f_25
    (Make_Measure.py): для PHYSICAL температурная кривая считается от
    нагрузочного резонанса (Fl_ppm -> колонка FL таблицы psidatatemp),
    для остальных режимов - от последовательного (Fs_ppm -> колонка F).

Нормализация сырых значений specification.LoadType - как в replace-словарях
Load_Data.get_resonator_spc_psi_data и Make_Measure:
    'Series' -> SERIES, 'EqReact' -> EQREACT, 'Physical'/'Phisical' -> PHYSICAL,
    'Saunders (FR+FL)' -> EQREACT, 'Saunders(FR)' -> SERIES,
    'Saunders(FL)' -> PHYSICAL, '0' -> SERIES.
"""
import pandas as pd

# Канонические режимы, при которых ТЧХ считается от частоты нагрузочного
# резонанса FL (физическая нагрузочная ёмкость).
_PHYSICAL_LOAD_TYPES = {'PHYSICAL'}

# Нормализация LoadType из БД (case-insensitive, как в Temperature_Measure).
_LOAD_TYPE_CANON = {
    'series': 'SERIES',
    '0': 'SERIES',
    'none': 'SERIES',
    'null': 'SERIES',
    '': 'SERIES',
    'eqreact': 'EQREACT',
    'saunders (fr+fl)': 'EQREACT',
    'saunders(fr+fl)': 'EQREACT',
    'saunders (fr)': 'SERIES',
    'saunders(fr)': 'SERIES',
    'physical': 'PHYSICAL',
    'phisical': 'PHYSICAL',   # распространённая опечатка в старых справочниках
    'saunders (fl)': 'PHYSICAL',
    'saunders(fl)': 'PHYSICAL',
    'numerical': 'NUMERICAL',
}


def normalize_load_type(load_type) -> str:
    """Сырое specification.LoadType -> каноническое SERIES/EQREACT/PHYSICAL/NUMERICAL.

    Неизвестные значения возвращаются в верхнем регистре как есть:
    нейтральное поведение совпадает с Temperature_Measure, где режимы вне
    LoadType_Dict не обрабатываются особо.
    """
    s = str(load_type or '').strip()
    canon = _LOAD_TYPE_CANON.get(s.lower())
    if canon is not None:
        return canon
    return s.upper()


def uses_loaded_frequency(load_type) -> bool:
    """True, если ТЧХ измерения считается от нагрузочного резонанса FL.

    Режим PHYSICAL (включая написания 'Physical', 'Phisical',
    'Saunders(FL)') - физическая нагрузочная ёмкость.
    """
    return normalize_load_type(load_type) in _PHYSICAL_LOAD_TYPES


def _column_has_data(df: pd.DataFrame, col: str) -> bool:
    """Есть ли в колонке хотя бы одно числовое значение."""
    try:
        return bool(pd.to_numeric(df[col], errors='coerce').notna().any())
    except (KeyError, TypeError, ValueError):
        return False


def _find_col(df: pd.DataFrame, candidates) -> str | None:
    """Первый существующий в df вариант имени колонки."""
    cols = list(getattr(df, 'columns', []))
    for c in candidates:
        if c in cols:
            return c
    return None


def pick_frequency_column(df: pd.DataFrame,
                          load_type,
                          f_candidates=('F', 'Fs', 'FS'),
                          fl_candidates=('FL', 'Fl')) -> tuple:
    """Колонка частотной кривой ТЧХ в таблице температур psidatatemp.

    Для PHYSICAL берётся FL (нагрузочный резонанс); если колонки FL нет
    или она пустая - фолбэк на F с пометкой. Для остальных режимов - F
    (как раньше); если F отсутствует, но есть FL - фолбэк на FL.

    Возвращает (column, note):
        column - имя колонки в df либо None, если частотных колонок нет;
        note   - '' или короткое пояснение о выборе/фолбэке (для лога).
    """
    f_col = _find_col(df, f_candidates)
    fl_col = _find_col(df, fl_candidates)

    if not uses_loaded_frequency(load_type):
        if f_col is not None:
            return f_col, ''
        return fl_col, 'нет F -> FL'

    # PHYSICAL: нужна колонка FL
    if fl_col is not None and _column_has_data(df, fl_col):
        return fl_col, 'physical: кривая ТЧХ по FL (нагрузочный резонанс)'
    if fl_col is not None:
        return f_col, 'physical: колонка FL пуста -> фолбэк на F'
    return f_col, 'physical: колонки FL нет в данных -> фолбэк на F'
