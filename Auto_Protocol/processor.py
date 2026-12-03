"""Автоматический конвейер обработки задания модулем «Автообработка».

Полностью переиспользует пайплайн модуля обработки температурных
измерений (Temperature_Measure) без его модификации:

  1. load_measure_file_data      — данные файла (files/machines/saunders);
  2. get_file_inf_<тип>          — конфигурация слотов (партий) файла;
  3. спецификация                — заданная оператором либо авто-подбор
                                    (build_spc_combo_list, как в ручном режиме);
  4. номера                      — заданный оператором начальный номер либо
                                    T0001 (fill_numbers);
  5. МСК                         — автоматически generate_msk_name();
  6. process_measure             — обработка температурного интервала;
  7. prepare_print_func          — сохранение результатов в БД (psidata /
                                    psidatatemp / psidata_spur);
  8. Report.create_protocol /
     Report.generate_pdf         — генерация PDF-протоколов;
  9. вывод                       — сохранение файла и/или печать (open_pdf).

На время обработки делается снимок состояния MEASURE_DATA (глобальное
состояние ручного модуля) и подменяется оператор задания в LoginUser;
по завершении всё восстанавливается. Если ручной модуль занят
(есть необработанные результаты), задание откладывается до следующего
цикла опроса.
"""
import traceback
from datetime import datetime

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
from Temperature_Measure.Make_Measure import process_measure
from Temperature_Measure import Report
from Authorization.Login import LoginUser

from Auto_Protocol import constants as C
from Auto_Protocol import db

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
# Основная точка входа
# ---------------------------------------------------------------------------
def run_job(job, found_file):
    """Выполняет задание: обработка файла, сохранение, протоколы, вывод.

    :param job: dict задания (строка auto_protocol_jobs)
    :param found_file: dict {File_ID, FileName, Date} из saunders
    """
    job_id = job['ID']
    operator = job['Operator']
    psi_type = job['Psi_Type'] or 'ПСИ'
    output_mode = job['Output_Mode'] or C.OUT_FILE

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

        # --- 2. Обработка всех слотов ---------------------------------------
        ok_slots, fail_slots = [], []
        for index, row in file_data.iterrows():
            slot = str(index + 1)
            try:
                _process_slot(job, slot, row, psi_type)
                ok_slots.append(slot)
                db.log_message(f"Задание №{job_id}: слот {slot} обработан",
                               job_id, operator)
            except Exception as exc:
                traceback.print_exc()
                fail_slots.append(slot)
                db.log_message(f"Задание №{job_id}: ошибка обработки слота "
                               f"{slot}: {exc}", job_id, operator,
                               level='ERROR')

        if not ok_slots:
            raise RuntimeError("Все слоты файла обработаны с ошибками")

        # --- 3. Сохранение в БД и протоколы ---------------------------------
        protocol_files = _save_and_print(job, psi_type, output_mode)

        # --- 4. Завершение задания ------------------------------------------
        id_dict = (MEASURE_DATA.measure_id if psi_type == 'ПСИ'
                   else MEASURE_DATA.measure_id_otk)
        first_mid = next((v for v in id_dict.values()
                          if isinstance(v, int)), None)
        note = ''
        if fail_slots:
            note = f" (ошибки слотов: {', '.join(fail_slots)})"
        db.update_job(job_id, Status=C.ST_DONE, Measure_ID=first_mid,
                      Protocol_File='; '.join(protocol_files),
                      Error_Text=note.strip() or None,
                      Finished_At=datetime.now())
        db.log_message(
            f"Задание №{job_id} выполнено. Measure_ID={first_mid}, "
            f"протоколы: {len(protocol_files)} шт.{note}",
            job_id, operator)
    finally:
        _restore_measure_data(snapshot)
        _restore_operator(old_login)


# ---------------------------------------------------------------------------
# Обработка одного слота (партии)
# ---------------------------------------------------------------------------
def _process_slot(job, slot, row, psi_type):
    job_id = job['ID']

    # --- спецификация: задана оператором либо авто-подбор ---
    if job['Spc_Name']:
        spc_name = job['Spc_Name']
    else:
        spc_list = build_spc_combo_list(row)
        if not spc_list or spc_list[0] in ('Нет', '', None):
            raise ValueError("Авто-подбор не нашёл спецификацию для слота "
                             f"{slot}")
        spc_name = spc_list[0]
    spc_data = get_resonator_spc_psi_data(spc_name)
    if spc_data is None or spc_data.empty:
        raise ValueError(f"Спецификация '{spc_name}' не найдена")
    MEASURE_DATA.add_spc_to_list(slot, spc_data)
    db.log_message(f"Задание №{job_id}: слот {slot}, спецификация "
                   f"'{spc_name}'", job_id, job['Operator'])

    # --- номера: заданный начальный номер либо T0001 ---
    df_sorted = load_numbers_list(slot)
    pos_list = df_sorted['Positions'].to_list()
    first_number = (job['Numbers_Str'] or 'T0001').strip() or 'T0001'
    fill_numbers(pos_list[0], pos_list[-1], first_number, slot)
    test_numbers_dataframe(slot)

    # --- МСК: автоматическая генерация ---
    msk = generate_msk_name()
    MEASURE_DATA.add_msk(slot, msk)
    db.log_message(f"Задание №{job_id}: слот {slot}, МСК {msk}",
                   job_id, job['Operator'])

    # --- обработка температурного интервала ---
    process_measure(slot)


# ---------------------------------------------------------------------------
# Сохранение результатов и вывод протоколов
# ---------------------------------------------------------------------------
def _save_and_print(job, psi_type, output_mode):
    """Для каждого обработанного слота: сохранение в БД + PDF + вывод.

    Возвращает список путей созданных файлов протоколов.
    """
    job_id = job['ID']
    operator = job['Operator']
    protocol_files = []
    print_select = MEASURE_DATA.get_protokol_print_sel()

    results = sorted(MEASURE_DATA.measure_data.values(),
                     key=lambda v: int(v['Slot']))
    for value in results:
        slot = value['Slot']
        file_slot = value['File_Slot']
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
                f"Задание №{job_id}: слот {slot} не содержит данных "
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
            slot_files.append(filename)
            db.log_message(f"Задание №{job_id}: слот {slot}, протокол "
                           f"сводной таблицы Measure_ID={mid}: {filename}",
                           job_id, operator)
        if print_select.get('Temperatures_Table', True):
            filename_print = Report.generate_pdf(
                mid, print_view_dict, value['Data_Temp'],
                Report.generate_filename(mid, print_version=True),
                num_columns=4)
            slot_files.append(filename_print)
            db.log_message(f"Задание №{job_id}: слот {slot}, распечатка "
                           f"температур Measure_ID={mid}: {filename_print}",
                           job_id, operator)
        protocol_files.extend(slot_files)

        # --- вывод: файл и/или печать ---
        if output_mode in (C.OUT_PRINT, C.OUT_BOTH):
            for path in slot_files:
                db.log_message(f"Задание №{job_id}: слот {slot} — вывод на "
                               f"печать: {path}", job_id, operator)
                Report.open_pdf(path)

    return protocol_files
