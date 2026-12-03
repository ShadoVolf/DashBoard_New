"""Слой БД модуля «Автообработка протоколов».

Таблицы (создаются автоматически при первом запуске):
  * auto_protocol_jobs — общий журнал заданий (все операторы);
  * auto_protocol_log  — полный лог работы режима от всех операторов.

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


# ---------------------------------------------------------------------------
# Инициализация таблиц
# ---------------------------------------------------------------------------
def init_db():
    """Создаёт таблицы журнала заданий и лога, если их ещё нет."""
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
        ]
        with engine.begin() as conn:
            for stmt in stmts:
                conn.execute(text(stmt))
        engine.dispose()
        _initialized = True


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
# Задания: создание / чтение / изменение статуса
# ---------------------------------------------------------------------------
def create_job(operator, machine_name, machine_ip, file_name, spc_name=None,
               numbers_str=None, output_mode='file', psi_type='ПСИ'):
    """Создаёт задание в статусе waiting, возвращает его ID."""
    init_db()
    engine = create_engine(str(get_connection_string()))
    with engine.begin() as conn:
        res = conn.execute(
            text("INSERT INTO auto_protocol_jobs (Created_At, Operator, "
                 "Machine_Name, Machine_IP, File_Name, Spc_Name, Numbers_Str, "
                 "Output_Mode, Psi_Type, Status) "
                 "VALUES (:ts, :op, :mname, :mip, :fname, :spc, :nums, "
                 ":outm, :ptype, :st)"),
            {'ts': datetime.now(), 'op': operator, 'mname': machine_name,
             'mip': machine_ip, 'fname': file_name, 'spc': spc_name,
             'nums': numbers_str, 'outm': output_mode, 'ptype': psi_type,
             'st': 'waiting'})
        job_id = res.lastrowid
    engine.dispose()
    log_message(f"Создано задание №{job_id}: установка '{machine_name}', "
                f"файл '{file_name}', спецификация='{spc_name or 'авто'}', "
                f"номера='{numbers_str or 'авто'}', вывод={output_mode}, "
                f"тип={psi_type}", job_id, operator)
    return job_id


def list_jobs(statuses=None, limit=200):
    """Возвращает задания (DataFrame), при statuses=None — все."""
    init_db()
    engine = create_engine(str(get_connection_string()))
    sql = ("SELECT ID, Created_At, Operator, Machine_Name, Machine_IP, "
           "File_Name, Spc_Name, Numbers_Str, Output_Mode, Psi_Type, Status, "
           "File_ID, Measure_ID, Protocol_File, Error_Text, Started_At, "
           "Finished_At FROM auto_protocol_jobs")
    params = {'lim': int(limit)}
    if statuses:
        placeholders = []
        for i, st in enumerate(statuses):
            placeholders.append(f":st{i}")
            params[f'st{i}'] = st
        sql += " WHERE Status IN (" + ", ".join(placeholders) + ")"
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


def spc_exists(spc_name):
    """Проверяет наличие спецификации с таким именем в таблице specification."""
    engine = create_engine(str(get_connection_string()))
    df = pd.read_sql_query(
        text("SELECT `Name` FROM `specification` WHERE `Name` = :spc"),
        engine, params={'spc': spc_name})
    engine.dispose()
    return not df.empty
