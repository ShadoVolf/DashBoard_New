"""Спецификации и МСК из общей БД (MySQL, база coordinator).

Используются те же таблицы, что и остальной DashBoard_New:

  specification      — спецификации: Name, NameR (тип резонатора),
                        Nominal (номинал) и колонки норм;
  resonatortype      — справочник типов резонаторов;
  msk_rk             — партии МСК: «мск» (числовой ID = штрих-код),
                        «мскРеал» (номер партии, напр. 24-2501),
                        «КодНоменклатуры»;
  nomeklatura_rk_psi — доступные спецификации номенклатуры МСК.

Нормы разбраковки ТГК (все — в ppm, из specification):
  точность настройки при 25°C      Ft  → Fmax / Fmin
  макс. частота в интервале Т      Fmx → Fmaxmax / Fmaxmin
  мин. частота в интервале Т        Fmn → Fminmax / Fminmin
  монотонность (и скачки)           M  → Mmax / Mmin
  (резерв — интерполяция: Fmax_int → Fmax_int_Max / Fmax_int_Min,
   Fmin_int → Fmin_int_Max / Fmin_int_Min)
"""
from sqlalchemy import text

# Колонки specification, нужные для разбраковки и каскадного выбора
SPEC_COLUMNS = [
    'Name', 'NameR', 'Nominal', 'Tnastr',
    # точность настройки, ppm (при Tnastr, обычно 25°C)
    'Ft', 'Fmax', 'Fmin',
    # макс. частота в интервале, ppm
    'Fmx', 'Fmaxmax', 'Fmaxmin',
    # мин. частота в интервале, ppm
    'Fmn', 'Fminmax', 'Fminmin',
    # монотонность, ppm
    'M', 'Mmax', 'Mmin',
    # резерв: интерполяция
    'Fmax_int', 'Fmax_int_Max', 'Fmax_int_Min',
    'Fmin_int', 'Fmin_int_Max', 'Fmin_int_Min',
]


def _f(v):
    """Значение колонки спецификации в float или None."""
    if v is None:
        return None
    s = str(v).strip()
    if s.lower() in ('', 'nan', 'none', 'null', 'no', '-'):
        return None
    try:
        return float(s.replace(',', '.'))
    except (TypeError, ValueError):
        return None


def _flag(v):
    return str(v).strip() == '1' if v is not None else False


_FREQ_SUFFIXES = (
    ('МГЦ', 1e3), ('MHZ', 1e3), ('МГц', 1e3),
    ('КГЦ', 1.0), ('KHZ', 1.0), ('кГц', 1.0),
    ('ГЦ', 1e-3), ('HZ', 1e-3),
    ('М', 1e3), ('M', 1e3),
    ('К', 1.0), ('K', 1.0),
)


def parse_nominal_khz(nominal):
    """Номинал из specification.Nominal в кГц.

    «10М» / «10МГц» / «10.0» → 10000 кГц; «360К» → 360 кГц.
    Без суффикса значение трактуется как МГц (как в DashBoard_New).
    """
    if nominal is None:
        return None
    s = str(nominal).strip().replace(',', '.')
    if not s:
        return None
    up = s.upper()
    for suffix, mult in _FREQ_SUFFIXES:
        if up.endswith(suffix):
            num = s[:len(s) - len(suffix)].strip()
            try:
                return float(num) * mult
            except ValueError:
                return None
    try:
        return float(s) * 1e3
    except ValueError:
        return None


def _norm(enabled, vmin, vmax):
    """(min, max) если норма включена (флаг или границы), иначе None."""
    if enabled or (vmin is not None) or (vmax is not None):
        return (vmin if vmin is not None else -1e12,
                vmax if vmax is not None else 1e12)
    return None


class SpecInfo:
    """Спецификация: номинал и нормы разбраковки ТГК (ppm)."""

    def __init__(self, row):
        self.name = str(row.get('Name')).strip()
        self.type = (str(row.get('NameR')).strip()
                     if row.get('NameR') is not None else '')
        self.nominal_khz = parse_nominal_khz(row.get('Nominal'))
        t = _f(row.get('Tnastr'))
        self.tnastr = t if (t is not None and -100 < t < 200) else 25.0
        self.norms = self._build_norms(row)

    @staticmethod
    def _build_norms(row):
        """{параметр: (min, max)}; параметры:
        accuracy_25 — точность настройки при 25°C;
        fmax / fmin — макс./мин. частота в интервале температур;
        mono        — монотонность (и скачки).
        """
        norms = {}

        n = _norm(_flag(row.get('Ft')),
                  _f(row.get('Fmin')), _f(row.get('Fmax')))
        if n is not None:
            norms['accuracy_25'] = n

        # Основной вариант — Fmx/Fmn; если выключены, резерв —
        # интерполяционные Fmax_int/Fmin_int.
        n = _norm(_flag(row.get('Fmx')),
                  _f(row.get('Fmaxmin')), _f(row.get('Fmaxmax')))
        if n is None:
            n = _norm(_flag(row.get('Fmax_int')),
                      _f(row.get('Fmax_int_Min')),
                      _f(row.get('Fmax_int_Max')))
        if n is not None:
            norms['fmax'] = n

        n = _norm(_flag(row.get('Fmn')),
                  _f(row.get('Fminmin')), _f(row.get('Fminmax')))
        if n is None:
            n = _norm(_flag(row.get('Fmin_int')),
                      _f(row.get('Fmin_int_Min')),
                      _f(row.get('Fmin_int_Max')))
        if n is not None:
            norms['fmin'] = n

        n = _norm(_flag(row.get('M')),
                  _f(row.get('Mmin')), _f(row.get('Mmax')))
        if n is not None:
            norms['mono'] = n

        return norms

    def __repr__(self):
        return (f"SpecInfo({self.name!r}, тип={self.type!r}, "
                f"номинал={self.nominal_khz} кГц, нормы={self.norms})")


# ============================================================================
#                                  БД
# ============================================================================
def _spec_engine():
    """Общий движок проекта (Options.get_shared_engine) — тот же пул,
    что использует редактор спецификаций. Фолбэк — собственный engine
    модуля FrequencyMeasure.
    """
    try:
        from Options import get_shared_engine
        eng = get_shared_engine()
        if eng is not None:
            return eng
    except Exception:
        pass
    try:
        from .config import load_config
        from .models import get_engine
        return get_engine(load_config()['database'])
    except Exception:
        return None


def _run(query_fn):
    """Выполнить query_fn(session); при ошибке — None."""
    eng = _spec_engine()
    if eng is None:
        return None
    from sqlalchemy.orm import Session
    try:
        with Session(eng) as session:
            return query_fn(session)
    except Exception as e:
        print(f'[FrequencyMeasure.specs] {e}')
        return None


def list_resonator_types():
    """Типы резонаторов, для которых есть спецификации."""
    def q(session):
        res = session.execute(text(
            "SELECT DISTINCT NameR FROM specification "
            "WHERE NameR IS NOT NULL AND NameR <> '' "
            "ORDER BY NameR"))
        return [r[0] for r in res.fetchall()]
    return _run(q) or []


def list_spec_names(resonator_type):
    """Спецификации выбранного типа резонатора."""
    if not resonator_type:
        return []

    def q(session):
        res = session.execute(text(
            "SELECT Name FROM specification WHERE NameR = :t "
            "ORDER BY Name"), {'t': resonator_type})
        return [r[0] for r in res.fetchall()]
    return _run(q) or []


def load_spec(spec_name):
    """SpecInfo по имени спецификации или None."""
    if not spec_name:
        return None

    def q(session):
        res = session.execute(text(
            f"SELECT {', '.join(SPEC_COLUMNS)} FROM specification "
            "WHERE Name = :n LIMIT 1"), {'n': spec_name})
        row = res.mappings().first()
        return SpecInfo(dict(row)) if row else None
    return _run(q)


def search_msk_by_partial(partial, limit=50):
    """Поиск МСК по части номера (msk_rk.мскРеал LIKE '%…%')."""
    partial = (partial or '').strip()
    if len(partial) < 2:
        return []

    def q(session):
        res = session.execute(text(
            "SELECT `мскРеал`, `мск` FROM msk_rk "
            "WHERE `мскРеал` IS NOT NULL AND `мскРеал` LIKE :pat "
            "ORDER BY `мскРеал` LIMIT :lim"),
            {'pat': f'%{partial}%', 'lim': int(limit)})
        return [{'name': r[0], 'barcode': r[1]}
                for r in res.fetchall()]
    return _run(q) or []


def find_msk_by_barcode(barcode):
    """МСК по числовому ID (штрих-коду) — msk_rk.мск."""
    barcode = str(barcode or '').strip()
    if not barcode:
        return None

    def q(session):
        res = session.execute(text(
            "SELECT `мскРеал`, `мск`, `КодНоменклатуры` FROM msk_rk "
            "WHERE `мск` = :code LIMIT 1"), {'code': barcode})
        row = res.fetchone()
        if row is None:
            return None
        return {'name': row[0], 'barcode': row[1],
                'nomenklatura': row[2]}
    return _run(q)


def find_msk_by_name(msk_name):
    """МСК по номеру партии (msk_rk.мскРеал)."""
    msk_name = (msk_name or '').strip()
    if not msk_name:
        return None

    def q(session):
        res = session.execute(text(
            "SELECT `мскРеал`, `мск`, `КодНоменклатуры` FROM msk_rk "
            "WHERE `мскРеал` = :name LIMIT 1"), {'name': msk_name})
        row = res.fetchone()
        if row is None:
            return None
        return {'name': row[0], 'barcode': row[1],
                'nomenklatura': row[2]}
    return _run(q)


def suggest_specs_for_msk(msk_name, barcode=None):
    """Подбор спецификаций для МСК: через номенклатуру
    (msk_rk.КодНоменклатуры → nomeklatura_rk_psi.SpcName).

    Возвращает список имён спецификаций (может быть пустым).
    """
    rec = None
    if barcode:
        rec = find_msk_by_barcode(barcode)
    if rec is None:
        rec = find_msk_by_name(msk_name)
    if not rec or not rec.get('nomenklatura'):
        return []

    def q(session):
        res = session.execute(text(
            "SELECT SpcName FROM nomeklatura_rk_psi "
            "WHERE NomenklaturaID = :nom ORDER BY SpcName"),
            {'nom': rec['nomenklatura']})
        names = [r[0] for r in res.fetchall() if r[0]]
        out = []
        for n in names:
            res2 = session.execute(text(
                "SELECT Name FROM specification WHERE Name = :n LIMIT 1"),
                {'n': n})
            if res2.fetchone() is not None:
                out.append(n)
        return out
    return _run(q) or []
