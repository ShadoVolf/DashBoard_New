"""Чтение файлов QCC (S&A 250B) - Access DB с расширением .qcc.

Файл QCC - это база данных Microsoft Access, в которую установка
S&A 250B (Saunders) записывает результаты измерений, включая
измерения нежелательных (побочных) резонансов.

Таблицы QCC:
    * Data     - результаты по тестам каждого кристалла
                 (MeasurementType: FR, C0, RR, Q, C1, L, TS, PWR,
                  SPUR, SPRR, SSDB; колонки Crystal#, Value,
                  QCStatus, FirstFailure, DateTime);
    * Setup    - параметры прогона (ReferenceFrequency, SpurSweep1..4);
    * Tests    - описание тестов и лимиты;
    * Version  - версия формата.

Чтение выполняется чисто-питоновской библиотекой access-parser
(никаких ODBC-драйверов и внешних утилит не требуется).
Отдельные таблицы могут не читаться (битые memo-поля в старых
файлах) - модуль читает каждую таблицу независимо и спокойно
работает без Setup/Tests.
"""
from __future__ import annotations

import math
import os
import re
from dataclasses import dataclass, field
from typing import Optional

# "Нет данных" в файлах S&A передаётся как большое число ~1e30
_NO_DATA = 1.0e29

PARAM_BY_MEASUREMENT = {
    'FR': 'fr_ppm',      # точность настройки, ppm
    'C0': 'c0_pf',       # статическая ёмкость, пФ
    'RR': 'rr_ohm',      # сопротивление основного резонанса, Ом
    'Q': 'q_k',          # добротность, x1000
    'C1': 'c1_ff',       # динамическая ёмкость, фФ
    'L': 'l_mh',         # индуктивность, мГн
    'TS': 'ts',          # чувствительность подстройки, ppm/pF (не всегда)
    'PWR': 'pwr_uw',     # мощность, мкВт
    'SPUR': 'spur_ohm',  # сопротивление нежелательного резонанса, Ом
    'SPRR': 'sprr',      # отношение SPUR/RR
    'SSDB': 'ssdb_db',   # уровень нежелательного резонанса, дБ
}


@dataclass
class QccCrystal:
    """Результаты измерений одного кристалла из файла QCC."""
    n: str                              # серийный номер (Crystal#), например LQ1334
    date_time: Optional[str] = None     # дата/время замера, 'YYYY-MM-DD HH:MM:SS'
    fr_ppm: Optional[float] = None
    c0_pf: Optional[float] = None
    rr_ohm: Optional[float] = None
    q_k: Optional[float] = None
    c1_ff: Optional[float] = None
    l_mh: Optional[float] = None
    ts: Optional[float] = None
    pwr_uw: Optional[float] = None
    spur_ohm: Optional[float] = None
    sprr: Optional[float] = None
    ssdb_db: Optional[float] = None
    qc_status: Optional[str] = None     # статус последнего теста (Pass / Fail ...)
    first_failure: Optional[str] = None # общий статус кристалла (PASS / Fail ...)

    @property
    def ok(self) -> bool:
        """Кристалл годен: FirstFailure == PASS."""
        return str(self.first_failure or '').strip().upper() == 'PASS'


@dataclass
class QccFile:
    """Разобранный файл QCC."""
    file_name: str                       # имя файла (без пути)
    file_path: str = ''
    reference_frequency: Optional[float] = None   # опорная частота, Гц
    format_version: Optional[float] = None
    crystals: list = field(default_factory=list)
    setup: dict = field(default_factory=dict)     # параметры SpurSweep1..4 и пр.


# ============================================================================
#                          Вспомогательные функции
# ============================================================================

def to_float(value) -> Optional[float]:
    """Число из значения Access.

    None, пустые строки, 'nan' иSentinel "нет данных" (>= 1e29)
    возвращаются как None. Строки с запятой-разделителем допустимы.
    """
    if value is None:
        return None
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        v = float(value)
    else:
        s = str(value).strip().replace(',', '.')
        if not s or s.lower() in ('none', 'null', 'nan', ''):
            return None
        try:
            v = float(s)
        except ValueError:
            return None
    if v != v or v in (float('inf'), float('-inf')):
        return None
    if abs(v) >= _NO_DATA:
        return None
    return v


def rsp1_db(sprr: Optional[float],
            spur_ohm: Optional[float],
            rr_ohm: Optional[float]) -> float:
    """Уровень 1-го нежелательного резонанса, дБ.

    Rsp1 = 20*log10(SPRR), где SPRR = SPUR/RR - отношение
    сопротивления нежелательного резонанса к сопротивлению
    основного. Та же формула, что:

    * Spur = 20*log10(SPRR) в ветке main проекта MeasureSQL
      (модуль WriteBD, старое поведение);
    * Rsp = -20*log10(R_center/SPUR) в DashBoard_New,
      Temperature_Measure.Make_Measure.add_spur.

    Если SPRR в файле нет - считается через SPUR/RR.
    Некорректные данные дают 0.
    """
    ratio = sprr
    if ratio is None or ratio <= 0:
        if (spur_ohm is not None and rr_ohm is not None
                and spur_ohm > 0 and rr_ohm > 0):
            ratio = spur_ohm / rr_ohm
    if ratio is None or ratio <= 0:
        return 0.0
    try:
        return round(20.0 * math.log10(ratio), 6)
    except (ValueError, OverflowError):
        return 0.0


def suggest_type_from_file_name(file_name: str) -> str:
    """Тип резонатора из имени файла.

    'РК475-16MHz ( 26-40_1).qcc' -> 'РК475'
    'PK475-16MHz.qcc'            -> 'PK475' (латиница не исправляется -
                                     справочник типов сам решает)
    """
    base = os.path.splitext(os.path.basename(str(file_name)))[0]
    m = re.match(r'\s*([A-Za-zА-Яа-яЁё]+\d+)\s*[-_ ]', base)
    if m:
        return m.group(1).upper()
    return ''


def suggest_nominal_from_file_name(file_name: str) -> Optional[float]:
    """Номинальная частота (МГц) из имени файла: 'РК475-16MHz' -> 16.0."""
    base = os.path.splitext(os.path.basename(str(file_name)))[0]
    m = re.search(r'(\d+(?:[.,]\d+)?)\s*[Mm][Hh][Zz]', base)
    if m:
        return float(m.group(1).replace(',', '.'))
    return None


def _date_time_to_db(dt: Optional[str]):
    """'2012-08-29 15:48:53' -> ('29.08.2012', '15:48:53')."""
    s = str(dt or '').strip()
    m = re.match(r'(\d{4})-(\d{2})-(\d{2})[ T](\d{2}):(\d{2}):(\d{2})', s)
    if m:
        y, mo, d, h, mi, sec = m.groups()
        return f'{d}.{mo}.{y}', f'{h}:{mi}:{sec}'
    return None, None


# ============================================================================
#                              Чтение файла
# ============================================================================

def _parse_table_safe(db, table_name: str) -> Optional[dict]:
    """Таблица Access как dict{колонка: список значений}.

    Ошибки (битые memo-поля, отсутствие таблицы) не прерывают
    чтение файла - возвращается None.
    """
    try:
        return db.parse_table(table_name)
    except Exception as e:
        print(f'[Spur_Import] таблица {table_name!r} не прочитана: {e}')
        return None


def read_qcc(path: str) -> QccFile:
    """Разобрать файл QCC.

    Raises:
        ImportError: библиотека access-parser не установлена.
        ValueError: файл не является QCC/Access или нет таблицы Data.
    """
    try:
        from access_parser import AccessParser
    except ImportError as e:
        raise ImportError(
            'Для чтения QCC-файлов установите библиотеку access-parser: '
            'pip install access-parser') from e

    if not os.path.isfile(path):
        raise ValueError(f'Файл не найден: {path}')

    db = AccessParser(path)

    data = _parse_table_safe(db, 'Data')
    if not data or 'Crystal#' not in data:
        raise ValueError(
            'Файл не является протоколом S&A 250B: нет таблицы Data '
            'с колонкой Crystal#')

    result = QccFile(
        file_name=os.path.basename(path),
        file_path=path,
    )

    # --- Setup: опорная частота и параметры развёртки нежелательных резонансов
    setup = _parse_table_safe(db, 'Setup')
    if setup:
        result.reference_frequency = to_float(
            setup.get('ReferenceFrequency', [None])[0])
        for i in range(1, 5):
            block = {}
            for key in (f'SpurResistance{i}', f'SpurPower{i}',
                        f'SpurSweepStart{i}', f'SpurSweepStop{i}',
                        f'SpurSweepSteps{i}'):
                vals = setup.get(key)
                if vals:
                    block[key] = to_float(vals[0])
            if block:
                result.setup[f'SpurSweep{i}'] = block

    # --- Version
    version = _parse_table_safe(db, 'Version')
    if version and 'Version' in version and version['Version']:
        result.format_version = to_float(version['Version'][0])

    # --- Data: сборка результатов по кристаллам
    crystals: dict = {}
    rows = len(data['Crystal#'])
    for i in range(rows):
        n_serial = str(data['Crystal#'][i]).strip()
        if not n_serial:
            continue
        rec = crystals.get(n_serial)
        if rec is None:
            rec = QccCrystal(n=n_serial)
            crystals[n_serial] = rec

        mtype = str(data.get('MeasurementType', [''] * rows)[i] or '').strip().upper()
        param = PARAM_BY_MEASUREMENT.get(mtype)
        if param:
            setattr(rec, param, to_float(data['Value'][i]))

        rec.date_time = str(data.get('DateTime', [None] * rows)[i] or None)
        rec.qc_status = str(data.get('QCStatus', [None] * rows)[i] or None)
        ff = data.get('FirstFailure', [None] * rows)[i]
        if ff is not None and str(ff).strip():
            rec.first_failure = str(ff).strip()

    # сортировка по серийному номеру - стабильный порядок в отчётах
    result.crystals = [crystals[k] for k in sorted(crystals.keys())]
    return result


# ============================================================================
#                     Формирование строк для записи в БД
# ============================================================================

def build_psidata_row(cryss: QccCrystal,
                      msk: str,
                      measure_id: int,
                      spc: str = '',
                      nominal=None,
                      file_name: str = '',
                      operator: str = '',
                      reference_frequency=None,
                      version_label: str = 'Spur Import 1.0',
                      date_report: str = '',
                      time_report: str = '') -> dict:
    """Строка таблицы psidata для кристалла из QCC.

    Электрические параметры + уровни нежелательных резонансов
    в дБ (формат полей Rsp1..Rsp3/Spur как в Temperature_Measure).
    """
    d, t = _date_time_to_db(cryss.date_time)
    rsp = rsp1_db(cryss.sprr, cryss.spur_ohm, cryss.rr_ohm)
    row = {
        'Measure_ID': measure_id,
        'MSK': msk,
        'N': cryss.n,
        'Spc': spc or None,
        'Nominal': nominal,
        'File': file_name,
        'Date': d or date_report,
        'Time': t or time_report,
        'Operator': operator or None,
        'F': cryss.fr_ppm,
        'R': cryss.rr_ohm,
        'C0': cryss.c0_pf,
        'Cq': cryss.c1_ff,
        'Q': cryss.q_k,
        'L': cryss.l_mh,
        # нежелательные резонансы, дБ
        'Rsp1': rsp,
        'Spur': rsp,
        'Rsp2': cryss.ssdb_db,
        'Rsp3': 0.0,
        # статусы
        'Status': 'Годен' if cryss.ok else 'Брак',
        'Status2': 'Good' if cryss.ok else 'BAD',
        # служебные
        'MachineType': 'Saunders',
        'REF_F': reference_frequency,
        'Version': version_label,
        'PrintSelect': 1,
    }
    return {k: v for k, v in row.items() if v is not None}


def build_spur_row(cryss: QccCrystal,
                   measure_id: int,
                   msk: str,
                   temp: float = 25.0) -> dict:
    """Строка таблицы psidata_spur - формат Temperature_Measure.

    Одна строка на резонатор при одной температуре:
    Spur_R_k - сопротивления нежелательных резонансов, Ом;
    Spur_F_k - частоты, кГц (в QCC частот нет - 0);
    R - сопротивление основного резонанса, Ом.
    """
    return {
        'Measure_ID': measure_id,
        'MSK': msk,
        'N': cryss.n,
        'Temp': temp,
        'R': cryss.rr_ohm if cryss.rr_ohm is not None else 0.0,
        'Spur_R_1': cryss.spur_ohm if cryss.spur_ohm is not None else 0.0,
        'Spur_R_2': 0.0,
        'Spur_R_3': 0.0,
        'Spur_R_4': 0.0,
        'Spur_F_1': 0.0,
        'Spur_F_2': 0.0,
        'Spur_F_3': 0.0,
        'Spur_F_4': 0.0,
    }
