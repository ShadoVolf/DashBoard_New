"""Дата изготовления по маркировке (таблица marker) -> psidata.MakeDate.

Логика:
  * в таблице marker хранятся диапазоны номеров: Begin..End для каждой МСК,
    вместе с датой изготовления (колонки Month и Year);
  * для номера резонатора ищем строку marker, у которой
    Begin <= номер <= End (сравнение по цифровой части номера);
  * дата изготовления формируется как Месяц.Год (ММ.ГГГГ, например 11.2026)
    и записывается в колонку MakeDate таблицы psidata отдельно
    для каждого резонатора;
  * MakeDate1 (дата перепроверки) не затрагивается.
"""
import bisect
import re

import pandas as pd
from sqlalchemy import bindparam, text

from .Protocol_Data import _engine

_NOT_DIGITS_RE = re.compile(r'\D')

# Кэш диапазонов marker на время работы приложения (таблица меняется редко).
_marker_ranges_cache: list | None = None


def _digits_to_int(s) -> int | None:
    """'JN4450' / '4450' / 'JN-4450' -> 4450; без цифр -> None."""
    digits = _NOT_DIGITS_RE.sub('', str(s or ''))
    return int(digits) if digits else None


def load_marker_ranges(force_reload: bool = False) -> list[tuple[int, int, str]]:
    """Диапазоны маркировки из таблицы marker.

    Возвращает список кортежей (begin_int, end_int, 'ММ.ГГГГ'),
    отсортированный по begin_int. Строки без цифр в Begin/End или
    с нулевыми Month/Year пропускаются. Результат кэшируется;
    force_reload=True заставляет перечитать БД.
    """
    global _marker_ranges_cache
    if _marker_ranges_cache is not None and not force_reload:
        return _marker_ranges_cache

    engine = _engine()
    df = pd.read_sql(
        text("SELECT `Begin`, `End`, `Month`, `Year` FROM `marker`"), engine)
    ranges: list[tuple[int, int, str]] = []
    if df is not None and not df.empty:
        for _, r in df.iterrows():
            b = _digits_to_int(r.get('Begin'))
            e = _digits_to_int(r.get('End'))
            try:
                month = int(float(r.get('Month') or 0))
                year = int(float(r.get('Year') or 0))
            except (TypeError, ValueError):
                continue
            if b is None or e is None or month <= 0 or year <= 0:
                continue
            if e < b:
                b, e = e, b
            ranges.append((b, e, f"{month:02d}.{year}"))
    ranges.sort(key=lambda t: t[0])
    _marker_ranges_cache = ranges
    print(f"[Protocol_MarkerDates] загружено диапазонов marker: {len(ranges)}")
    return ranges


def _find_date_in_ranges(num: int, ranges: list, starts: list) -> str | None:
    """Ищет диапазон Begin <= num <= End (бисекция по starts).

    Диапазоны могут пересекаться — кандидаты проверяются в порядке
    убывания Begin, пока End < num.
    """
    idx = bisect.bisect_right(starts, num) - 1
    while idx >= 0:
        b, e, date_str = ranges[idx]
        if b <= num <= e:
            return date_str
        if e < num:
            break
        idx -= 1
    return None


def find_marker_date_for_number(number,
                                ranges: list | None = None) -> str | None:
    """Дата изготовления 'ММ.ГГГГ' для одного номера по маркировке."""
    if ranges is None:
        ranges = load_marker_ranges()
    num = _digits_to_int(number)
    if num is None or not ranges:
        return None
    starts = [t[0] for t in ranges]
    return _find_date_in_ranges(num, ranges, starts)


def _ensure_makedate_column(engine) -> None:
    """Гарантирует наличие колонки MakeDate в psidata (ALTER, autocommit)."""
    try:
        from sqlalchemy import inspect as _sa_inspect
        insp = _sa_inspect(engine)
        cols = {c['name'].lower() for c in insp.get_columns('psidata')}
        if 'makedate' not in cols:
            with engine.connect().execution_options(
                    isolation_level="AUTOCOMMIT") as conn:
                conn.execute(text(
                    "ALTER TABLE `psidata` "
                    "ADD COLUMN `MakeDate` VARCHAR(50) NULL"))
            print("[Protocol_MarkerDates] добавлена колонка psidata.MakeDate")
    except Exception as e:
        print(f"[Protocol_MarkerDates] ensure MakeDate: {e}")


def update_psidata_make_date_from_marker(measure_id: int, numbers: list,
                                         ranges: list | None = None,
                                         ) -> tuple[int, list[str]]:
    """Обновляет MakeDate в psidata индивидуально по каждому номеру.

    Для каждого номера отдельно ищется строка marker, у которой
    Begin <= номер <= End, дата формируется как Месяц.Год (ММ.ГГГГ,
    например 11.2026) и записывается в psidata.MakeDate.
    MakeDate1 не затрагивается.

    ranges — заранее загруженный список из load_marker_ranges()
    (можно передать, чтобы не читать marker на каждый вызов).

    Возвращает (число обновлённых строк, [номера без даты в marker]).
    """
    if not measure_id or not numbers:
        return 0, []
    if ranges is None:
        ranges = load_marker_ranges()

    starts = [t[0] for t in ranges]
    by_date: dict[str, list[str]] = {}
    missing: list[str] = []
    for n in numbers:
        date_str = None
        num = _digits_to_int(n)
        if num is not None and starts:
            date_str = _find_date_in_ranges(num, ranges, starts)
        if date_str:
            by_date.setdefault(date_str, []).append(str(n))
        else:
            missing.append(str(n))

    engine = _engine()
    _ensure_makedate_column(engine)

    updated = 0
    if by_date:
        with engine.begin() as conn:
            for date_str, group in by_date.items():
                sql = text(
                    "UPDATE psidata SET `MakeDate` = :d "
                    "WHERE Measure_ID = :mid AND N IN :nums"
                ).bindparams(bindparam("nums", expanding=True))
                res = conn.execute(sql, {'d': date_str,
                                         'mid': int(measure_id),
                                         'nums': group})
                updated += int(res.rowcount or 0)
    return updated, missing
