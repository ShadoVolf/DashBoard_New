"""Автоматический конвейер обработки задания модулю «Автообработка».

Полностью переиспользует пайплайн модуля обработки температурных
измерений (Temperature_Measure) без его модификации:

  1. load_measure_file_data      — данные файла (files/machines/saunders);
  2. get_file_inf_<тип>          — конфигурация слотов (партий) файла;
  3. позиции задания             — auto_protocol_job_items: на каждую
                                    партию (слот) файла — свой набор данных,
                                    как в ручном модуле: спецификации
                                    (несколько через ';'), номера
                                    (первый номер и/или карта
                                    «позиция: номер»), МСК, признак
                                    контрольных образцов (K.O.);
                                    задание без позиций (старый формат)
                                    обрабатывается по полям задания
                                    для всех слотов, как в v1.2;
  4. контрольные образцы (K.O.)  — партии, отмеченные в задании
                                    (Control_Slots или Is_Control позиции),
                                    обрабатываются по логике Control_RK
                                    модуля Temperature_Measure:
                                    МСК = 'K.O.', тип датчика T/RK
                                    по номиналу, номера из таблицы
                                    control_rk, спецификация
                                    контрольного образца;
  5. МСК                         — заданный оператором на позицию либо
                                    автоматически generate_msk_name();
  6. process_measure             — обработка температурного интервала
                                    (по каждой спецификации позиции);
  7. prepare_print_func          — сохранение результатов в БД (psidata /
                                    psidatatemp / psidata_spur);
  8. Report.create_protocol /
     Report.generate_pdf         — генерация PDF-протоколов (сводная
                                    таблица и распечатка температур);
  9. вывод                       — сохранение файла и/или печать (open_pdf).

На время обработки делается снимок состояния MEASURE_DATA (глобальное
состояние ручного модуля) и подменяется оператор задания в LoginUser;
по завершении всё восстанавливается. Если ручной модуль занят
(есть необработанные результаты), задание откладывается до следующего
цикла опроса.
"""
import re
import traceback
from datetime import datetime

import pandas as pd

from Temperature_Measure.measure_data_class import MEASURE_DATA
from Temperature_Measure.Analyze_Data import (load_measure_file_data,
                                              get_file_inf_KH7700,
                                              get_file_inf_TTS100,
                                              get_file_inf_W2200,
                                              get_file_inf_TCH2200,
                                              build_spc_combo_list)
from Temperature_Measure.Load_Data import (fill_numbers, load_numbers_list,
                                           test_numbers_dataframe,
                                           generate_msk_name,
                                           get_resonator_spc_psi_data)
from Temperature_Measure import Control_RK
from Temperature_Measure.Make_Measure import process_measure
from Temperature_Measure import Report
from Authorization.Login import LoginUser

from Auto_Protocol import constants as C
from Auto_Protocol import db
from Auto_Protocol import job_items

# Снимаемые атрибуты MEASURE_DATA (класс-статик ручного модуля)
_SNAPSHOT_ATTRS = (
    'measure_file', 'spc_select_data', 'numbers_select_dict', 'msk',
    'measure_data', 'etalon_type', 'etalon', 'measure_id', 'measure_id_otk',
    'measure_save', 'measure_save_otk', 'measure_print', 'measure_print_otk',
    'slot_count', 'active_slot_number',
)

_GET_FILE_INF = {
    'KH7700': get_file_inf_KH7700,
    'Transat': get_file_inf_TTS100,
    'Saunders': get_file_inf_W2200,
    'ТЧХ2200': get_file_inf_TCH2200,
}


# ---------------------------------------------------------------------------
# Снимок / восстановление состояния ручного модуля
# ---------------------------------------------------------------------------
def _copy_value(value):
    if hasattr(value, 'copy'):
        obj = value.copy()
        return obj
    if isinstance(value, dict):
        return dict(value)
    return value


def _snapshot_measure_data():
    return {attr: _copy_value(getattr(MEASURE_DATA, attr))
            for attr in _SNAPSHOT_ATTRS}


def _restore_measure_data(snapshot):
    for attr, value in snapshot.items():
        setattr(MEASURE_DATA, attr, value)


def _patch_operator(job_operator):
    """Подменяет Фамилию/Имя текущего пользователя на оператора задания.

    Возвращает исходный список LoginUser.login для восстановления.
    """
    old_login = list(LoginUser.login) if LoginUser.login else []
    parts = str(job_operator).split(' ', 1)
    fname = parts[0] if len(parts) > 0 else ''
    nname = parts[1] if len(parts) > 1 else ''
    if LoginUser.login and len(LoginUser.login) >= 6:
        LoginUser.login[3] = fname
        LoginUser.login[5] = nname
    return old_login


def _restore_operator(old_login):
    if old_login:
        LoginUser.login = old_login


# ---------------------------------------------------------------------------
# Вспомогательные функции задания номеров и контрольных слотов
# ---------------------------------------------------------------------------
def _truthy(value):
    """NaN/None -> False; 1/'1'/True -> True."""
    if value is None:
        return False
    try:
        if pd.isna(value):
            return False
    except Exception:
        pass
    return str(value).strip() in ('1', 'True', 'true', 'TRUE', 'yes')


def _clean(value):
    """NaN/None -> None, остальное -> непустая строка или None."""
    if value is None:
        return None
    try:
        if pd.isna(value):
            return None
    except Exception:
        pass
    text = str(value).strip()
    return text or None


def _parse_control_slots(job):
    """Контрольные слоты задания: строка '1,3' -> {'1', '3'}."""
    raw = job.get('Control_Slots')
    if raw is None:
        return set()
    try:
        if pd.isna(raw):
            return set()
    except Exception:
        pass
    out = set()
    for part in re.split(r'[,;\s]+', str(raw).strip()):
        if part.isdigit():
            out.add(str(int(part)))
    return out


def _norm_pos(pos):
    """Нормализация позиции: 'A001' -> 'A1' (как load_numbers_list)."""
    pos = str(pos)
    match = re.match(r'^([A-Za-z]+)(\d+)$', pos)
    if match:
        return match.group(1).upper() + str(int(match.group(2)))
    return pos


def _pos_circle(pos):
    """Буквенная часть позиции ('A12' -> 'A', 'L03' -> 'L')."""
    match = re.match(r'^([A-Za-z]+)', str(pos))
    return match.group(1).upper() if match else ''


def _pos_number(pos):
    """Числовая часть позиции ('A12' -> 12)."""
    match = re.match(r'^[A-Za-z]+(\d+)$', str(pos))
    return int(match.group(1)) if match else None


# ---------------------------------------------------------------------------
# Позиции задания (auto_protocol_job_items)
# ---------------------------------------------------------------------------
def _job_items(job):
    """Список позиций задания и признак «задание с позициями».

    Возвращает (items, explicit):
      * explicit=True — задание создано с позициями: обрабатываются только
        партии файла, перечисленные в позициях;
      * explicit=False — старый формат задания (без позиций): одна
        псевдо-позиция из полей задания применяется ко всем слотам файла
        (поведение версий <= 1.2).
    """
    try:
        df = db.list_job_items(job['ID'])
    except Exception:
        df = None
    if df is None or df.empty:
        return [job_items.build_legacy_item(job)], False

    items = []
    for _, r in df.iterrows():
        items.append({
            'slot': int(r['Slot_Num']),
            'control': _truthy(r.get('Is_Control')),
            'msk': _clean(r.get('Msk_Name')),
            'spc_list': job_items.normalize_spec_list(r.get('Spc_List')),
            'numbers': _clean(r.get('Numbers_Str')),
            'numbers_map': job_items.parse_numbers_map(r.get('Numbers_Map')),
            'circle': _clean(r.get('Circle_Name')),
            'hide_cap': _truthy(r.get('Hide_Load_Cap')),
            'start_pos': _clean(r.get('Start_Pos')),
            'end_pos': _clean(r.get('End_Pos')),
            'legacy': False,
        })
    items.sort(key=lambda it: it['slot'])
    return items, True


# ---------------------------------------------------------------------------
# Основная точка входа
# ---------------------------------------------------------------------------
def run_job(job, found_file):
    """Выполняет задание: обработка файла, сохранение, протоколы, вывод.

    :param job: dict задания (строка auto_protocol_jobs)
    :param found_file: dict {File_ID, FileName, Date} из saunders
    """
    job_id = job['ID']
    operator = job['Operator']
    psi_type = _clean(job.get('Psi_Type')) or 'ПСИ'
    output_mode = _clean(job.get('Output_Mode')) or C.OUT_FILE
    control_slots = _parse_control_slots(job)
    items, explicit_items = _job_items(job)
    if explicit_items:
        db.log_message(f"Задание №{job_id}: позиций в задании: {len(items)}"
                       + (f" (K.O.: {', '.join(str(it['slot']) for it in items if it['control'])}"
                          if any(it['control'] for it in items) else ''),
                       job_id, operator)

    # --- защита: ручной модуль занят (есть незавершённая обработка) ---
    if MEASURE_DATA.measure_data or MEASURE_DATA.slot_count:
        db.update_job(job_id, Status=C.ST_WAITING, File_ID=None,
                      Started_At=None)
        db.log_message(
            f"Задание №{job_id}: отложено — модуль «Измерения» занят "
            f"(есть незавершённая ручная обработка). Повтор при следующем "
            f"опросе.", job_id, operator, level='WARN')
        return

    file_id = str(found_file['File_ID'])
    file_name = str(found_file['FileName'])
    file_date = str(found_file['Date'])
    # строка в формате списка выбора ручного модуля: "ID ИмяФайла (Дата)"
    file_inf = f"{file_id} {file_name} ({file_date})"

    snapshot = _snapshot_measure_data()
    old_login = _patch_operator(operator)
    try:
        # --- 1. Данные файла ------------------------------------------------
        load_measure_file_data(file_inf)
        machine_type = MEASURE_DATA.measure_file['Machine_Type']
        archive = MEASURE_DATA.measure_file['Archive']
        db.log_message(f"Задание №{job_id}: файл загружен, тип установки "
                       f"'{machine_type}', архив={archive}", job_id, operator)

        getter = _GET_FILE_INF.get(machine_type)
        if getter is None:
            raise ValueError(f"Неизвестный тип установки: '{machine_type}'")
        file_data = getter(file_id, archive)
        if file_data is None or file_data.empty:
            raise ValueError("Не удалось получить конфигурацию файла "
                             f"(File_ID={file_id})")
        MEASURE_DATA.measure_file['Configuration'] = file_data
        MEASURE_DATA.slot_count = len(file_data)
        db.log_message(f"Задание №{job_id}: слотов (партий) в файле: "
                       f"{len(file_data)}", job_id, operator)
        if control_slots:
            db.log_message(f"Задание №{job_id}: контрольные слоты (K.O.): "
                           f"{', '.join(sorted(control_slots))}",
                           job_id, operator)

        # --- 2. Обработка партий файла --------------------------------------
        # При задании с позициями обрабатываются только партии, перечисленные
        # в позициях; без позиций (старый формат) — все партии файла.
        if explicit_items:
            declared = {it['slot'] for it in items}
            missing = sorted(s for s in declared
                             if not 1 <= s <= len(file_data))
            if missing:
                raise ValueError(
                    f"В файле {len(file_data)} партий, а в задании указаны "
                    f"партии {', '.join(str(s) for s in missing)} — "
                    f"проверьте задание")

        ok_slots, fail_slots, skipped_slots = [], [], []
        for index, row in file_data.iterrows():
            slot = str(index + 1)
            item = (job_items.find_item(items, index + 1)
                    if explicit_items else items[0])
            if explicit_items and item is None:
                skipped_slots.append(slot)
                db.log_message(
                    f"Задание №{job_id}: партия {slot} не задана в позициях "
                    f"задания — пропущена", job_id, operator, level='WARN')
                continue
            try:
                if (slot in control_slots) or (item and item.get('control')):
                    _process_control_slot(job, slot, row, psi_type,
                                          machine_type)
                else:
                    _process_slot(job, slot, row, psi_type, machine_type,
                                  item)
                ok_slots.append(slot)
                db.log_message(f"Задание №{job_id}: партия {slot} обработана",
                               job_id, operator)
            except Exception as exc:
                traceback.print_exc()
                fail_slots.append(slot)
                db.log_message(f"Задание №{job_id}: ошибка обработки партии "
                               f"{slot}: {exc}", job_id, operator,
                               level='ERROR')

        if not ok_slots:
            raise RuntimeError(
                "Все партии файла обработаны с ошибками"
                + (f" (пропущены без позиций: {', '.join(skipped_slots)})"
                   if skipped_slots else ""))

        # --- 3. Сохранение в БД и протоколы ---------------------------------
        protocol_files, temp_files = _save_and_print(job, psi_type,
                                                     output_mode)

        # --- 4. Завершение задания ------------------------------------------
        id_dict = (MEASURE_DATA.measure_id if psi_type == 'ПСИ'
                   else MEASURE_DATA.measure_id_otk)
        first_mid = next((v for v in id_dict.values()
                          if isinstance(v, int)), None)
        note = ''
        if fail_slots:
            note = f" (ошибки партий: {', '.join(fail_slots)})"
        if skipped_slots:
            note += (f" (без позиций задания, пропущены: "
                     f"{', '.join(skipped_slots)})")
        db.update_job(job_id, Status=C.ST_DONE, Measure_ID=first_mid,
                      Protocol_File='; '.join(protocol_files) or None,
                      Temp_Print_File='; '.join(temp_files) or None,
                      Error_Text=note.strip() or None,
                      Finished_At=datetime.now())
        db.log_message(
            f"Задание №{job_id} выполнено. Measure_ID={first_mid}, "
            f"протоколов: {len(protocol_files)}, распечаток температур: "
            f"{len(temp_files)}{note}",
            job_id, operator)
    finally:
        _restore_measure_data(snapshot)
        _restore_operator(old_login)


# ---------------------------------------------------------------------------
# Обработка одного слота (партии)
# ---------------------------------------------------------------------------
def _process_slot(job, slot, row, psi_type, machine_type, item=None):
    job_id = job['ID']
    item = item or {}

    # --- спецификации: заданные оператором на позицию либо авто-подбор ---
    spc_names = list(item.get('spc_list') or [])
    if spc_names:
        for spc_name in spc_names:
            spc_data = get_resonator_spc_psi_data(spc_name)
            if spc_data is None or spc_data.empty:
                raise ValueError(f"Спецификация '{spc_name}' не найдена")
            MEASURE_DATA.add_spc_to_list(slot, spc_data)
        db.log_message(f"Задание №{job_id}: партия {slot}, спецификации: "
                       f"{', '.join(spc_names)}", job_id, job['Operator'])
    else:
        spc_list = build_spc_combo_list(row)
        if not spc_list or spc_list[0] in ('Нет', '', None):
            raise ValueError("Авто-подбор не нашёл спецификацию для партии "
                             f"{slot}")
        spc_name = spc_list[0]
        spc_data = get_resonator_spc_psi_data(spc_name)
        if spc_data is None or spc_data.empty:
            raise ValueError(f"Спецификация '{spc_name}' не найдена")
        MEASURE_DATA.add_spc_to_list(slot, spc_data)
        db.log_message(f"Задание №{job_id}: партия {slot}, спецификация "
                       f"'{spc_name}' (авто-подбор)", job_id, job['Operator'])

    # --- номера: по позиции задания (карта или круг/диапазон) ---
    _apply_numbers(item, slot, machine_type, job_id=job['ID'])

    # --- МСК: заданный оператором либо автоматическая генерация ---
    msk = _clean(item.get('msk'))
    if msk:
        MEASURE_DATA.add_msk(slot, msk)
        db.log_message(f"Задание №{job_id}: партия {slot}, МСК {msk} "
                       f"(задан оператором)", job_id, job['Operator'])
    else:
        msk = generate_msk_name()
        MEASURE_DATA.add_msk(slot, msk)
        db.log_message(f"Задание №{job_id}: партия {slot}, МСК {msk}",
                       job_id, job['Operator'])

    # --- обработка температурного интервала (по каждой спецификации) ---
    process_measure(slot)


def _apply_numbers(item, slot, machine_type, job_id=None):
    """Назначает номера партии по позиции задания.

    Точная карта (Numbers_Map): номера из карты назначаются позициям файла
    по имени позиции ('A1' -> 'T0001'); позиции карты, отсутствующие в
    файле, — предупреждение в лог.

    Без карты: как раньше — по кругу позиции (справочник
    auto_protocol_circle_types) с границами Start_Pos/End_Pos и
    начальным номером (Numbers_Str) или T0001; без круга — заполнение
    от первой до последней позиции файла.
    """
    numbers_map = item.get('numbers_map') or {}

    df_sorted = load_numbers_list(slot)
    pos_list = df_sorted['Positions'].to_list()

    if numbers_map:
        norm_map = {job_items.normalize_pos(p): n
                    for p, n in numbers_map.items()}
        found = []
        for idx, pos in zip(df_sorted.index, pos_list):
            norm = job_items.normalize_pos(pos)
            if norm in norm_map:
                df_sorted.at[idx, 'Numbers'] = norm_map[norm]
                found.append(norm)
        MEASURE_DATA.set_numbers_list(slot, df_sorted)
        missing = sorted(set(norm_map) - set(found))
        if missing:
            db.log_message(
                f"Партия {slot}: позиции карты номеров отсутствуют в файле: "
                f"{', '.join(missing)} — пропущены", job_id, level='WARN')
        db.log_message(
            f"Партия {slot}, номера по карте: {len(found)} из "
            f"{len(norm_map)}", job_id)
        test_numbers_dataframe(slot)
        return

    circle = _clean(item.get('circle'))
    circle = circle.upper() if circle else None

    if circle:
        circle_pos = [p for p in pos_list
                      if _pos_circle(p) == circle]
        if not circle_pos:
            raise ValueError(f"В файле нет позиций круга '{circle}' "
                             f"(партия {slot})")

        if item.get('hide_cap'):
            circle_row = db.get_circle(machine_type, circle)
            cap = None
            if circle_row is not None:
                cap_raw = circle_row.get('Load_Cap_Position')
                if cap_raw is not None and not pd.isna(cap_raw):
                    cap = int(cap_raw)
            if cap is not None:
                circle_pos = [p for p in circle_pos
                              if _pos_number(p) != cap]
                db.log_message(
                    f"Партия {slot}, круг {circle}: позиция под нагрузочную "
                    f"ёмкость ({circle}{cap}) исключена", job_id)
            else:
                db.log_message(
                    f"Партия {slot}, круг {circle}: в справочнике нет "
                    f"позиции под ёмкость — исключать нечего", job_id,
                    level='WARN')

        if not circle_pos:
            raise ValueError(f"Все позиции круга '{circle}' исключены "
                             f"(партия {slot})")

        # границы ручного задания номеров (Start_Pos/End_Pos)
        start_pos = _clean(item.get('start_pos'))
        end_pos = _clean(item.get('end_pos'))
        norm = [_norm_pos(p) for p in circle_pos]
        try:
            i1 = norm.index(_norm_pos(start_pos)) if start_pos else 0
            i2 = norm.index(_norm_pos(end_pos)) if end_pos else \
                len(circle_pos) - 1
            if i1 > i2:
                i1, i2 = i2, i1
            circle_pos = circle_pos[i1:i2 + 1]
        except ValueError:
            db.log_message(
                f"Партия {slot}: границы номеров ({start_pos}..{end_pos}) "
                f"не найдены в файле — используется весь круг {circle}",
                job_id, level='WARN')

        pos_list = circle_pos
        db.log_message(
            f"Партия {slot}, круг {circle}: позиции "
            f"{_norm_pos(pos_list[0])}..{_norm_pos(pos_list[-1])} "
            f"({len(pos_list)} шт.)", job_id)

    first_number = _clean(item.get('numbers')) or 'T0001'
    fill_numbers(pos_list[0], pos_list[-1], first_number, slot)
    test_numbers_dataframe(slot)


def _process_control_slot(job, slot, row, psi_type, machine_type):
    """Обработка слота с контрольным образцом (K.O.).

    Логика повторяет ручной режим Temperature_Measure:
    Control_RK.load_control_rk (МСК = 'K.O.', тип датчика по номиналу,
    авто-подбор спецификаций контрольного образца) и окно задания
    номеров в режиме K.O. (номера из таблицы control_rk).
    """
    job_id = job['ID']
    operator = job['Operator']

    # МСК = K.O. (контрольный образец)
    MEASURE_DATA.add_msk(slot, C.CONTROL_MSK)

    # тип контрольного датчика по номиналу (как в Control_RK.load_control_rk)
    m_data = MEASURE_DATA.get_setupnum_data(slot)
    nominal = float(m_data['Номинал'])
    if 21910000 < nominal < 22070000:
        control_type = 'T'
    else:
        control_type = 'RK'
    MEASURE_DATA.set_control_type(slot, control_type)
    db.log_message(f"Задание №{job_id}: слот {slot} — контрольный образец "
                   f"(K.O.), тип датчика {control_type}, номинал "
                   f"{nominal:.0f} Гц", job_id, operator)

    # номера контрольных образцов из БД (control_rk)
    numbers_list, numbers_df = Control_RK.load_control_rk_numbers(slot)
    if not numbers_list:
        raise ValueError("Не найдены номера контрольных образцов в БД "
                         f"(control_rk, тип {control_type}, номинал "
                         f"{nominal / 1e6:.3f} МГц)")

    df = load_numbers_list(slot)
    if len(numbers_list) < len(df):
        raise ValueError(f"В control_rk меньше номеров ({len(numbers_list)}), "
                         f"чем позиций ({len(df)})")
    for i, idx in enumerate(df.index):
        df.at[idx, 'Numbers'] = numbers_list[i]
    MEASURE_DATA.set_numbers_list(slot, df)
    db.log_message(f"Задание №{job_id}: слот {slot}, номера контрольных "
                   f"образцов: {', '.join(numbers_list[:len(df)])}",
                   job_id, operator)

    # спецификация контрольного образца: по номерам из БД,
    # иначе авто-подбор по номиналу (find_control_spec)
    spc_name = Control_RK.is_numbers_in_db(slot)
    if spc_name is None:
        spc_list = Control_RK.find_control_spec(nominal)
        spc_name = spc_list[0] if spc_list else None
    if spc_name is None:
        raise ValueError("Не найдена спецификация контрольного образца "
                         f"(номинал {nominal:.0f} Гц)")
    spc_data = get_resonator_spc_psi_data(spc_name)
    if spc_data is None or spc_data.empty:
        raise ValueError(f"Спецификация '{spc_name}' не найдена")
    MEASURE_DATA.delete_spc_slot(slot)
    MEASURE_DATA.add_spc_to_list(slot, spc_data)
    db.log_message(f"Задание №{job_id}: слот {slot}, спецификация "
                   f"контрольного образца '{spc_name}'", job_id, operator)

    # МСК не генерируется (K.O.); обработка с коррекцией по эталону
    process_measure(slot)


# ---------------------------------------------------------------------------
# Сохранение результатов и вывод протоколов
# ---------------------------------------------------------------------------
def _save_and_print(job, psi_type, output_mode):
    """Для каждой обработанной партии: сохранение в БД + PDF + вывод.

    Партии контрольных образцов (МСК = 'K.O.') в БД и протоколы
    не выводятся — их результаты используются только для коррекции.
    Возвращает (список путей протоколов, список путей распечаток
    температур).
    """
    job_id = job['ID']
    operator = job['Operator']
    protocol_files = []
    temp_files = []
    print_select = MEASURE_DATA.get_protokol_print_sel()

    results = sorted(MEASURE_DATA.measure_data.values(),
                     key=lambda v: int(v['Slot']))
    for value in results:
        slot = value['Slot']
        file_slot = value['File_Slot']

        # контрольный образец: сохранение/печать не выполняются
        if MEASURE_DATA.get_msk(file_slot) == C.CONTROL_MSK:
            db.log_message(
                f"Задание №{job_id}: партия {file_slot} — контрольный "
                f"образец (K.O.), сохранение и протокол не выполняются",
                job_id, operator)
            continue

        if psi_type == 'ПСИ':
            data = value['Psi_Data']
            data_status = value['Psi_Data_Status']
            spc_map = value['Spc_Map']
            stat_df = value['Psi_Stat']
        else:
            data = value['OTK_Data']
            data_status = value['OTK_Data_Status']
            spc_map = value['Spc_Map_OTK']
            stat_df = value['OTK_Stat']
        if len(data) == 0:
            db.log_message(
                f"Задание №{job_id}: партия {file_slot} не содержит данных "
                f"{psi_type} — протокол не формируется", job_id, operator,
                level='WARN')
            continue

        # кортеж в формате user_data кнопок «Сохранить/Печать» ручного модуля
        df = (data, data_status, spc_map, stat_df, value['Spc'], file_slot,
              psi_type, value['Result'], value['Data_Temp'], None, slot)

        # импорт здесь — чтобы не тянуть UI-модуль при загрузке пакета
        from Temperature_Measure.Measure_windows import prepare_print_func
        # сохранение результатов в основную БД (аналог кнопки «Сохранить»)
        (print_data, print_status, print_headers, p_spc_map, print_view_dict,
         p_stat_df, print_data_temp, mid) = prepare_print_func(
            df, False, 'Numbers')

        # --- генерация PDF-протоколов ---
        slot_files = []
        if print_select.get('Main_Table', True):
            filename = Report.create_protocol(
                print_data, print_status, print_headers, p_spc_map,
                print_view_dict, p_stat_df, mid,
                Report.generate_filename(mid))
            protocol_files.append(filename)
            slot_files.append(filename)
            db.log_message(f"Задание №{job_id}: партия {file_slot}, протокол "
                           f"сводной таблицы Measure_ID={mid}: {filename}",
                           job_id, operator)
        if print_select.get('Temperatures_Table', True):
            filename_print = Report.generate_pdf(
                mid, print_view_dict, value['Data_Temp'],
                Report.generate_filename(mid, print_version=True),
                num_columns=4)
            temp_files.append(filename_print)
            slot_files.append(filename_print)
            db.log_message(f"Задание №{job_id}: партия {file_slot}, "
                           f"распечатка температур Measure_ID={mid}: "
                           f"{filename_print}",
                           job_id, operator)

        # --- вывод: файл и/или печать ---
        if output_mode in (C.OUT_PRINT, C.OUT_BOTH):
            for path in slot_files:
                db.log_message(f"Задание №{job_id}: партия {file_slot} — "
                               f"вывод на печать: {path}", job_id, operator)
                Report.open_pdf(path)

    return protocol_files, temp_files
