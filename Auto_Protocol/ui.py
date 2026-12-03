"""UI модуля «Автообработка протоколов (отложенный запуск)».

Окно с формой нового задания и тремя вкладками:
  * «Активные задания»  — waiting / processing / error (+ отмена);
  * «Выполненные»       — done / cancelled;
  * «Журнал»            — полный лог режима по всем операторам.

Окно регистрируется в window_manager и попадает в меню «Окна».
При создании первого окна запускается фоновый монитор (контроллер
регистрируется через builtins.register_controller).
"""
import traceback

import dearpygui.dearpygui as dpg
import pandas as pd

from Auto_Protocol import constants as C
from Auto_Protocol import db
from Auto_Protocol.monitor import controller
from Temperature_Measure.File_Select import get_machine_types_list
from Authorization.Login import LoginUser


def _current_operator():
    """Логин текущего оператора (Фамилия + Имя), как во всём проекте."""
    login = LoginUser.login
    if login and len(login) >= 6:
        return str(login[3]) + " " + str(login[5])
    return str(login[0]) if login else 'Неизвестный'


def _s(value, default=''):
    """NaN/None -> default, остальное -> str."""
    try:
        if value is None or pd.isna(value):
            return default
    except Exception:
        pass
    return str(value)


# ===========================================================================
#                       Создание окна (idempotent)
# ===========================================================================
def create_auto_protocol_window(dpg=None):
    if dpg is None:
        import dearpygui.dearpygui as dpg
    if dpg.does_item_exist(C.MAIN_WINDOW_TAG):
        dpg.configure_item(C.MAIN_WINDOW_TAG, show=True)
        try:
            dpg.focus_item(C.MAIN_WINDOW_TAG)
        except Exception:
            pass
        return
    _create_window(dpg)
    _register_window_manager(dpg)


def _create_window(dpg):
    with dpg.window(label="Автообработка протоколов (ожидание файлов)",
                    width=1050, height=640, pos=(80, 60),
                    tag=C.MAIN_WINDOW_TAG, no_collapse=True):
        # ------------------------------------------------ форма задания ---
        with dpg.collapsing_header(label="Новое задание", default_open=True,
                                   tag=C.NEW_JOB_GROUP_TAG):
            dpg.add_text("Установка (номер):")
            machines = [m for m in get_machine_types_list() if m != 'Все']
            dpg.add_combo(machines, tag=C.MACHINE_COMBO_TAG, width=280,
                          default_value=machines[0] if machines else '')
            dpg.add_input_text(label="Имя файла данных",
                               hint="точное имя файла, который появится в БД",
                               tag=C.FILE_NAME_TAG, width=280)
            dpg.add_input_text(label="Спецификация (необязательно)",
                               hint="пусто = автоматический подбор",
                               tag=C.SPC_NAME_TAG, width=280)
            dpg.add_input_text(label="Начальный номер (необязательно)",
                               hint="например T0001; пусто = T0001",
                               tag=C.NUMBERS_TAG, width=280)
            dpg.add_combo(list(C.OUTPUT_MODES_UI.keys()),
                          label="Вывод протокола", tag=C.OUTPUT_COMBO_TAG,
                          default_value='Файл', width=280)
            dpg.add_combo(['ПСИ', 'ОТК'], label="Тип протокола",
                          tag=C.PSI_TYPE_COMBO_TAG, default_value='ПСИ',
                          width=280)
            dpg.add_button(label="Создать задание",
                           tag=C.CREATE_JOB_BUTTON_TAG,
                           callback=on_create_job, user_data=dpg)
            dpg.add_text('', tag=C.AP_STATUS_TEXT_TAG, color=(255, 210, 60))

        # ------------------------------------------------ вкладки ----------
        with dpg.tab_bar(tag=C.TAB_BAR_TAG):
            with dpg.tab(label="Активные задания"):
                with dpg.group(horizontal=True):
                    dpg.add_button(label="Обновить",
                                   callback=lambda s, a, u: refresh_tables(u),
                                   user_data=dpg)
                dpg.add_text("Задания в статусе «Ожидание файла» ожидают "
                             "появления данных в БД. Задание можно отменить, "
                             "пока оно не взято в обработку.")
                with dpg.group(tag=C.ACTIVE_CONTAINER_TAG):
                    _build_active_table(dpg)
            with dpg.tab(label="Выполненные"):
                with dpg.group(horizontal=True):
                    dpg.add_button(label="Обновить",
                                   callback=lambda s, a, u: refresh_tables(u),
                                   user_data=dpg)
                with dpg.group(tag=C.DONE_CONTAINER_TAG):
                    _build_done_table(dpg)
            with dpg.tab(label="Журнал (все операторы)"):
                with dpg.group(horizontal=True):
                    dpg.add_button(label="Обновить",
                                   callback=lambda s, a, u: refresh_tables(u),
                                   user_data=dpg)
                    dpg.add_input_text(label="Фильтр по № задания",
                                       width=160, tag=C.LOG_FILTER_TAG,
                                       on_enter=True)
                with dpg.group(tag=C.LOG_CONTAINER_TAG):
                    _build_log_table(dpg)

    # центрирование окна
    try:
        from Temperature_Measure import _layout
        _layout.center_on_screen(C.MAIN_WINDOW_TAG)
    except Exception:
        pass

    # запуск монитора и подписка UI на события
    controller.on_event = _on_controller_event
    controller.start()
    try:
        import builtins
        if hasattr(builtins, 'register_controller'):
            builtins.register_controller(controller)
    except Exception:
        traceback.print_exc()
    refresh_tables(dpg)


# ===========================================================================
#                    Регистрация в window_manager
# ===========================================================================
def _register_window_manager(dpg):
    try:
        from window_manager import register, rebuild_menu
        register(C.MAIN_WINDOW_TAG, "Автообработка протоколов",
                 lambda: create_auto_protocol_window(dpg))
        rebuild_menu()
    except Exception as e:
        print(f"[Auto_Protocol] window_manager error: {e}")


# ===========================================================================
#                         События контроллера
# ===========================================================================
def _on_controller_event(event, payload):
    """Обновляет таблицы, когда окно открыто и пришло событие монитора."""
    try:
        if dpg.does_item_exist(C.MAIN_WINDOW_TAG):
            refresh_tables(dpg)
    except Exception:
        traceback.print_exc()


# ===========================================================================
#                          Создание задания
# ===========================================================================
def on_create_job(sender, data, dpg):
    try:
        machine = dpg.get_value(C.MACHINE_COMBO_TAG)
        file_name = (dpg.get_value(C.FILE_NAME_TAG) or '').strip()
        spc_name = (dpg.get_value(C.SPC_NAME_TAG) or '').strip()
        numbers = (dpg.get_value(C.NUMBERS_TAG) or '').strip()
        output_ui = dpg.get_value(C.OUTPUT_COMBO_TAG)
        output_mode = C.OUTPUT_MODES_UI.get(output_ui, C.OUT_FILE)
        psi_type = dpg.get_value(C.PSI_TYPE_COMBO_TAG) or 'ПСИ'

        if not machine:
            _set_status(dpg, "Выберите установку", error=True)
            return
        if not file_name:
            _set_status(dpg, "Укажите имя файла данных", error=True)
            return
        machine_ip = db.get_machine_ip(machine)
        if machine_ip is None:
            _set_status(dpg, f"Установка '{machine}' не найдена в БД",
                        error=True)
            return
        if spc_name and not db.spc_exists(spc_name):
            _set_status(dpg, f"Спецификация '{spc_name}' не найдена в БД — "
                             "проверьте имя", error=True)
            return
        if numbers:
            import re
            if not re.match(r'^[A-Za-z]{0,3}\d{1,6}$', numbers):
                _set_status(dpg, "Неверный формат начального номера "
                                 "(пример: T0001)", error=True)
                return

        operator = _current_operator()
        job_id = db.create_job(operator, machine, machine_ip, file_name,
                               spc_name=spc_name or None,
                               numbers_str=numbers or None,
                               output_mode=output_mode, psi_type=psi_type)
        _set_status(dpg, f"Задание №{job_id} создано — ожидание файла "
                         f"'{file_name}' от установки '{machine}'")
        dpg.set_value(C.FILE_NAME_TAG, '')
        refresh_tables(dpg)
    except Exception as exc:
        traceback.print_exc()
        _set_status(dpg, f"Ошибка создания задания: {exc}", error=True)


def _set_status(dpg, text, error=False):
    color = (255, 90, 90) if error else (120, 255, 120)
    try:
        dpg.configure_item(C.AP_STATUS_TEXT_TAG, default_value=text,
                           color=color)
    except Exception:
        print(f"[Auto_Protocol] {text}")


# ===========================================================================
#                        Таблицы журналов
# ===========================================================================
def _build_active_table(dpg):
    with dpg.table(header_row=True, row_background=True,
                   borders_innerH=True, borders_outerH=True,
                   borders_innerV=True, borders_outerV=True,
                   scrollX=True, scrollY=True,
                   policy=dpg.mvTable_SizingFixedFit,
                   tag=C.ACTIVE_TABLE_TAG):
        for label, width in (('ID', 40), ('Создано', 130),
                             ('Оператор', 140), ('Установка', 110),
                             ('Файл', 170), ('Спецификация', 170),
                             ('Номера', 70), ('Вывод', 90),
                             ('Тип', 50), ('Статус', 110),
                             ('Ошибка / примечание', 220), ('', 90)):
            dpg.add_table_column(label=label, width_fixed=True,
                                 init_width_or_weight=width)


def _build_done_table(dpg):
    with dpg.table(header_row=True, row_background=True,
                   borders_innerH=True, borders_outerH=True,
                   borders_innerV=True, borders_outerV=True,
                   scrollX=True, scrollY=True,
                   policy=dpg.mvTable_SizingFixedFit,
                   tag=C.DONE_TABLE_TAG):
        for label, width in (('ID', 40), ('Создано', 130),
                             ('Оператор', 140), ('Установка', 110),
                             ('Файл', 170), ('Спецификация', 170),
                             ('Вывод', 90), ('Статус', 100),
                             ('Measure_ID', 80), ('Протоколы', 300),
                             ('Завершено', 130), ('Ошибка', 200)):
            dpg.add_table_column(label=label, width_fixed=True,
                                 init_width_or_weight=width)


def _build_log_table(dpg):
    with dpg.table(header_row=True, row_background=True,
                   borders_innerH=True, borders_outerH=True,
                   borders_innerV=True, borders_outerV=True,
                   scrollX=True, scrollY=True,
                   policy=dpg.mvTable_SizingFixedFit,
                   tag=C.LOG_TABLE_TAG):
        for label, width in (('Время', 130), ('Оператор', 140),
                             ('Задание', 60), ('Уровень', 60),
                             ('Сообщение', 520)):
            dpg.add_table_column(label=label, width_fixed=True,
                                 init_width_or_weight=width)


def refresh_tables(dpg=None):
    """Перезаполняет все три таблицы из БД."""
    if dpg is None:
        import dearpygui.dearpygui as dpg
    try:
        _refresh_active(dpg)
        _refresh_done(dpg)
        _refresh_log(dpg)
    except Exception as exc:
        traceback.print_exc()
        print(f"[Auto_Protocol] refresh error: {exc}")


def _fmt_dt(value):
    if value is None or str(value) in ('NaT', 'None', ''):
        return ''
    return str(value)[:19]


def _output_label(mode):
    return {'file': 'Файл', 'print': 'Принтер',
            'both': 'Файл+Принтер'}.get(mode, mode or '')


def _refresh_active(dpg):
    df = db.list_jobs(statuses=C.ACTIVE_STATUSES, limit=C.MAX_JOB_ROWS)
    if dpg.does_item_exist(C.ACTIVE_TABLE_TAG):
        dpg.delete_item(C.ACTIVE_TABLE_TAG)
    if dpg.does_item_exist(C.ACTIVE_CONTAINER_TAG):
        dpg.delete_item(C.ACTIVE_CONTAINER_TAG)
    # контейнер пересоздаётся внутри вкладки «Активные задания»
    _rebuild_active_branch(dpg, df)


def _rebuild_active_branch(dpg, df):
    """Пересоздаёт контейнер активных заданий внутри своей вкладки."""
    # находим родителя — вкладку «Активные задания»
    parent = _tab_parent(dpg, 'Активные задания')
    with dpg.group(parent=parent, tag=C.ACTIVE_CONTAINER_TAG):
        with dpg.table(header_row=True, row_background=True,
                       borders_innerH=True, borders_outerH=True,
                       borders_innerV=True, borders_outerV=True,
                       scrollX=True, scrollY=True,
                       policy=dpg.mvTable_SizingFixedFit,
                       tag=C.ACTIVE_TABLE_TAG):
            for label, width in (('ID', 40), ('Создано', 130),
                                 ('Оператор', 140), ('Установка', 110),
                                 ('Файл', 170), ('Спецификация', 170),
                                 ('Номера', 70), ('Вывод', 90),
                                 ('Тип', 50), ('Статус', 110),
                                 ('Ошибка / примечание', 220), ('', 90)):
                dpg.add_table_column(label=label, width_fixed=True,
                                     init_width_or_weight=width)
            for _, job in df.iterrows():
                with dpg.table_row(parent=C.ACTIVE_TABLE_TAG):
                    dpg.add_text(str(job['ID']))
                    dpg.add_text(_fmt_dt(job['Created_At']))
                    dpg.add_text(_s(job['Operator']))
                    dpg.add_text(_s(job['Machine_Name']))
                    dpg.add_text(_s(job['File_Name']))
                    dpg.add_text(_s(job['Spc_Name'], 'авто-подбор'))
                    dpg.add_text(_s(job['Numbers_Str'], 'авто'))
                    dpg.add_text(_output_label(job['Output_Mode']))
                    dpg.add_text(_s(job['Psi_Type']))
                    status_label = C.STATUS_LABELS.get(job['Status'],
                                                       job['Status'])
                    color = ((255, 200, 60) if job['Status'] == C.ST_WAITING
                             else (90, 200, 255) if job['Status'] ==
                             C.ST_PROCESSING else (255, 90, 90))
                    dpg.add_text(status_label, color=color)
                    dpg.add_text(_s(job['Error_Text']))
                    if job['Status'] == C.ST_WAITING:
                        dpg.add_button(label="Отменить",
                                       small=True,
                                       user_data=[dpg, int(job['ID'])],
                                       callback=on_cancel_job)


def _refresh_done(dpg):
    df = db.list_jobs(statuses=C.FINISHED_STATUSES, limit=C.MAX_JOB_ROWS)
    if dpg.does_item_exist(C.DONE_TABLE_TAG):
        dpg.delete_item(C.DONE_TABLE_TAG)
    if dpg.does_item_exist(C.DONE_CONTAINER_TAG):
        dpg.delete_item(C.DONE_CONTAINER_TAG)
    parent = _tab_parent(dpg, 'Выполненные')
    with dpg.group(parent=parent, tag=C.DONE_CONTAINER_TAG):
        with dpg.table(header_row=True, row_background=True,
                       borders_innerH=True, borders_outerH=True,
                       borders_innerV=True, borders_outerV=True,
                       scrollX=True, scrollY=True,
                       policy=dpg.mvTable_SizingFixedFit,
                       tag=C.DONE_TABLE_TAG):
            for label, width in (('ID', 40), ('Создано', 130),
                                 ('Оператор', 140), ('Установка', 110),
                                 ('Файл', 170), ('Спецификация', 170),
                                 ('Вывод', 90), ('Статус', 100),
                                 ('Measure_ID', 80), ('Протоколы', 300),
                                 ('Завершено', 130), ('Ошибка', 200)):
                dpg.add_table_column(label=label, width_fixed=True,
                                     init_width_or_weight=width)
            for _, job in df.iterrows():
                with dpg.table_row(parent=C.DONE_TABLE_TAG):
                    dpg.add_text(str(job['ID']))
                    dpg.add_text(_fmt_dt(job['Created_At']))
                    dpg.add_text(_s(job['Operator']))
                    dpg.add_text(_s(job['Machine_Name']))
                    dpg.add_text(_s(job['File_Name']))
                    dpg.add_text(_s(job['Spc_Name'], 'авто-подбор'))
                    dpg.add_text(_output_label(job['Output_Mode']))
                    status_label = C.STATUS_LABELS.get(job['Status'],
                                                       job['Status'])
                    color = ((120, 255, 120) if job['Status'] == C.ST_DONE
                             else (200, 200, 200))
                    dpg.add_text(status_label, color=color)
                    dpg.add_text(_s(job['Measure_ID']))
                    dpg.add_text(_s(job['Protocol_File']))
                    dpg.add_text(_fmt_dt(job['Finished_At']))
                    dpg.add_text(_s(job['Error_Text']))


def _refresh_log(dpg):
    job_filter = ''
    try:
        job_filter = (dpg.get_value(C.LOG_FILTER_TAG) or '').strip()
    except Exception:
        pass
    job_id = int(job_filter) if job_filter.isdigit() else None
    df = db.list_log(limit=C.MAX_LOG_ROWS, job_id=job_id)
    if dpg.does_item_exist(C.LOG_TABLE_TAG):
        dpg.delete_item(C.LOG_TABLE_TAG)
    if dpg.does_item_exist(C.LOG_CONTAINER_TAG):
        dpg.delete_item(C.LOG_CONTAINER_TAG)
    parent = _tab_parent(dpg, 'Журнал (все операторы)')
    with dpg.group(parent=parent, tag=C.LOG_CONTAINER_TAG):
        with dpg.table(header_row=True, row_background=True,
                       borders_innerH=True, borders_outerH=True,
                       borders_innerV=True, borders_outerV=True,
                       scrollX=True, scrollY=True,
                       policy=dpg.mvTable_SizingFixedFit,
                       tag=C.LOG_TABLE_TAG):
            for label, width in (('Время', 130), ('Оператор', 140),
                                 ('Задание', 60), ('Уровень', 60),
                                 ('Сообщение', 520)):
                dpg.add_table_column(label=label, width_fixed=True,
                                     init_width_or_weight=width)
            for _, rec in df.iterrows():
                with dpg.table_row(parent=C.LOG_TABLE_TAG):
                    dpg.add_text(_fmt_dt(rec['Ts']))
                    dpg.add_text(_s(rec['Operator']))
                    dpg.add_text(_s(rec['Job_ID']))
                    level = str(rec['Level'] or 'INFO')
                    color = ((255, 90, 90) if level == 'ERROR'
                             else (255, 200, 60) if level == 'WARN'
                             else (220, 220, 220))
                    dpg.add_text(level, color=color)
                    dpg.add_text(_s(rec['Message']))


def _tab_parent(dpg, tab_label):
    """Возвращает tag внутренней группы вкладки по её заголовку."""
    try:
        children = dpg.get_item_children(C.TAB_BAR_TAG, 1) or []
        for child in children:
            if dpg.get_item_label(child) == tab_label:
                return child
    except Exception:
        pass
    return C.MAIN_WINDOW_TAG


# ===========================================================================
#                             Отмена задания
# ===========================================================================
def on_cancel_job(sender, data, user_data):
    dpg, job_id = user_data
    operator = _current_operator()
    ok = db.cancel_job(job_id, operator)
    if ok:
        _set_status(dpg, f"Задание №{job_id} отменено")
    else:
        _set_status(dpg, f"Задание №{job_id} нельзя отменить: оно уже "
                         "взято в обработку или завершено", error=True)
    refresh_tables(dpg)
