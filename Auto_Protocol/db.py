"""Слой БД модуля «Автообработка протоколов».

Таблицы (создаются автоматически при первом запуске):
  * auto_protocol_jobs            — общий журнал заданий (все операторы);
  * auto_protocol_job_items       — позиции задания (МСК/партии): слот,
                                     контрольный образец, МСК, спецификации,
                                     номера и позиции (как в ручном модуле);
  * auto_protocol_log             — полный лог режима от всех операторов;
  * auto_protocol_circle_type_list — справочник типов кругов (название,
                                     количество позиций, позиция под
                                     нагрузочную ёмкость);
  * auto_protocol_circle_types    — круги установок: тип установки, круг,
                                     тип круга (ссылка на справочник типов),
                                     количество позиций, позиция под
                                     нагрузочную ёмкость.

Подключение — через Options.get_connection_string() (как во всём проекте).
Все запросы выполняются с bind-параметрами (защита от SQL-инъекций).
"""
import threading
from datetime import datetime

import pandas as pd
from sqlalchemy import create_engine, text

from Options import get_connection_string

_INIT_LOCK = threading.Lock()
_initialized = False

# Ключ справочника кругов отличается от Machine_Type для части установок:
# Saunders -> W2200, Transat -> TTS100. Для ТЧХ2200/KH7700 совпадают.
MACHINE_TYPE_ALIASES = {
    'Saunders': 'W2200',
    'Transat': 'TTS100',
}

# Стартовое наполнение справочника типов кругов (можно править в БД):
# тип круга определяет количество позиций и позицию под ёмкость.
_DEFAULT_CIRCLE_TYPES = (
    # (Type_Name, Positions_Count, Load_Cap_Position)
    ('Стандартный', 24, None),   # ТЧХ2200 / KH7700 / W2200
    ('TTS-100', 12, None),       # Transat (TTS-100)
)

# Стартовое наполнение кругов по установкам (можно править в БД):
# круги установок ТЧХ2200/KH7700/W2200 одинаковые, для TTS-100 — свои.
_DEFAULT_CIRCLES = (
    # (Machine_Type, Circle_Name, Circle_Type)
    ('ТЧХ2200', 'A', 'Стандартный'),
    ('ТЧХ2200', 'B', 'Стандартный'),
    ('ТЧХ2200', 'C', 'Стандартный'),
    ('ТЧХ2200', 'D', 'Стандартный'),
    ('KH7700', 'A', 'Стандартный'),
    ('KH7700', 'B', 'Стандартный'),
    ('KH7700', 'C', 'Стандартный'),
    ('KH7700', 'D', 'Стандартный'),
    ('W2200', 'A', 'Стандартный'),
    ('W2200', 'B', 'Стандартный'),
    ('W2200', 'C', 'Стандартный'),
    ('W2200', 'D', 'Стандартный'),
    ('TTS100', 'L', 'TTS-100'),
    ('TTS100', 'U', 'TTS-100'),
)


# ---------------------------------------------------------------------------
# Инициализация таблиц
# ---------------------------------------------------------------------------
def init_db():
    """Создаёт таблицы журнала заданий, лога и справочников кругов."""
    global _initialized
    if _initialized:
        return
    with _INIT_LOCK:
        if _initialized:
            return
        engine = create_engine(str(get_connection_string()))
        stmts = [
            # ------------------- журнал заданий -------------------
            """
            CREATE TABLE IF NOT EXISTS `auto_protocol_jobs` (
                `ID` INT NOT NULL AUTO_INCREMENT,
                `Created_At` DATETIME NULL,
                `Operator` VARCHAR(255) NULL,
                `Machine_Name` VARCHAR(255) NULL,
                `Machine_IP` VARCHAR(64) NULL,
                `File_Name` VARCHAR(255) NULL,
                `Spc_Name` VARCHAR(255) NULL,
                `Numbers_Str` VARCHAR(64) NULL,
                `Output_Mode` VARCHAR(16) NULL,
                `Psi_Type` VARCHAR(16) NULL,
                `Status` VARCHAR(32) NULL,
                `File_ID` VARCHAR(64) NULL,
                `Measure_ID` INT NULL,
                `Protocol_File` VARCHAR(512) NULL,
                `Error_Text` TEXT NULL,
                `Started_At` DATETIME NULL,
                `Finished_At` DATETIME NULL,
                PRIMARY KEY (`ID`),
                KEY `apj_status` (`Status`),
                KEY `apj_file_id` (`File_ID`)
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb3
            """,
            # ------------------- позиции заданий (МСК/партии) -------------------
            """
            CREATE TABLE IF NOT EXISTS `auto_protocol_job_items` (
                `ID` INT NOT NULL AUTO_INCREMENT,
                `Job_ID` INT NOT NULL,
                `Slot_Num` INT NOT NULL,
                `Is_Control` TINYINT(1) NOT NULL DEFAULT 0,
                `Msk_Name` VARCHAR(255) NULL,
                `Spc_List` TEXT NULL,
                `Numbers_Str` VARCHAR(64) NULL,
                `Numbers_Map` TEXT NULL,
                `Circle_Name` VARCHAR(16) NULL,
                `Hide_Load_Cap` TINYINT(1) NULL,
                `Start_Pos` VARCHAR(16) NULL,
                `End_Pos` VARCHAR(16) NULL,
                PRIMARY KEY (`ID`),
                KEY `apji_job` (`Job_ID`)
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb3
            """,
            # ------------------- полный лог режима -------------------
            """
            CREATE TABLE IF NOT EXISTS `auto_protocol_log` (
                `ID` BIGINT NOT NULL AUTO_INCREMENT,
                `Ts` DATETIME NULL,
                `Operator` VARCHAR(255) NULL,
                `Job_ID` INT NULL,
                `Level` VARCHAR(16) NULL,
                `Message` TEXT NULL,
                PRIMARY KEY (`ID`),
                KEY `apl_job` (`Job_ID`),
                KEY `apl_ts` (`Ts`)
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb3
            """,
            # ------------------- справочник типов кругов -------------------
            """
            CREATE TABLE IF NOT EXISTS `auto_protocol_circle_type_list` (
                `ID` INT NOT NULL AUTO_INCREMENT,
                `Type_Name` VARCHAR(64) NULL,
                `Positions_Count` INT NULL,
                `Load_Cap_Position` INT NULL,
                PRIMARY KEY (`ID`),
                KEY `apctl_name` (`Type_Name`)
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb3
            """,
            # ------------------- круги установок -------------------
            """
            CREATE TABLE IF NOT EXISTS `auto_protocol_circle_types` (
                `ID` INT NOT NULL AUTO_INCREMENT,
                `Machine_Type` VARCHAR(64) NULL,
                `Circle_Name` VARCHAR(16) NULL,
                `Circle_Type` VARCHAR(64) NULL,
                `Positions_Count` INT NULL,
                `Load_Cap_Position` INT NULL,
                PRIMARY KEY (`ID`),
                KEY `apct_type` (`Machine_Type`)
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb3
            """,
        ]
        with engine.begin() as conn:
            for stmt in stmts:
                conn.execute(text(stmt))
            # миграция журнала заданий: новые колонки для существующих БД
            for col_def in (
                "`Circle_Name` VARCHAR(16) NULL",
                "`Hide_Load_Cap` TINYINT(1) NULL",
                "`Start_Pos` VARCHAR(16) NULL",
                "`End_Pos` VARCHAR(16) NULL",
                "`Control_Slots` VARCHAR(64) NULL",
                "`Temp_Print_File` VARCHAR(512) NULL",
                "`Archived` TINYINT(1) NOT NULL DEFAULT 0",
                "`Archived_At` DATETIME NULL",
                "`Archived_By` VARCHAR(255) NULL",
            ):
                try:
                    conn.execute(text(
                        "ALTER TABLE `auto_protocol_jobs` ADD COLUMN "
                        + col_def))
                except Exception:
                    pass  # колонка уже есть
            # миграция кругов: колонка типа круга для существующих БД
            try:
                conn.execute(text(
                    "ALTER TABLE `auto_protocol_circle_types` ADD COLUMN "
                    "`Circle_Type` VARCHAR(64) NULL"))
            except Exception:
                pass  # колонка уже есть
            _seed_circle_type_list(conn)
            _seed_circle_types(conn)
        engine.dispose()
        _initialized = True


def _seed_circle_type_list(conn):
    """Наполняет справочник типов кругов при первом запуске (если пуст)."""
    res = conn.execute(
        text("SELECT COUNT(*) FROM `auto_protocol_circle_type_list`"))
    if int(res.scalar() or 0):
        return
    for type_name, count, cap in _DEFAULT_CIRCLE_TYPES:
        conn.execute(
            text("INSERT INTO `auto_protocol_circle_type_list` "
                 "(Type_Name, Positions_Count, Load_Cap_Position) "
                 "VALUES (:tn, :pc, :cap)"),
            {'tn': type_name, 'pc': int(count), 'cap': cap})


def _seed_circle_types(conn):
    """Наполняет круги установок при первом запуске (если таблица пуст)."""
    res = conn.execute(
        text("SELECT COUNT(*) FROM `auto_protocol_circle_types`"))
    if int(res.scalar() or 0):
        # существующая установка: заполняем тип круга, если не задан
        conn.execute(text(
            "UPDATE `auto_protocol_circle_types` SET `Circle_Type` = "
            "'TTS-100' WHERE `Machine_Type` = 'TTS100' AND "
            "(`Circle_Type` IS NULL OR `Circle_Type` = '')"))
        conn.execute(text(
            "UPDATE `auto_protocol_circle_types` SET `Circle_Type` = "
            "'Стандартный' WHERE (`Circle_Type` IS NULL OR "
            "`Circle_Type` = '')"))
        return
    for machine_type, circle, circle_type in _DEFAULT_CIRCLES:
        conn.execute(
            text("INSERT INTO `auto_protocol_circle_types` "
                 "(Machine_Type, Circle_Name, Circle_Type) "
                 "VALUES (:mt, :cn, :ct)"),
            {'mt': machine_type, 'cn': circle, 'ct': circle_type})


# ---------------------------------------------------------------------------
# Лог
# ---------------------------------------------------------------------------
def log_message(message, job_id=None, operator=None, level='INFO'):
    """Пишет запись в полный лог режима (таблица auto_protocol_log)."""
    try:
        init_db()
        engine = create_engine(str(get_connection_string()))
        with engine.begin() as conn:
            conn.execute(
                text("INSERT INTO auto_protocol_log (Ts, Operator, Job_ID, "
                     "Level, Message) VALUES (:ts, :op, :jid, :lvl, :msg)"),
                {'ts': datetime.now(), 'op': operator, 'jid': job_id,
                 'lvl': level, 'msg': str(message)[:4000]})
        engine.dispose()
    except Exception as exc:  # лог не должен ронять обработку
        print(f"[Auto_Protocol] log error: {exc}")


def list_log(limit=500, job_id=None, operator=None):
    """Возвращает последние записи лога (DataFrame)."""
    init_db()
    engine = create_engine(str(get_connection_string()))
    sql = ("SELECT ID, Ts, Operator, Job_ID, Level, Message "
           "FROM auto_protocol_log WHERE 1=1")
    params = {'lim': int(limit)}
    if job_id:
        sql += " AND Job_ID = :jid"
        params['jid'] = int(job_id)
    if operator:
        sql += " AND Operator LIKE :op"
        params['op'] = f"%{operator}%"
    sql += " ORDER BY ID DESC LIMIT :lim"
    df = pd.read_sql_query(text(sql), engine, params=params)
    engine.dispose()
    return df


# ---------------------------------------------------------------------------
# Справочник типов кругов (auto_protocol_circle_type_list)
# ---------------------------------------------------------------------------
def list_circle_type_names():
    """Список названий типов кругов из справочника."""
    init_db()
    engine = create_engine(str(get_connection_string()))
    df = pd.read_sql_query(
        text("SELECT `Type_Name` FROM `auto_protocol_circle_type_list` "
             "ORDER BY `Type_Name`"),
        engine)
    engine.dispose()
    return df['Type_Name'].astype(str).tolist()


def get_circle_type(type_name):
    """Данные типа круга (dict: Positions_Count, Load_Cap_Position) или None."""
    init_db()
    engine = create_engine(str(get_connection_string()))
    df = pd.read_sql_query(
        text("SELECT `Type_Name`, `Positions_Count`, `Load_Cap_Position` "
             "FROM `auto_protocol_circle_type_list` "
             "WHERE `Type_Name` = :tn"),
        engine, params={'tn': str(type_name)})
    engine.dispose()
    if df.empty:
        return None
    return df.iloc[0].to_dict()


# ---------------------------------------------------------------------------
# Справочник кругов (auto_protocol_circle_types)
# ---------------------------------------------------------------------------
def _circle_key(machine_type):
    """Приводит Machine_Type установки к ключу справочника кругов."""
    return MACHINE_TYPE_ALIASES.get(machine_type, machine_type)


def list_circle_types(machine_type, circle_type=None):
    """Список кругов для типа установки (DataFrame).

    При circle_type — только круги этого типа; количество позиций и
    позиция под ёмкость подтягиваются из справочника типов кругов,
    если не заданы в строке круга (COALESCE).
    """
    init_db()
    engine = create_engine(str(get_connection_string()))
    sql = (
        "SELECT c.`Circle_Name`, c.`Circle_Type`, "
        "COALESCE(c.`Positions_Count`, t.`Positions_Count`) "
        "  AS `Positions_Count`, "
        "COALESCE(c.`Load_Cap_Position`, t.`Load_Cap_Position`) "
        "  AS `Load_Cap_Position` "
        "FROM `auto_protocol_circle_types` c "
        "LEFT JOIN `auto_protocol_circle_type_list` t "
        "  ON t.`Type_Name` = c.`Circle_Type` "
        "WHERE c.`Machine_Type` = :mt")
    params = {'mt': _circle_key(machine_type)}
    if circle_type:
        sql += " AND c.`Circle_Type` = :ct"
        params['ct'] = str(circle_type)
    sql += " ORDER BY c.`Circle_Name`"
    df = pd.read_sql_query(text(sql), engine, params=params)
    engine.dispose()
    return df


def get_circle(machine_type, circle_name):
    """Данные одного круга (dict) или None.

    Количество позиций и позиция под ёмкость берутся из строки круга,
    а при отсутствии — из связанного типа круга (COALESCE).
    """
    init_db()
    engine = create_engine(str(get_connection_string()))
    df = pd.read_sql_query(
        text("SELECT c.`Circle_Name`, c.`Circle_Type`, "
             "COALESCE(c.`Positions_Count`, t.`Positions_Count`) "
             "  AS `Positions_Count`, "
             "COALESCE(c.`Load_Cap_Position`, t.`Load_Cap_Position`) "
             "  AS `Load_Cap_Position` "
             "FROM `auto_protocol_circle_types` c "
             "LEFT JOIN `auto_protocol_circle_type_list` t "
             "  ON t.`Type_Name` = c.`Circle_Type` "
             "WHERE c.`Machine_Type` = :mt "
             "AND UPPER(c.`Circle_Name`) = UPPER(:cn)"),
        engine, params={'mt': _circle_key(machine_type),
                        'cn': str(circle_name)})
    engine.dispose()
    if df.empty:
        return None
    return df.iloc[0].to_dict()


def circle_exists(machine_type, circle_name):
    """Проверяет наличие круга в справочнике для типа установки."""
    return get_circle(machine_type, circle_name) is not None


def position_label(machine_type, circle_name, number):
    """Формирует метку позиции круга в формате установки.

    Для W2200 (Saunders) позиции трёхзначные: A001...A024,
    для остальных установок: A1...A24 / L1...L12 / U1...U12.
    """
    circle = str(circle_name).upper()
    if _circle_key(machine_type) == 'W2200':
        return f"{circle}{int(number):03d}"
    return f"{circle}{int(number)}"


# ---------------------------------------------------------------------------
# Спецификации (выбор через фильтр, как в SpecEditor)
# ---------------------------------------------------------------------------
def list_specifications(name_filter=None, limit=200):
    """Список имён спецификаций с фильтром по подстроке имени."""
    engine = create_engine(str(get_connection_string()))
    sql = "SELECT `Name` FROM `specification`"
    params = {'lim': int(limit)}
    if name_filter:
        sql += " WHERE `Name` LIKE :flt"
        params['flt'] = f"%{name_filter}%"
    sql += " ORDER BY `Name` LIMIT :lim"
    df = pd.read_sql_query(text(sql), engine, params=params)
    engine.dispose()
    return df['Name'].tolist()


# ---------------------------------------------------------------------------
# Задания: создание / чтение / изменение статуса
# ---------------------------------------------------------------------------
def create_job(operator, machine_name, machine_ip, file_name, spc_name=None,
               numbers_str=None, output_mode='file', psi_type='ПСИ',
               circle_name=None, hide_load_cap=None, start_pos=None,
               end_pos=None, control_slots=None, items=None):
    """Создаёт задание в статусе waiting, возвращает его ID.

    :param items: список позиций задания (dict-ы с ключами slot, control,
                  msk, spc_list, numbers, numbers_map, circle, hide_cap,
                  start_pos, end_pos) — по одной на партию (слот) файла.
                  Пусто/None — задание в старом формате (одна спецификация
                  на все партии, поля *_name/numbers_str выше).
    """
    init_db()
    engine = create_engine(str(get_connection_string()))
    with engine.begin() as conn:
        res = conn.execute(
            text("INSERT INTO auto_protocol_jobs (Created_At, Operator, "
                 "Machine_Name, Machine_IP, File_Name, Spc_Name, Numbers_Str, "
                 "Output_Mode, Psi_Type, Circle_Name, Hide_Load_Cap, "
                 "Start_Pos, End_Pos, Control_Slots, Status) "
                 "VALUES (:ts, :op, :mname, :mip, :fname, :spc, :nums, "
                 ":outm, :ptype, :circle, :cap, :spos, :epos, :cslots, :st)"),
            {'ts': datetime.now(), 'op': operator, 'mname': machine_name,
             'mip': machine_ip, 'fname': file_name, 'spc': spc_name,
             'nums': numbers_str, 'outm': output_mode, 'ptype': psi_type,
             'circle': circle_name, 'cap': hide_load_cap, 'spos': start_pos,
             'epos': end_pos, 'cslots': control_slots, 'st': 'waiting'})
        job_id = res.lastrowid
        if items:
            _insert_job_items(conn, job_id, items)
    engine.dispose()
    if items:
        summary = '; '.join(
            f"{it.get('slot')}"
            f"{': K.O.' if it.get('control') else ': ' + (', '.join(it.get('spc_list') or []) or 'авто')}"
            for it in items)
        log_message(f"Создано задание №{job_id}: установка '{machine_name}', "
                    f"файл '{file_name}', позиций: {len(items)} ({summary}), "
                    f"вывод={output_mode}, тип={psi_type}", job_id, operator)
    else:
        log_message(f"Создано задание №{job_id}: установка '{machine_name}', "
                    f"файл '{file_name}', спецификация='{spc_name or 'авто'}', "
                    f"номера='{numbers_str or 'авто'}', круг='{circle_name or ''}',"
                    f" контрольные слоты='{control_slots or ''}', "
                    f"вывод={output_mode}, тип={psi_type}", job_id, operator)
    return job_id


def _insert_job_items(conn, job_id, items):
    """Сохраняет позиции задания в auto_protocol_job_items."""
    for it in items:
        spc_str = None
        if it.get('spc_list'):
            spc_str = '; '.join(str(s) for s in it['spc_list'] if s)
        conn.execute(
            text("INSERT INTO auto_protocol_job_items (Job_ID, Slot_Num, "
                 "Is_Control, Msk_Name, Spc_List, Numbers_Str, Numbers_Map, "
                 "Circle_Name, Hide_Load_Cap, Start_Pos, End_Pos) "
                 "VALUES (:jid, :slot, :ctrl, :msk, :spc, :nums, :nmap, "
                 ":circle, :cap, :spos, :epos)"),
            {'jid': int(job_id), 'slot': int(it.get('slot') or 1),
             'ctrl': 1 if it.get('control') else 0,
             'msk': it.get('msk') or None,
             'spc': spc_str,
             'nums': it.get('numbers') or None,
             'nmap': it.get('numbers_map') or None,
             'circle': it.get('circle') or None,
             'cap': 1 if it.get('hide_cap') else None,
             'spos': it.get('start_pos') or None,
             'epos': it.get('end_pos') or None})


def list_job_items(job_id):
    """Позиции задания (DataFrame, отсортированы по Slot_Num)."""
    init_db()
    engine = create_engine(str(get_connection_string()))
    df = pd.read_sql_query(
        text("SELECT ID, Job_ID, Slot_Num, Is_Control, Msk_Name, Spc_List, "
             "Numbers_Str, Numbers_Map, Circle_Name, Hide_Load_Cap, "
             "Start_Pos, End_Pos FROM auto_protocol_job_items "
             "WHERE Job_ID = :jid ORDER BY Slot_Num, ID"),
        engine, params={'jid': int(job_id)})
    engine.dispose()
    return df


def list_items_for_jobs(job_ids):
    """Позиции нескольких заданий одним запросом (для таблиц UI).

    Возвращает dict {Job_ID: DataFrame позиций}.
    """
    ids = [int(j) for j in (job_ids or []) if j is not None]
    if not ids:
        return {}
    init_db()
    engine = create_engine(str(get_connection_string()))
    placeholders = ', '.join(f':j{i}' for i in range(len(ids)))
    params = {f'j{i}': jid for i, jid in enumerate(ids)}
    df = pd.read_sql_query(
        text("SELECT ID, Job_ID, Slot_Num, Is_Control, Msk_Name, Spc_List, "
             "Numbers_Str, Numbers_Map, Circle_Name, Hide_Load_Cap, "
             "Start_Pos, End_Pos FROM auto_protocol_job_items "
             f"WHERE Job_ID IN ({placeholders}) ORDER BY Job_ID, Slot_Num, ID"),
        engine, params=params)
    engine.dispose()
    out = {}
    for jid, group in df.groupby('Job_ID'):
        out[int(jid)] = group.reset_index(drop=True)
    return out


def list_jobs(statuses=None, limit=200, archived=False):
    """Возвращает задания (DataFrame), при statuses=None — все.

    :param archived: False — активные и неархивированные (по умолчанию),
                     True — только задания в архиве.
    """
    init_db()
    engine = create_engine(str(get_connection_string()))
    sql = ("SELECT ID, Created_At, Operator, Machine_Name, Machine_IP, "
           "File_Name, Spc_Name, Numbers_Str, Output_Mode, Psi_Type, Status, "
           "File_ID, Measure_ID, Protocol_File, Temp_Print_File, Error_Text, "
           "Started_At, Finished_At, Circle_Name, Hide_Load_Cap, Start_Pos, "
           "End_Pos, Control_Slots, Archived, Archived_At, Archived_By "
           "FROM auto_protocol_jobs")
    params = {'lim': int(limit), 'arch': 1 if archived else 0}
    conds = ["COALESCE(`Archived`, 0) = :arch"]
    if statuses:
        placeholders = []
        for i, st in enumerate(statuses):
            placeholders.append(f":st{i}")
            params[f'st{i}'] = st
        conds.append("Status IN (" + ", ".join(placeholders) + ")")
    sql += " WHERE " + " AND ".join(conds)
    sql += " ORDER BY ID DESC LIMIT :lim"
    df = pd.read_sql_query(text(sql), engine, params=params)
    engine.dispose()
    return df


def get_job(job_id):
    """Возвращает задание в виде dict или None."""
    init_db()
    engine = create_engine(str(get_connection_string()))
    df = pd.read_sql_query(
        text("SELECT * FROM auto_protocol_jobs WHERE ID = :jid"),
        engine, params={'jid': int(job_id)})
    engine.dispose()
    if df.empty:
        return None
    return df.iloc[0].to_dict()


def update_job(job_id, **fields):
    """Обновляет произвольные колонки задания."""
    init_db()
    if not fields:
        return
    engine = create_engine(str(get_connection_string()))
    sets = []
    params = {'jid': int(job_id)}
    for i, (key, value) in enumerate(fields.items()):
        sets.append(f"`{key}` = :f{i}")
        params[f'f{i}'] = value
    with engine.begin() as conn:
        conn.execute(text("UPDATE auto_protocol_jobs SET " + ", ".join(sets) +
                        " WHERE ID = :jid"), params)
    engine.dispose()


def set_job_status(job_id, status, error_text=None, finish=False):
    """Устанавливает статус задания (с опциональным текстом ошибки)."""
    fields = {'Status': status}
    if error_text is not None:
        fields['Error_Text'] = str(error_text)[:4000]
    if finish:
        fields['Finished_At'] = datetime.now()
    update_job(job_id, **fields)


def claim_job(job_id, file_id):
    """Атомарно захватывает задание в обработку.

    Возвращает True, если захват удался (статус был waiting).
    Гарантирует, что при работе нескольких операторов задание
    возьмёт в обработку только один экземпляр программы.
    """
    init_db()
    engine = create_engine(str(get_connection_string()))
    claimed = False
    try:
        with engine.begin() as conn:
            res = conn.execute(
                text("UPDATE auto_protocol_jobs SET Status = 'processing', "
                     "File_ID = :fid, Started_At = :ts, Error_Text = NULL "
                     "WHERE ID = :jid AND Status = 'waiting'"),
                {'fid': str(file_id), 'ts': datetime.now(),
                 'jid': int(job_id)})
            claimed = (res.rowcount == 1)
    finally:
        engine.dispose()
    return claimed


def cancel_job(job_id, operator):
    """Отменяет задание, если оно ещё не в обработке."""
    init_db()
    engine = create_engine(str(get_connection_string()))
    ok = False
    try:
        with engine.begin() as conn:
            res = conn.execute(
                text("UPDATE auto_protocol_jobs SET Status = 'cancelled', "
                     "Finished_At = :ts, Error_Text = :err "
                     "WHERE ID = :jid AND Status = 'waiting'"),
                {'ts': datetime.now(),
                 'err': f'Отменено оператором {operator}',
                 'jid': int(job_id)})
            ok = (res.rowcount == 1)
    finally:
        engine.dispose()
    if ok:
        log_message(f"Задание №{job_id} отменено оператором", job_id, operator)
    return ok


# ---------------------------------------------------------------------------
# Архив выполненных заданий
# ---------------------------------------------------------------------------
def archive_job(job_id, operator):
    """Переносит выполненное задание в архив.

    Архивируют только завершённые задания (done / cancelled), уже
    архивированные повторно не переносятся. Возвращает True при успехе.
    """
    init_db()
    engine = create_engine(str(get_connection_string()))
    ok = False
    try:
        with engine.begin() as conn:
            res = conn.execute(
                text("UPDATE auto_protocol_jobs SET Archived = 1, "
                     "Archived_At = :ts, Archived_By = :op "
                     "WHERE ID = :jid AND Status IN ('done', 'cancelled') "
                     "AND COALESCE(Archived, 0) = 0"),
                {'ts': datetime.now(), 'op': operator, 'jid': int(job_id)})
            ok = (res.rowcount == 1)
    finally:
        engine.dispose()
    if ok:
        log_message(f"Задание №{job_id} перенесено в архив оператором "
                    f"{operator}", job_id, operator)
    return ok


def restore_job(job_id, operator):
    """Возвращает задание из архива во вкладку «Выполненные»."""
    init_db()
    engine = create_engine(str(get_connection_string()))
    ok = False
    try:
        with engine.begin() as conn:
            res = conn.execute(
                text("UPDATE auto_protocol_jobs SET Archived = 0, "
                     "Archived_At = NULL, Archived_By = NULL "
                     "WHERE ID = :jid AND COALESCE(Archived, 0) = 1"),
                {'jid': int(job_id)})
            ok = (res.rowcount == 1)
    finally:
        engine.dispose()
    if ok:
        log_message(f"Задание №{job_id} возвращено из архива оператором "
                    f"{operator}", job_id, operator)
    return ok


def file_id_used(file_id, exclude_job_id=None):
    """Проверяет, было ли уже взято в работу задание с этим File_ID."""
    init_db()
    engine = create_engine(str(get_connection_string()))
    sql = ("SELECT ID, Operator, Status FROM auto_protocol_jobs "
           "WHERE File_ID = :fid AND Status IN ('processing', 'done')")
    params = {'fid': str(file_id)}
    if exclude_job_id is not None:
        sql += " AND ID != :jid"
        params['jid'] = int(exclude_job_id)
    df = pd.read_sql_query(text(sql), engine, params=params)
    engine.dispose()
    if df.empty:
        return None
    return df.iloc[0].to_dict()


# ---------------------------------------------------------------------------
# Поиск ожидаемых файлов в БД
# ---------------------------------------------------------------------------
def find_file_for_job(job):
    """Ищет в БД файл данных, соответствующий заданию.

    Критерий: точное совпадение имени файла (saunders.FileName) и установки
    (saunders.Machine = machines.IP для Machine_Name из задания).
    Дополнительно проверяется наличие индексной записи в таблице files.
    Возвращает dict {File_ID, FileName, Date} или None.
    """
    init_db()
    engine = create_engine(str(get_connection_string()))
    sql = ("SELECT s.`File_ID`, s.`FileName`, s.`Date` "
           "FROM `saunders` s "
           "JOIN `machines` m ON m.`IP` = s.`Machine` "
           "JOIN `files` f ON f.`ID` = s.`File_ID` "
           "WHERE m.`Name` = :mname AND s.`FileName` = :fname "
           "ORDER BY s.`File_ID` DESC")
    df = pd.read_sql_query(text(sql), engine,
                           params={'mname': job['Machine_Name'],
                                   'fname': job['File_Name']})
    engine.dispose()
    if df.empty:
        return None
    return df.iloc[0].to_dict()


def get_machine_ip(machine_name):
    """Возвращает IP установки по её имени из таблицы machines."""
    engine = create_engine(str(get_connection_string()))
    df = pd.read_sql_query(
        text("SELECT `IP` FROM `machines` WHERE `Name` = :mname"),
        engine, params={'mname': machine_name})
    engine.dispose()
    if df.empty:
        return None
    return str(df['IP'].iloc[0])


def get_machine_type(machine_name):
    """Возвращает тип установки (machines.Type) по её имени."""
    engine = create_engine(str(get_connection_string()))
    df = pd.read_sql_query(
        text("SELECT `Type` FROM `machines` WHERE `Name` = :mname"),
        engine, params={'mname': machine_name})
    engine.dispose()
    if df.empty:
        return None
    return str(df['Type'].iloc[0])


def spc_exists(spc_name):
    """Проверяет наличие спецификации с таким именем в таблице specification."""
    engine = create_engine(str(get_connection_string()))
    df = pd.read_sql_query(
        text("SELECT `Name` FROM `specification` WHERE `Name` = :spc"),
        engine, params={'spc': spc_name})
    engine.dispose()
    return not df.empty
