"""Чистые (без БД и UI) вспомогательные функции позиций задания.

Позиция задания (item) — строка таблицы «Позиции задания» формы нового
задания: одна партия (слот) ожидаемого файла со своими данными, как в
ручном модуле Temperature_Measure (окно «Обработка измерений»):

  * Slot_Num   — номер партии (слота) в файле, 1..N;
  * Is_Control — партия является контрольными образцами (K.O.);
  * Msk_Name   — МСК партии (пусто = автоматическая генерация);
  * Spc_List   — спецификации партии через ';' (пусто = авто-подбор);
  * Numbers_Str / Circle_Name / Start_Pos / End_Pos / Hide_Load_Cap —
                  номера и позиции (как поля задания до v1.3);
  * Numbers_Map — точные номера по позициям 'A1:T0001,A2:T0002'
                  (заполняется формой задания номеров).

Модуль не импортирует dearpygui / Options — используется и в UI, и в
процессоре автобработки, и в тестах.
"""
import re

SEP = ';'
PAIR_SEP = ','


# ---------------------------------------------------------------------------
# Списки спецификаций
# ---------------------------------------------------------------------------
def normalize_spec_list(raw):
    """Строка 'СПЦ1;СПЦ2' -> ['СПЦ1', 'СПЦ2'] (без пустых и дублей)."""
    if raw is None:
        return []
    text = str(raw).strip()
    if not text or text.lower() in ('nan', 'none'):
        return []
    out = []
    for part in re.split(r'[;,]+', text):
        name = part.strip()
        if name and name not in out:
            out.append(name)
    return out


def spec_list_to_str(names):
    """Список имён спецификаций -> строка для БД (или None)."""
    if not names:
        return None
    clean = []
    for name in names:
        name = str(name).strip()
        if name and name not in clean:
            clean.append(name)
    return SEP.join(clean) if clean else None


# ---------------------------------------------------------------------------
# Карта номеров по позициям (точное задание номеров)
# ---------------------------------------------------------------------------
def normalize_pos(pos):
    """'A001' -> 'A1' (удаление ведущих нулей, как load_numbers_list)."""
    match = re.match(r'^([A-Za-z]+)(\d+)$', str(pos))
    if match:
        return match.group(1).upper() + str(int(match.group(2)))
    return str(pos).upper()


def numbers_map_to_str(pairs):
    """[( 'A1','T0001'), ...] -> 'A1:T0001,A2:T0002' (или None)."""
    if not pairs:
        return None
    chunks = []
    for pos, num in pairs:
        pos = str(pos).strip()
        num = str(num).strip().upper()
        if pos and num and num != '0000':
            chunks.append(f"{normalize_pos(pos)}:{num}")
    return PAIR_SEP.join(chunks) if chunks else None


def parse_numbers_map(raw):
    """'A1:T0001,A2:T0002' -> {'A1': 'T0001', 'A2': 'T0002'}."""
    if raw is None:
        return {}
    text = str(raw).strip()
    if not text or text.lower() in ('nan', 'none'):
        return {}
    out = {}
    for part in re.split(r'[;,]+', text):
        part = part.strip()
        if not part or ':' not in part:
            continue
        pos, num = part.split(':', 1)
        pos = normalize_pos(pos.strip())
        num = num.strip().upper()
        if pos and num:
            out[pos] = num
    return out


# ---------------------------------------------------------------------------
# Позиции задания
# ---------------------------------------------------------------------------
def build_legacy_item(job):
    """Псевдо-позиция из полей старого задания (без позиций, до v1.3).

    Применяется ко всем слотам файла — поведение версий <= 1.2.
    """
    job = job or {}

    def _clean(value):
        if value is None:
            return None
        text = str(value).strip()
        if not text or text.lower() in ('nan', 'none'):
            return None
        return text

    return {
        'slot': None,           # все слоты файла
        'control': False,       # контрольные слоты берутся из Control_Slots
        'msk': None,
        'spc_list': normalize_spec_list(_clean(job.get('Spc_Name'))),
        'numbers': _clean(job.get('Numbers_Str')),
        'numbers_map': {},
        'circle': _clean(job.get('Circle_Name')),
        'hide_cap': _truthy(job.get('Hide_Load_Cap')),
        'start_pos': _clean(job.get('Start_Pos')),
        'end_pos': _clean(job.get('End_Pos')),
        'legacy': True,
    }


def _truthy(value):
    if value is None:
        return False
    try:
        text = str(value).strip()
        if not text or text.lower() in ('nan', 'none'):
            return False
        return text in ('1', 'True', 'true', 'TRUE', 'yes')
    except Exception:
        return False


def find_item(items, slot):
    """Позиция задания с номером слота slot (int/str) или None."""
    try:
        slot_int = int(slot)
    except (TypeError, ValueError):
        return None
    for item in items or []:
        try:
            if int(item.get('slot')) == slot_int:
                return item
        except (TypeError, ValueError):
            continue
    return None


# ---------------------------------------------------------------------------
# Сводка для таблиц журнала
# ---------------------------------------------------------------------------
def item_label(item):
    """Короткая подпись одной позиции для таблицы заданий."""
    if item.get('legacy'):
        return 'все партии: ' + (_legacy_label(item) or 'авто')
    parts = [f"{item.get('slot')}:"]
    if item.get('control'):
        parts.append('K.O.')
    else:
        spc = item.get('spc_list') or []
        parts.append(', '.join(spc) if spc else 'авто')
        if item.get('msk'):
            parts.append(f"МСК {item['msk']}")
        if item.get('numbers'):
            parts.append(f"от {item['numbers']}")
        elif item.get('numbers_map'):
            parts.append('номера по позициям')
        if item.get('circle'):
            parts.append(f"круг {item['circle']}")
    return ' '.join(parts)


def _legacy_label(item):
    if item.get('spc_list'):
        return 'спц. ' + ', '.join(item['spc_list'])
    if item.get('numbers'):
        return f"от {item['numbers']}"
    return ''


def items_summary(items, max_len=120):
    """Сводка позиций задания одной строкой для колонки таблицы."""
    if not items:
        return 'авто'
    labels = [item_label(item) for item in items]
    text = '; '.join(labels)
    if len(text) > max_len:
        text = text[:max_len - 3].rstrip() + '...'
    return text
