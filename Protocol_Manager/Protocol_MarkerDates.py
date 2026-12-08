"""Дата изготовления по маркировке (таблица marker / msk_rk) -> psidata.MakeDate.

Логика подбора:
  * Номер резонатора и границы диапазона Begin..End разбираются на
    нормализованный префикс серии и числовую часть: (prefix, number).
    Например: 'JN4450' -> ('JN', 4450), 'AB-0120' -> ('AB', 120).
    Это исключает ложные совпадения между разными сериями маркировки.
  * Для номера ищутся все строки таблицы marker с тем же префиксом,
    у которых begin_num <= number <= end_num (без досрочного обрыва
    при пересекающихся или вложенных интервалах).
  * Базовый режим (use_launch_date=False):
    дата формируется как Месяц.Год (ММ.ГГГГ, например 11.2026) из
    колонок Month и Year таблицы marker.
  * Режим по дате запуска (use_launch_date=True):
    сначала по таблице marker определяется МСК (колонка MSK), затем по
    таблице msk_rk (мскРеал / мск) берётся значение колонки `дата запуска`
    и форматируется как ДД.ММ.ГГГГ (например 14.11.2025).
  * MakeDate1 (дата перепроверки) при автоподборе не затрагивается.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
import re
import pandas as pd
from sqlalchemy import bindparam, text

from .Protocol_Data import _engine


_SPLIT_NUM_RE = re.compile(r'^(.*?)(\d+)$')
_PREFIX_CLEAN_RE = re.compile(r'[\s\-_./]+')


@dataclass(frozen=True)
class MarkerRange:
    msk: str
    prefix: str
    begin_num: int
    end_num: int
    begin_raw: str
    end_raw: str
    month: int
    year: int
    marker_date: str | None


@dataclass(frozen=True)
class MarkerMatchDetail:
    number: str
    prefix: str | None
    num_value: int | None
    msk: str | None
    date_str: str | None
    status: str  # 'matched' | 'ambiguous' | 'not_found' | 'no_date' | 'no_launch_date' | 'invalid_number'
    conflict_msks: tuple[str, ...] = ()
    note: str = ""


# Кэш диапазонов marker и дат запуска msk_rk на время сеанса.
_marker_ranges_cache: list[MarkerRange] | None = None
_marker_by_prefix_cache: dict[str, list[MarkerRange]] | None = None
_launch_dates_cache: dict[str, str] | None = None


def _clean_prefix(raw_prefix: str) -> str:
    return _PREFIX_CLEAN_RE.sub('', raw_prefix or '').upper()


def split_marker_number(value) -> tuple[str, int] | None:
    """Разбирает номер маркировки на (prefix, int_value).

    Примеры:
      'JN4450'   -> ('JN', 4450)
      'jn-0450'  -> ('JN', 450)
      '4450'     -> ('', 4450)
      '2А0150'   -> ('2А', 150)
      'ABC'      -> None
    """
    s = str(value or '').strip()
    if not s:
        return None
    m = _SPLIT_NUM_RE.match(s)
    if not m:
        return None
    prefix = _clean_prefix(m.group(1))
    try:
        num = int(m.group(2))
    except ValueError:
        return None
    return prefix, num


def _digits_to_int(s) -> int | None:
    """Совместимый хелпер: возвращает только числовую часть номера."""
    parsed = split_marker_number(s)
    return parsed[1] if parsed is not None else None


def _rebuild_prefix_index(ranges: list[MarkerRange]) -> dict[str, list[MarkerRange]]:
    by_prefix: dict[str, list[MarkerRange]] = {}
    for r in ranges:
        by_prefix.setdefault(r.prefix, []).append(r)
    for bucket in by_prefix.values():
        bucket.sort(key=lambda item: (item.begin_num, item.end_num - item.begin_num))
    return by_prefix


def load_marker_ranges(force_reload: bool = False) -> list[MarkerRange]:
    """Загружает диапазоны маркировки (MSK, Begin, End, Month, Year) из marker.

    Строки с пустым/нулевым Month или Year сохраняются, чтобы их можно было
    использовать для определения MSK в режиме «По дате запуска».
    """
    global _marker_ranges_cache, _marker_by_prefix_cache
    if _marker_ranges_cache is not None and not force_reload:
        return _marker_ranges_cache

    engine = _engine()
    df = pd.read_sql(
        text("SELECT `MSK`, `Begin`, `End`, `Month`, `Year` FROM `marker`"),
        engine,
    )
    ranges: list[MarkerRange] = []
    if df is not None and not df.empty:
        for _, r in df.iterrows():
            raw_b = str(r.get('Begin') or '').strip()
            raw_e = str(r.get('End') or '').strip()
            pb = split_marker_number(raw_b)
            pe = split_marker_number(raw_e)
            if pb is None or pe is None:
                continue

            b_prefix, b_num = pb
            e_prefix, e_num = pe
            if b_prefix and not e_prefix:
                e_prefix = b_prefix
            elif e_prefix and not b_prefix:
                b_prefix = e_prefix
            elif b_prefix != e_prefix:
                # Диапазон с разными буквенными сериями некорректен — пропускаем
                continue

            if e_num < b_num:
                b_num, e_num = e_num, b_num

            try:
                month = int(float(r.get('Month') or 0))
            except (TypeError, ValueError):
                month = 0
            try:
                year = int(float(r.get('Year') or 0))
            except (TypeError, ValueError):
                year = 0

            marker_date = (
                f"{month:02d}.{year}"
                if 1 <= month <= 12 and year > 0
                else None
            )
            msk = str(r.get('MSK') or '').strip()

            ranges.append(
                MarkerRange(
                    msk=msk,
                    prefix=b_prefix,
                    begin_num=b_num,
                    end_num=e_num,
                    begin_raw=raw_b,
                    end_raw=raw_e,
                    month=month,
                    year=year,
                    marker_date=marker_date,
                )
            )

    _marker_ranges_cache = ranges
    _marker_by_prefix_cache = _rebuild_prefix_index(ranges)
    print(f"[Protocol_MarkerDates] загружено диапазонов marker: {len(ranges)}")
    return ranges


def _format_launch_date(raw) -> str | None:
    """Форматирует значение `дата запуска` из msk_rk в 'ДД.ММ.ГГГГ'."""
    if raw is None:
        return None
    try:
        if pd.isna(raw):
            return None
    except (TypeError, ValueError):
        pass

    if isinstance(raw, pd.Timestamp):
        return raw.strftime("%d.%m.%Y")
    if isinstance(raw, datetime):
        return raw.strftime("%d.%m.%Y")
    if isinstance(raw, date):
        return raw.strftime("%d.%m.%Y")

    s = str(raw).strip()
    if not s or s.startswith('0000-00-00') or s == '00-00-0000':
        return None

    for fmt in (
        "%Y-%m-%d %H:%M:%S.%f",
        "%Y-%m-%d %H:%M:%S",
        "%Y-%m-%d",
        "%d.%m.%Y",
        "%d-%m-%Y",
        "%d/%m/%Y",
    ):
        try:
            return datetime.strptime(s, fmt).strftime("%d.%m.%Y")
        except ValueError:
            continue

    try:
        dt = pd.to_datetime(s, dayfirst=True, errors='coerce')
        if pd.notna(dt):
            return dt.strftime("%d.%m.%Y")
    except Exception:
        pass
    return None


def load_msk_launch_dates(force_reload: bool = False) -> dict[str, str]:
    """Загружает даты запуска из таблицы msk_rk.

    Возвращает словарь {ключ_мск: 'ДД.ММ.ГГГГ'}, индексированный по
    точному и нижнерегистровому значению `мскРеал` (приоритетно) и `мск`.
    """
    global _launch_dates_cache
    if _launch_dates_cache is not None and not force_reload:
        return _launch_dates_cache

    engine = _engine()
    df = pd.read_sql(
        text("SELECT `мскРеал`, `мск`, `дата запуска` FROM `msk_rk`"),
        engine,
    )
    mapping: dict[str, str] = {}
    fallback_mapping: dict[str, str] = {}

    if df is not None and not df.empty:
        for _, r in df.iterrows():
            date_str = _format_launch_date(r.get('дата запуска'))
            if not date_str:
                continue
            msk_real = str(r.get('мскРеал') or '').strip()
            msk_short = str(r.get('мск') or '').strip()
            if msk_real:
                mapping.setdefault(msk_real, date_str)
                mapping.setdefault(msk_real.lower(), date_str)
            if msk_short:
                fallback_mapping.setdefault(msk_short, date_str)
                fallback_mapping.setdefault(msk_short.lower(), date_str)

    # Сначала приоритет мскРеал, затем дополняем коротким мск
    for k, v in fallback_mapping.items():
        mapping.setdefault(k, v)

    _launch_dates_cache = mapping
    print(f"[Protocol_MarkerDates] загружено дат запуска msk_rk: {len(mapping)}")
    return mapping


def clear_marker_dates_cache() -> None:
    """Сбрасывает кэш таблиц marker и msk_rk."""
    global _marker_ranges_cache, _marker_by_prefix_cache, _launch_dates_cache
    _marker_ranges_cache = None
    _marker_by_prefix_cache = None
    _launch_dates_cache = None


def _get_prefix_index(ranges: list[MarkerRange]) -> dict[str, list[MarkerRange]]:
    if ranges is _marker_ranges_cache and _marker_by_prefix_cache is not None:
        return _marker_by_prefix_cache
    return _rebuild_prefix_index(ranges)


def _lookup_launch_date(msk: str, launch_dates: dict[str, str]) -> str | None:
    key = (msk or '').strip()
    if not key:
        return None
    return launch_dates.get(key) or launch_dates.get(key.lower())


def resolve_marker_detail(
    number,
    ranges: list[MarkerRange] | None = None,
    by_prefix: dict[str, list[MarkerRange]] | None = None,
    use_launch_date: bool = False,
    launch_dates: dict[str, str] | None = None,
) -> MarkerMatchDetail:
    """Подбирает МСК и дату изготовления для одного номера с полной диагностикой."""
    num_text = str(number or '').strip()
    parsed = split_marker_number(num_text)
    if parsed is None:
        return MarkerMatchDetail(
            number=num_text,
            prefix=None,
            num_value=None,
            msk=None,
            date_str=None,
            status='invalid_number',
            note='Некорректный формат номера',
        )

    prefix, num_val = parsed
    if ranges is None:
        ranges = load_marker_ranges()
    if by_prefix is None:
        by_prefix = _get_prefix_index(ranges)
    if use_launch_date and launch_dates is None:
        launch_dates = load_msk_launch_dates()

    bucket = by_prefix.get(prefix, [])
    hits: list[MarkerRange] = []
    for r in bucket:
        if r.begin_num > num_val:
            break
        if r.begin_num <= num_val <= r.end_num:
            hits.append(r)

    if not hits:
        return MarkerMatchDetail(
            number=num_text,
            prefix=prefix,
            num_value=num_val,
            msk=None,
            date_str=None,
            status='not_found',
            note=f"Нет диапазона в marker для серии '{prefix or '-'}'",
        )

    # Самый узкий диапазон первым, при равенстве — с заполненной датой
    if use_launch_date:
        assert launch_dates is not None
        hits.sort(
            key=lambda r: (
                0 if _lookup_launch_date(r.msk, launch_dates) else 1,
                r.end_num - r.begin_num,
                r.begin_num,
            )
        )
    else:
        hits.sort(
            key=lambda r: (
                0 if r.marker_date else 1,
                r.end_num - r.begin_num,
                r.begin_num,
            )
        )

    chosen = hits[0]
    unique_msks = tuple(dict.fromkeys(h.msk or f"{h.begin_raw}..{h.end_raw}" for h in hits))
    is_ambiguous = len(unique_msks) > 1

    if use_launch_date:
        assert launch_dates is not None
        date_str = _lookup_launch_date(chosen.msk, launch_dates)
        if not date_str:
            return MarkerMatchDetail(
                number=num_text,
                prefix=prefix,
                num_value=num_val,
                msk=chosen.msk or None,
                date_str=None,
                status='no_launch_date',
                conflict_msks=unique_msks if is_ambiguous else (),
                note=f"МСК '{chosen.msk}' найдена в marker, но дата запуска в msk_rk не задана",
            )
    else:
        date_str = chosen.marker_date
        if not date_str:
            return MarkerMatchDetail(
                number=num_text,
                prefix=prefix,
                num_value=num_val,
                msk=chosen.msk or None,
                date_str=None,
                status='no_date',
                conflict_msks=unique_msks if is_ambiguous else (),
                note=f"МСК '{chosen.msk}' найдена в marker, но Month/Year не заданы",
            )

    if is_ambiguous:
        return MarkerMatchDetail(
            number=num_text,
            prefix=prefix,
            num_value=num_val,
            msk=chosen.msk or None,
            date_str=date_str,
            status='ambiguous',
            conflict_msks=unique_msks,
            note=f"Пересечение диапазонов МСК: {', '.join(unique_msks)}",
        )

    return MarkerMatchDetail(
        number=num_text,
        prefix=prefix,
        num_value=num_val,
        msk=chosen.msk or None,
        date_str=date_str,
        status='matched',
        note=f"{chosen.begin_raw}..{chosen.end_raw}",
    )


def find_marker_date_for_number(
    number,
    ranges: list[MarkerRange] | None = None,
    use_launch_date: bool = False,
    launch_dates: dict[str, str] | None = None,
) -> str | None:
    """Дата изготовления для одного номера ('ММ.ГГГГ' или 'ДД.ММ.ГГГГ' из msk_rk)."""
    detail = resolve_marker_detail(
        number,
        ranges=ranges,
        use_launch_date=use_launch_date,
        launch_dates=launch_dates,
    )
    return detail.date_str


def resolve_make_dates_preview(
    numbers: list,
    ranges: list[MarkerRange] | None = None,
    use_launch_date: bool = False,
    launch_dates: dict[str, str] | None = None,
    force_reload: bool = False,
) -> list[MarkerMatchDetail]:
    """Формирует предпросмотр подбора дат для списка номеров без записи в БД."""
    if not numbers:
        return []
    if ranges is None or force_reload:
        ranges = load_marker_ranges(force_reload=force_reload)
    by_prefix = _get_prefix_index(ranges)
    if use_launch_date and (launch_dates is None or force_reload):
        launch_dates = load_msk_launch_dates(force_reload=force_reload)

    return [
        resolve_marker_detail(
            n,
            ranges=ranges,
            by_prefix=by_prefix,
            use_launch_date=use_launch_date,
            launch_dates=launch_dates,
        )
        for n in numbers
    ]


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


def update_psidata_make_date_from_marker(
    measure_id: int,
    numbers: list,
    ranges: list[MarkerRange] | None = None,
    use_launch_date: bool = False,
    launch_dates: dict[str, str] | None = None,
) -> tuple[int, list[str]]:
    """Обновляет MakeDate в psidata индивидуально по каждому номеру.

    Для каждого номера:
      * при use_launch_date=False: ищется строка marker (префикс + Begin..End),
        дата формируется как Month.Year (ММ.ГГГГ);
      * при use_launch_date=True: по таблице marker определяется MSK,
        а дата берётся из msk_rk.`дата запуска` (ДД.ММ.ГГГГ).
    MakeDate1 не затрагивается.
    Возвращает (число обновлённых строк, [номера без даты]).
    """
    updated, missing, _ = apply_marker_make_dates_detailed(
        measure_id,
        numbers,
        ranges=ranges,
        use_launch_date=use_launch_date,
        launch_dates=launch_dates,
    )
    return updated, missing


def apply_marker_make_dates_detailed(
    measure_id: int,
    numbers: list,
    ranges: list[MarkerRange] | None = None,
    use_launch_date: bool = False,
    launch_dates: dict[str, str] | None = None,
) -> tuple[int, list[str], list[MarkerMatchDetail]]:
    """Обновляет MakeDate в psidata и возвращает (updated, missing, details)."""
    if not measure_id or not numbers:
        return 0, [], []

    details = resolve_make_dates_preview(
        numbers,
        ranges=ranges,
        use_launch_date=use_launch_date,
        launch_dates=launch_dates,
    )

    by_date: dict[str, list[str]] = {}
    missing: list[str] = []
    for raw_n, d in zip(numbers, details):
        if d.date_str:
            by_date.setdefault(d.date_str, []).append(str(raw_n))
        else:
            missing.append(str(raw_n))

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
                res = conn.execute(sql, {
                    'd': date_str,
                    'mid': int(measure_id),
                    'nums': group,
                })
                updated += int(res.rowcount or 0)

    return updated, missing, details
