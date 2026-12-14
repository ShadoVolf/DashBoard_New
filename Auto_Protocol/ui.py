"""UI модуля «Автообработка протоколов (отложенный запуск)».

Окно с формой нового задания и четырьмя вкладками:
  * «Активные задания»            — waiting / processing / error (+ отмена);
  * «Выполненные (все операторы)» — done / cancelled, печат протокола и
                                    распечатки температур (две кнопки),
                                    перенос в архив;
  * «Архив»                        — выполненные задания, убранные
                                    операторами в архив (+ возврат);
  * «Журнал»                       — полный лог режима по всем операторам.

Форма нового задания содержит таблицу «Позиции задания (МСК/партии)»:
на каждую партию (слот) ожидаемого файла — своя строка с данными,
как в ручном модуле Temperature_Measure (окно «Обработка измерений»):
контрольные образцы (К.О.), МСК, спецификации (несколько, через
окно выбора с фильтром), номера и позиции (кнопка «Номера...»
открывает форму с выбором круга и картой позиций).

Размер и позиция окна считаются от клиентской области вьюпорта
(Temperature_Measure._layout) и занимают почти весь экран.

Окно регистрируется в window_manager и попадает в меню «Окна».
При создании первого окна запускается фоновый монитор (контроллер
регистрируется через builtins.register_controller).
"""
import os
import re
import traceback

import dearpygui.dearpygui as dpg
import pandas as pd

from theme_settings import ui_theme
from Auto_Protocol import constants as C
from Auto_Protocol import db
from Auto_Protocol import job_items
from Auto_Protocol import numbers_form
from Auto_Protocol.text import to_ascii
from Auto_Protocol.monitor import controller
from Temperature_Measure.File_Select import get_machine_types_list
from Authorization.Login import LoginUser

# Заголовки вкладок (для поиска родителя таблиц)
TAB_ACTIVE = 'Активные задания'
TAB_DONE = 'Выполненные (все операторы)'
TAB_ARCHIVE = 'Архив'
TAB_LOG = 'Журнал (все операторы)'

# Локальное состояние позиций нового задания (таблица «Позиции задания»):
# по одному dict на партию (слот) ожидаемого файла.
_JOB_ROWS = []

# Строка, для которой открыто окно выбора спецификаций (индекс в _JOB_ROWS)
_SPEC_ROW = {'index': None}


def _current_operator():
    """Логин текущего оператора (Фамилия + Имя), как во всём проекте."""
    login = LoginUser.login
    if login and len(login) >= 6:
        return str(login[3]) + " " + str(login[5])
    return str(login[0]) if login else 'Неизвестный'


def _s(value, default=''):
    """NaN/None -> default, остальное -> str без спецсимволов."""
    try:
        if value is None or pd.isna(value):
            return default
    except Exception:
        pass
    return to_ascii(str(value))


# ===========================================================================
#              Состояние позиций нового задания (таблица формы)
# ===========================================================================
def _new_job_row(slot):
    """Новая строка позиции задания с значениями по умолчанию."""
    return {
        'slot': int(slot),
        'control': False,       # партия — контрольные образцы (K.O.)
        'msk': '',              # МСК партии ('' = авто-генерация)
        'spc': [],              # спецификации ([] = авто-подбор)
        'numbers': '',          # первый номер ('' = T0001)
        'numbers_map': None,    # карта «позиция: номер» (из формы номеров)
        'circle': None,         # круг (из формы номеров)
        'circle_type': None,
        'hide_cap': False,
        'start_pos': None,
        'end_pos': None,
    }


def _default_job_rows():
    """Стартовый набор позиций: одна партия со значениями по умолчанию."""
    return [_new_job_row(1)]


def reset_job_form():
    """Сбрасывает позиции нового задания к одной строке по умолчанию."""
    _JOB_ROWS.clear()
    _JOB_ROWS.extend(_default_job_rows())
    _SPEC_ROW['index'] = None


def _sync_rows_from_widgets(dpg):
    """Переносит значения полей ввода таблицы в состояние строк.

    Вызывается перед пересозданием таблицы и при создании задания —
    иначе введённый текст теряется при rebuild.
    """
    for i, row in enumerate(_JOB_ROWS):
        for key, tag in (('msk', f"ap_item_msk_{i}"),
                         ('numbers', f"ap_item_num_{i}")):
            if dpg.does_item_exist(tag):
                try:
                    row[key] = str(dpg.get_value(tag) or '').strip()
                except Exception:
                    pass
        slot_tag = f"ap_item_slot_{i}"
        if dpg.does_item_exist(slot_tag):
            try:
                value = dpg.get_value(slot_tag)
                if isinstance(value, (list, tuple)):
                    value = value[0] if value else row['slot']
                row['slot'] = max(1, int(value))
            except Exception:
                pass


def apply_item_numbers(dpg, index, circle, circle_type, hide_cap,
                       start_pos, end_pos, first_number, numbers_map):
    """Применяет выбор формы номеров к строке позиции задания.

    Вызывается из numbers_form.on_save (ленивый импорт ui там).
    Сначала переносит текущие значения полей строки (МСК/номер),
    затем перекрывает их выбором формы номеров.
    """
    if not 0 <= index < len(_JOB_ROWS):
        return
    try:
        _sync_rows_from_widgets(dpg)
    except Exception:
        pass
    row = _JOB_ROWS[index]
    row['circle'] = circle
    row['circle_type'] = circle_type
    row['hide_cap'] = bool(hide_cap)
    row['start_pos'] = start_pos
    row['end_pos'] = end_pos
    if first_number:
        row['numbers'] = first_number
    row['numbers_map'] = numbers_map
    try:
        if dpg is None:
            import dearpygui.dearpygui as dpg
        if dpg.does_item_exist(C.ITEMS_TABLE_TAG):
            _rebuild_items_table(dpg, sync=False)
    except Exception:
        traceback.print_exc()


# ===========================================================================
#                       Создание окна (idempotent)
# ===========================================================================
def _window_rect():
    """Прямоугольник главного окна по размеру экрана (вьюпорта).

    Форма занимает почти весь экран: небольшие отступы по краям.
    """
    try:
        from Temperature_Measure import _layout
        return _layout.dialog_rect(fraction_w=0.97, fraction_h=0.97,
                                   min_w=1000, min_h=640,
                                   max_w=3840, max_h=2160)
    except Exception:
        return (20, 20), (1400, 900)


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
    if not _JOB_ROWS:
        reset_job_form()
    _create_window(dpg)
    _register_window_manager(dpg)


def _create_window(dpg):
    pos, size = _window_rect()
    with dpg.window(label="Автообработка протоколов (ожидание файлов)",
                    width=size[0], height=size[1], pos=pos,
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

            dpg.add_text("Позиции задания (МСК/партии): на каждую партию "
                         "файла — своя строка со спецификациями, номерами "
                         "и МСК; партия может быть контрольными образцами "
                         "(K.O.)", wrap=0)
            with dpg.group(tag=C.ITEMS_CONTAINER_TAG):
                _rebuild_items_table(dpg)
            with dpg.group(horizontal=True):
                dpg.add_button(label="Добавить позицию",
                               tag=C.ADD_ITEM_BUTTON_TAG,
                               callback=on_add_item, user_data=dpg)
                ui_theme.bind_primary(C.ADD_ITEM_BUTTON_TAG)
                dpg.add_text('', tag=C.ITEMS_INFO_TEXT_TAG,
                             color=ui_theme.color_for("muted"))
                ui_theme.register_text(C.ITEMS_INFO_TEXT_TAG, "muted")
            dpg.add_combo(list(C.OUTPUT_MODES_UI.keys()),
                          label="Вывод протокола", tag=C.OUTPUT_COMBO_TAG,
                          default_value='Файл', width=280)
            dpg.add_combo(['ПСИ', 'ОТК'], label="Тип протокола",
                          tag=C.PSI_TYPE_COMBO_TAG, default_value='ПСИ',
                          width=280)
            dpg.add_button(label="Создать задание",
                           tag=C.CREATE_JOB_BUTTON_TAG,
                           callback=on_create_job, user_data=dpg)
            ui_theme.bind_primary(C.CREATE_JOB_BUTTON_TAG)
            dpg.add_text('', tag=C.AP_STATUS_TEXT_TAG, color=ui_theme.color_for("warn"))
            ui_theme.register_text(C.AP_STATUS_TEXT_TAG, "warn")

        # ------------------------------------------------ вкладки ----------
        with dpg.tab_bar(tag=C.TAB_BAR_TAG):
            with dpg.tab(label=TAB_ACTIVE):
                with dpg.group(horizontal=True):
                    dpg.add_button(label="Обновить",
                                   callback=lambda s, a, u: refresh_tables(u),
                                   user_data=dpg)
                dpg.add_text("Задания в статусе \"Ожидание файла\" ожидают "
                             "появления данных в БД. Задание можно отменить, "
                             "пока оно не взято в обработку.")
                with dpg.group(tag=C.ACTIVE_CONTAINER_TAG):
                    _build_active_table(dpg)
            with dpg.tab(label=TAB_DONE):
                with dpg.group(horizontal=True):
                    dpg.add_button(label="Обновить",
                                   callback=lambda s, a, u: refresh_tables(u),
                                   user_data=dpg)
                dpg.add_text("Журнал выполненных заданий (виден всем "
                             "операторам). Кнопки \"Протокол\" и "
                             "\"Температуры\" открывают сохраненные PDF, "
                             "\"В архив\" убирает задание во вкладку "
                             "\"Архив\".")
                with dpg.group(tag=C.DONE_CONTAINER_TAG):
                    _build_done_table(dpg)
            with dpg.tab(label=TAB_ARCHIVE):
                with dpg.group(horizontal=True):
                    dpg.add_button(label="Обновить",
                                   callback=lambda s, a, u: refresh_tables(u),
                                   user_data=dpg)
                dpg.add_text("Архив выполненных заданий (виден всем "
                             "операторам). Кнопка \"Вернуть\" возвращает "
                             "задание во вкладку \"Выполненные\".")
                with dpg.group(tag=C.ARCHIVE_CONTAINER_TAG):
                    _build_archive_table(dpg)
            with dpg.tab(label=TAB_LOG):
                with dpg.group(horizontal=True):
                    dpg.add_button(label="Обновить",
                                   callback=lambda s, a, u: refresh_tables(u),
                                   user_data=dpg)
                    dpg.add_input_text(label="Фильтр по N задания",
                                       width=160, tag=C.LOG_FILTER_TAG,
                                       on_enter=True)
                with dpg.group(tag=C.LOG_CONTAINER_TAG):
                    _build_log_table(dpg)

    ui_theme.bind(C.MAIN_WINDOW_TAG)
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
#                 Таблица позиций нового задания (форма)
# ===========================================================================
def _rebuild_items_table(dpg, sync=True):
    """Пересоздаёт таблицу позиций задания внутри формы.

    При sync=True значения полей ввода переносятся в состояние строк,
    чтобы введённый текст не терялся; sync=False используется, когда
    строки уже обновлены программно (например, из формы номеров).
    """
    if sync:
        _sync_rows_from_widgets(dpg)

    if dpg.does_item_exist(C.ITEMS_TABLE_TAG):
        dpg.delete_item(C.ITEMS_TABLE_TAG)

    with dpg.table(parent=C.ITEMS_CONTAINER_TAG, tag=C.ITEMS_TABLE_TAG,
                   header_row=True, row_background=True,
                   borders_innerH=True, borders_outerH=True,
                   borders_innerV=True, borders_outerV=True,
                   scrollX=True, scrollY=True,
                   policy=dpg.mvTable_SizingFixedFit, height=220):
        for label, width in (
                ('Партия (N)', 80), ('K.O.', 45), ('МСК', 120),
                ('Спецификации', 260), ('Первый номер', 120),
                ('Круг / позиции', 200), ('Номера', 90), ('', 80)):
            dpg.add_table_column(label=label, width_fixed=True,
                                 init_width_or_weight=width)

        for i, row in enumerate(_JOB_ROWS):
            with dpg.table_row(parent=C.ITEMS_TABLE_TAG):
                dpg.add_input_int(default_value=int(row['slot']),
                                  width=70, min_value=1, max_value=99,
                                  min_clamped=True, max_clamped=True,
                                  step=1,
                                  tag=f"ap_item_slot_{i}")
                dpg.add_checkbox(default_value=bool(row['control']),
                                 callback=on_item_control_toggled,
                                 user_data=i)
                dpg.add_input_text(default_value=str(row['msk'] or ''),
                                   hint="пусто = авто",
                                   width=110, tag=f"ap_item_msk_{i}")
                spc_label = (', '.join(row['spc']) if row['spc']
                             else 'авто-подбор')
                b_spc = dpg.add_button(
                    label=to_ascii(spc_label), width=240,
                    callback=on_open_spec_window, user_data=(dpg, i))
                ui_theme.bind_primary(b_spc)
                dpg.add_input_text(default_value=str(row['numbers'] or ''),
                                   hint="T0001",
                                   width=100, tag=f"ap_item_num_{i}")
                circle_label = (f"круг {row['circle']}"
                                f"{' (без C)' if row['hide_cap'] else ''}"
                                if row['circle'] else 'все позиции')
                dpg.add_text(to_ascii(circle_label), color=ui_theme.color_for("muted"))
                b_num = dpg.add_button(label="Номера...",
                                       callback=on_open_numbers_form,
                                       user_data=(dpg, i))
                b_del = dpg.add_button(label="Удалить",
                                       callback=on_remove_item,
                                       user_data=(dpg, i))
                ui_theme.bind_danger(b_del)

    try:
        dpg.configure_item(C.ITEMS_INFO_TEXT_TAG, default_value=to_ascii(
            f"позиций: {len(_JOB_ROWS)}; пустые поля = авто-подбор"))
    except Exception:
        pass


def on_item_control_toggled(sender, app_data, user_data):
    """Галочка «K.O.» в строке позиции: партия — контрольные образцы."""
    i = user_data
    if 0 <= i < len(_JOB_ROWS):
        _JOB_ROWS[i]['control'] = bool(app_data)


def on_add_item(sender, data, dpg):
    """Добавляет строку позиции задания (номер партии — следующий)."""
    _sync_rows_from_widgets(dpg)
    next_slot = max((r['slot'] for r in _JOB_ROWS), default=0) + 1
    _JOB_ROWS.append(_new_job_row(next_slot))
    _rebuild_items_table(dpg)


def on_remove_item(sender, data, user_data):
    """Удаляет строку позиции задания (должна остаться хотя бы одна)."""
    dpg, i = user_data
    _sync_rows_from_widgets(dpg)
    if len(_JOB_ROWS) <= 1:
        _set_status(dpg, "В задании должна остаться хотя бы одна позиция",
                    error=True)
        return
    if 0 <= i < len(_JOB_ROWS):
        _JOB_ROWS.pop(i)
    _rebuild_items_table(dpg)


# ===========================================================================
#              Окно выбора спецификаций позиции задания
# ===========================================================================
def on_open_spec_window(sender, data, user_data):
    """Открывает окно выбора спецификаций для строки позиции задания."""
    dpg, i = user_data
    _sync_rows_from_widgets(dpg)
    _SPEC_ROW['index'] = i

    try:
        from Temperature_Measure import _layout
        pos, size = _layout.dialog_rect(fraction_w=0.55, fraction_h=0.45,
                                        min_w=620, min_h=360,
                                        max_w=1000, max_h=700)
    except Exception:
        pos, size = (160, 80), (720, 460)

    if dpg.does_item_exist(C.SPEC_WINDOW_TAG):
        dpg.delete_item(C.SPEC_WINDOW_TAG)

    row = _JOB_ROWS[i]
    with dpg.window(label=to_ascii(f"Спецификации позиции N{row['slot']}"),
                    width=size[0], height=size[1], pos=pos,
                    tag=C.SPEC_WINDOW_TAG, no_collapse=True):
        dpg.add_text(to_ascii(
            f"Партия N{row['slot']}"
            + (" — контрольные образцы (K.O.), спецификации подбираются "
               "автоматически" if row['control'] else
               " — пусто = авто-подбор при обработке")),
            tag=C.SPEC_INFO_TEXT_TAG, color=ui_theme.color_for("header"))
        ui_theme.register_text(C.SPEC_INFO_TEXT_TAG, "header")
        dpg.add_input_text(label="Фильтр спецификации",
                           hint="подстрока имени, Enter - поиск",
                           tag=C.SPEC_FILTER_TAG, width=280,
                           on_enter=True,
                           callback=on_spc_filter_refresh)
        with dpg.group(horizontal=True):
            dpg.add_combo([], tag=C.SPEC_COMBO_TAG, width=260)
            dpg.add_button(label="Обновить",
                           tag=C.SPEC_REFRESH_BUTTON_TAG,
                           callback=on_spc_filter_refresh)
        with dpg.group(horizontal=True):
            dpg.add_button(label="Добавить к позиции",
                           tag=C.SPEC_ADD_BUTTON_TAG,
                           callback=on_spec_add, user_data=dpg)
            ui_theme.bind_primary(C.SPEC_ADD_BUTTON_TAG)
            dpg.add_button(label="Очистить список",
                           tag=C.SPEC_CLEAR_BUTTON_TAG,
                           callback=on_spec_clear, user_data=dpg)
            ui_theme.bind_danger(C.SPEC_CLEAR_BUTTON_TAG)
            dpg.add_button(label="Закрыть",
                           tag=C.SPEC_CLOSE_BUTTON_TAG,
                           callback=lambda s, a, u: _close_spec_window(u),
                           user_data=dpg)
        dpg.add_text('', tag=C.SPC_FILTER_TAG + '_status',
                     color=ui_theme.color_for("warn"))
    ui_theme.bind(C.SPEC_WINDOW_TAG)
    refresh_spc_combo(dpg)


def _close_spec_window(dpg):
    if dpg.does_item_exist(C.SPEC_WINDOW_TAG):
        dpg.delete_item(C.SPEC_WINDOW_TAG)
    _SPEC_ROW['index'] = None


def refresh_spc_combo(dpg):
    """Перезаполняет список спецификаций по фильтру (как в SpecEditor)."""
    try:
        name_filter = (dpg.get_value(C.SPEC_FILTER_TAG) or '').strip()
        names = db.list_specifications(name_filter or None,
                                       limit=C.MAX_SPC_ITEMS)
        dpg.configure_item(C.SPEC_COMBO_TAG, items=names,
                           default_value=(names[0] if names else ''))
        status_tag = C.SPC_FILTER_TAG + '_status'
        if not names and name_filter:
            dpg.configure_item(status_tag,
                               default_value=to_ascii(
                                   f"По фильтру '{name_filter}' спецификации "
                                   "не найдены"))
        elif not names:
            dpg.configure_item(status_tag, default_value='нет данных')
        else:
            dpg.configure_item(status_tag,
                               default_value=f"найдено: {len(names)}")
    except Exception as exc:
        traceback.print_exc()


def on_spc_filter_refresh(sender, app_data, user_data):
    if user_data is None:
        import dearpygui.dearpygui as dpg
    else:
        dpg = user_data
    refresh_spc_combo(dpg)


def on_spec_add(sender, data, dpg):
    """Добавляет выбранную спецификацию к списку позиции задания."""
    i = _SPEC_ROW['index']
    if i is None or not 0 <= i < len(_JOB_ROWS):
        _close_spec_window(dpg)
        return
    row = _JOB_ROWS[i]
    spc_name = (dpg.get_value(C.SPEC_COMBO_TAG) or '').strip()
    if not spc_name:
        try:
            dpg.configure_item(
                C.SPEC_INFO_TEXT_TAG,
                default_value=to_ascii("Выберите спецификацию из списка"))
        except Exception:
            pass
        return
    if spc_name not in row['spc']:
        if len(row['spc']) >= C.MAX_ITEM_SPECS:
            _set_status(dpg, f"Максимум {C.MAX_ITEM_SPECS} спецификаций "
                             "на позицию", error=True)
            return
        row['spc'].append(spc_name)
    try:
        dpg.configure_item(
            C.SPEC_INFO_TEXT_TAG,
            default_value=to_ascii(
                f"Позиция N{row['slot']}: "
                + (', '.join(row['spc']) if row['spc'] else 'авто-подбор')))
    except Exception:
        pass
    if dpg.does_item_exist(C.ITEMS_TABLE_TAG):
        _rebuild_items_table(dpg)


def on_spec_clear(sender, data, dpg):
    """Очищает список спецификаций позиции (вернуть авто-подбор)."""
    i = _SPEC_ROW['index']
    if i is None or not 0 <= i < len(_JOB_ROWS):
        return
    _JOB_ROWS[i]['spc'] = []
    try:
        row = _JOB_ROWS[i]
        dpg.configure_item(
            C.SPEC_INFO_TEXT_TAG,
            default_value=to_ascii(f"Позиция N{row['slot']}: авто-подбор"))
    except Exception:
        pass
    if dpg.does_item_exist(C.ITEMS_TABLE_TAG):
        _rebuild_items_table(dpg)


# ===========================================================================
#                          Форма номеров позиции
# ===========================================================================
def on_open_numbers_form(sender, data, user_data):
    """Открывает форму задания номеров для строки позиции задания."""
    dpg, i = user_data
    try:
        machine = dpg.get_value(C.MACHINE_COMBO_TAG)
        numbers_form.open_numbers_form(dpg, machine, row=i)
    except Exception as exc:
        traceback.print_exc()
        _set_status(dpg, f"Ошибка открытия формы номеров: {exc}", error=True)


# ===========================================================================
#                          Создание задания
# ===========================================================================
def on_create_job(sender, data, dpg):
    try:
        machine = dpg.get_value(C.MACHINE_COMBO_TAG)
        file_name = (dpg.get_value(C.FILE_NAME_TAG) or '').strip()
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

        _sync_rows_from_widgets(dpg)

        # --- проверка позиций задания ---
        if not _JOB_ROWS:
            _set_status(dpg, "Добавьте хотя бы одну позицию задания",
                        error=True)
            return
        slots = [r['slot'] for r in _JOB_ROWS]
        if len(set(slots)) != len(slots):
            _set_status(dpg, "Номера партий в позициях задания "
                             "повторяются", error=True)
            return
        for r in _JOB_ROWS:
            if not r['control'] and r['numbers']:
                if not re.match(r'^[A-Za-z]{0,3}\d{1,6}$', r['numbers']):
                    _set_status(dpg, f"Партия N{r['slot']}: неверный формат "
                                     "начального номера (пример: T0001)",
                                error=True)
                    return
            if not r['control']:
                for spc_name in r['spc']:
                    if not db.spc_exists(spc_name):
                        _set_status(dpg, f"Партия N{r['slot']}: "
                                         f"спецификация '{spc_name}' "
                                         "не найдена в БД — проверьте имя",
                                    error=True)
                        return

        items = []
        for r in _JOB_ROWS:
            items.append({
                'slot': int(r['slot']),
                'control': bool(r['control']),
                'msk': (r['msk'] or '').strip() or None,
                'spc_list': list(r['spc']),
                'numbers': (r['numbers'] or '').strip() or None,
                'numbers_map': r['numbers_map'],
                'circle': r['circle'],
                'hide_cap': bool(r['hide_cap']),
                'start_pos': r['start_pos'],
                'end_pos': r['end_pos'],
            })

        operator = _current_operator()
        job_id = db.create_job(operator, machine, machine_ip, file_name,
                               output_mode=output_mode, psi_type=psi_type,
                               items=items)
        _set_status(dpg, f"Задание N{job_id} создано ({len(items)} поз.) — "
                         f"ожидание файла '{file_name}' от установки "
                         f"'{machine}'")
        dpg.set_value(C.FILE_NAME_TAG, '')
        reset_job_form()
        numbers_form.reset()
        _rebuild_items_table(dpg)
        refresh_tables(dpg)
    except Exception as exc:
        traceback.print_exc()
        _set_status(dpg, f"Ошибка создания задания: {exc}", error=True)


def _set_status(dpg, text, error=False):
    color = ui_theme.color_for("bad") if error else ui_theme.color_for("ok")
    try:
        dpg.configure_item(C.AP_STATUS_TEXT_TAG,
                           default_value=to_ascii(text), color=color)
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
                             ('Файл', 170), ('Позиции задания', 260),
                             ('Вывод', 90), ('Тип', 50), ('Статус', 110),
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
                             ('Файл', 170), ('Позиции задания', 260),
                             ('Статус', 100), ('Measure_ID', 80),
                             ('Протоколы', 110), ('Завершено', 130),
                             ('Ошибка', 200), ('', 260)):
            dpg.add_table_column(label=label, width_fixed=True,
                                 init_width_or_weight=width)


def _build_archive_table(dpg):
    with dpg.table(header_row=True, row_background=True,
                   borders_innerH=True, borders_outerH=True,
                   borders_innerV=True, borders_outerV=True,
                   scrollX=True, scrollY=True,
                   policy=dpg.mvTable_SizingFixedFit,
                   tag=C.ARCHIVE_TABLE_TAG):
        for label, width in (('ID', 40), ('Создано', 130),
                             ('Оператор', 140), ('Установка', 110),
                             ('Файл', 170), ('Позиции задания', 260),
                             ('Статус', 100), ('Measure_ID', 80),
                             ('Протоколы', 110), ('Завершено', 130),
                             ('В архив', 200), ('', 260)):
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
    """Перезаполняет все таблицы из БД."""
    if dpg is None:
        import dearpygui.dearpygui as dpg
    try:
        _refresh_active(dpg)
        _refresh_done(dpg)
        _refresh_archive(dpg)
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


def _files_count(value):
    """Количество файлов в строке путей (через «;»)."""
    if value is None:
        return 0
    try:
        if pd.isna(value):
            return 0
    except Exception:
        pass
    return len([p for p in str(value).split(';') if p.strip()])


def _items_summary_for_jobs(df):
    """Сводки позиций заданий одним запросом (dict {job_id: текст})."""
    try:
        job_ids = df['ID'].tolist() if not df.empty else []
        items_map = db.list_items_for_jobs(job_ids)
    except Exception:
        items_map = {}
    summaries = {}
    for job_id in (df['ID'].tolist() if not df.empty else []):
        items_df = items_map.get(int(job_id))
        if items_df is None or items_df.empty:
            # старый формат задания: сводка из полей самого задания
            job = df[df['ID'] == job_id].iloc[0]
            summaries[int(job_id)] = job_items.items_summary(
                [job_items.build_legacy_item(job.to_dict())])
        else:
            items = []
            for _, r in items_df.iterrows():
                items.append({
                    'slot': r['Slot_Num'],
                    'control': bool(int(r.get('Is_Control') or 0)),
                    'msk': r.get('Msk_Name'),
                    'spc_list': job_items.normalize_spec_list(
                        r.get('Spc_List')),
                    'numbers': r.get('Numbers_Str'),
                    'numbers_map': job_items.parse_numbers_map(
                        r.get('Numbers_Map')),
                    'circle': r.get('Circle_Name'),
                    'legacy': False,
                })
            summaries[int(job_id)] = job_items.items_summary(items)
    return summaries


def _refresh_active(dpg):
    df = db.list_jobs(statuses=C.ACTIVE_STATUSES, limit=C.MAX_JOB_ROWS)
    summaries = _items_summary_for_jobs(df)
    if dpg.does_item_exist(C.ACTIVE_TABLE_TAG):
        dpg.delete_item(C.ACTIVE_TABLE_TAG)
    if dpg.does_item_exist(C.ACTIVE_CONTAINER_TAG):
        dpg.delete_item(C.ACTIVE_CONTAINER_TAG)
    # контейнер пересоздаётся внутри вкладки «Активные задания»
    _rebuild_active_branch(dpg, df, summaries)


def _rebuild_active_branch(dpg, df, summaries):
    """Пересоздаёт контейнер активных заданий внутри своей вкладки."""
    # находим родителя — вкладку «Активные задания»
    parent = _tab_parent(dpg, TAB_ACTIVE)
    with dpg.group(parent=parent, tag=C.ACTIVE_CONTAINER_TAG):
        with dpg.table(header_row=True, row_background=True,
                       borders_innerH=True, borders_outerH=True,
                       borders_innerV=True, borders_outerV=True,
                       scrollX=True, scrollY=True,
                       policy=dpg.mvTable_SizingFixedFit,
                       tag=C.ACTIVE_TABLE_TAG):
            for label, width in (('ID', 40), ('Создано', 130),
                                 ('Оператор', 140), ('Установка', 110),
                                 ('Файл', 170), ('Позиции задания', 260),
                                 ('Вывод', 90), ('Тип', 50), ('Статус', 110),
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
                    dpg.add_text(_s(summaries.get(int(job['ID']), 'авто')))
                    dpg.add_text(_output_label(job['Output_Mode']))
                    dpg.add_text(_s(job['Psi_Type']))
                    status_label = C.STATUS_LABELS.get(job['Status'],
                                                       job['Status'])
                    color = (ui_theme.color_for("warn") if job['Status'] == C.ST_WAITING
                             else ui_theme.color_for("accent") if job['Status'] ==
                             C.ST_PROCESSING else ui_theme.color_for("bad"))
                    dpg.add_text(status_label, color=color)
                    dpg.add_text(_s(job['Error_Text']))
                    if job['Status'] == C.ST_WAITING:
                        b_cancel = dpg.add_button(label="Отменить",
                                                  small=True,
                                                  user_data=[dpg, int(job['ID'])],
                                                  callback=on_cancel_job)
                        ui_theme.bind_danger(b_cancel)


def _refresh_done(dpg):
    df = db.list_jobs(statuses=C.FINISHED_STATUSES, limit=C.MAX_JOB_ROWS)
    summaries = _items_summary_for_jobs(df)
    if dpg.does_item_exist(C.DONE_TABLE_TAG):
        dpg.delete_item(C.DONE_TABLE_TAG)
    if dpg.does_item_exist(C.DONE_CONTAINER_TAG):
        dpg.delete_item(C.DONE_CONTAINER_TAG)
    parent = _tab_parent(dpg, TAB_DONE)
    with dpg.group(parent=parent, tag=C.DONE_CONTAINER_TAG):
        with dpg.table(header_row=True, row_background=True,
                       borders_innerH=True, borders_outerH=True,
                       borders_innerV=True, borders_outerV=True,
                       scrollX=True, scrollY=True,
                       policy=dpg.mvTable_SizingFixedFit,
                       tag=C.DONE_TABLE_TAG):
            for label, width in (('ID', 40), ('Создано', 130),
                                 ('Оператор', 140), ('Установка', 110),
                                 ('Файл', 170), ('Позиции задания', 260),
                                 ('Статус', 100), ('Measure_ID', 80),
                                 ('Протоколы', 110), ('Завершено', 130),
                                 ('Ошибка', 200), ('', 260)):
                dpg.add_table_column(label=label, width_fixed=True,
                                     init_width_or_weight=width)
            for _, job in df.iterrows():
                job_id = int(job['ID'])
                with dpg.table_row(parent=C.DONE_TABLE_TAG):
                    dpg.add_text(str(job_id))
                    dpg.add_text(_fmt_dt(job['Created_At']))
                    dpg.add_text(_s(job['Operator']))
                    dpg.add_text(_s(job['Machine_Name']))
                    dpg.add_text(_s(job['File_Name']))
                    dpg.add_text(_s(summaries.get(job_id, 'авто')))
                    status_label = C.STATUS_LABELS.get(job['Status'],
                                                       job['Status'])
                    color = (ui_theme.color_for("ok") if job['Status'] == C.ST_DONE
                             else ui_theme.color_for("muted"))
                    dpg.add_text(status_label, color=color)
                    dpg.add_text(_s(job['Measure_ID']))
                    dpg.add_text(_s(
                        f"п: {_files_count(job.get('Protocol_File'))} / "
                        f"т: {_files_count(job.get('Temp_Print_File'))}"))
                    dpg.add_text(_fmt_dt(job['Finished_At']))
                    dpg.add_text(_s(job['Error_Text']))
                    if job['Status'] == C.ST_DONE:
                        with dpg.group(horizontal=True):
                            dpg.add_button(
                                label="Протокол", small=True,
                                user_data=[dpg, job_id, 'Protocol_File'],
                                callback=on_print_job_files)
                            dpg.add_button(
                                label="Температуры", small=True,
                                user_data=[dpg, job_id, 'Temp_Print_File'],
                                callback=on_print_job_files)
                            b_archive = dpg.add_button(
                                label="В архив", small=True,
                                user_data=[dpg, job_id],
                                callback=on_archive_job)
                            ui_theme.bind_danger(b_archive)
                    else:
                        b_archive = dpg.add_button(
                            label="В архив", small=True,
                            user_data=[dpg, job_id],
                            callback=on_archive_job)
                        ui_theme.bind_danger(b_archive)


def _refresh_archive(dpg):
    df = db.list_jobs(limit=C.MAX_JOB_ROWS, archived=True)
    summaries = _items_summary_for_jobs(df)
    if dpg.does_item_exist(C.ARCHIVE_TABLE_TAG):
        dpg.delete_item(C.ARCHIVE_TABLE_TAG)
    if dpg.does_item_exist(C.ARCHIVE_CONTAINER_TAG):
        dpg.delete_item(C.ARCHIVE_CONTAINER_TAG)
    parent = _tab_parent(dpg, TAB_ARCHIVE)
    with dpg.group(parent=parent, tag=C.ARCHIVE_CONTAINER_TAG):
        with dpg.table(header_row=True, row_background=True,
                       borders_innerH=True, borders_outerH=True,
                       borders_innerV=True, borders_outerV=True,
                       scrollX=True, scrollY=True,
                       policy=dpg.mvTable_SizingFixedFit,
                       tag=C.ARCHIVE_TABLE_TAG):
            for label, width in (('ID', 40), ('Создано', 130),
                                 ('Оператор', 140), ('Установка', 110),
                                 ('Файл', 170), ('Позиции задания', 260),
                                 ('Статус', 100), ('Measure_ID', 80),
                                 ('Протоколы', 110), ('Завершено', 130),
                                 ('В архив', 200), ('', 200)):
                dpg.add_table_column(label=label, width_fixed=True,
                                     init_width_or_weight=width)
            for _, job in df.iterrows():
                job_id = int(job['ID'])
                with dpg.table_row(parent=C.ARCHIVE_TABLE_TAG):
                    dpg.add_text(str(job_id))
                    dpg.add_text(_fmt_dt(job['Created_At']))
                    dpg.add_text(_s(job['Operator']))
                    dpg.add_text(_s(job['Machine_Name']))
                    dpg.add_text(_s(job['File_Name']))
                    dpg.add_text(_s(summaries.get(job_id, 'авто')))
                    status_label = C.STATUS_LABELS.get(job['Status'],
                                                       job['Status'])
                    dpg.add_text(status_label,
                                 color=ui_theme.color_for("muted"))
                    dpg.add_text(_s(job['Measure_ID']))
                    dpg.add_text(_s(
                        f"п: {_files_count(job.get('Protocol_File'))} / "
                        f"т: {_files_count(job.get('Temp_Print_File'))}"))
                    dpg.add_text(_fmt_dt(job['Finished_At']))
                    dpg.add_text(_s(job.get('Archived_By')) + ' ' +
                                 _fmt_dt(job.get('Archived_At')))
                    with dpg.group(horizontal=True):
                        dpg.add_button(
                            label="Протокол", small=True,
                            user_data=[dpg, job_id, 'Protocol_File'],
                            callback=on_print_job_files)
                        dpg.add_button(
                            label="Температуры", small=True,
                            user_data=[dpg, job_id, 'Temp_Print_File'],
                            callback=on_print_job_files)
                        b_restore = dpg.add_button(
                            label="Вернуть", small=True,
                            user_data=[dpg, job_id],
                            callback=on_restore_job)
                        ui_theme.bind_primary(b_restore)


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
    parent = _tab_parent(dpg, TAB_LOG)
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
                    color = (ui_theme.color_for("bad") if level == 'ERROR'
                             else ui_theme.color_for("warn") if level == 'WARN'
                             else ui_theme.color_for("text"))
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
#                     Печать протоколов из журнала
# ===========================================================================
def on_print_job_files(sender, data, user_data):
    """Открывает (печатает) PDF задания из журнала выполненных/архива.

    user_data: [dpg, job_id, поле БД] — Protocol_File (сводная таблица)
    или Temp_Print_File (распечатка температур).
    """
    dpg, job_id, field = user_data
    try:
        job = db.get_job(job_id)
        if not job:
            _set_status(dpg, f"Задание N{job_id} не найдено в БД",
                        error=True)
            return
        raw = job.get(field)
        paths = [p.strip() for p in str(raw or '').split(';') if p.strip()]
        if not paths:
            label = ('протоколы' if field == 'Protocol_File'
                     else 'распечатки температур')
            _set_status(dpg, f"Задание N{job_id}: {label} не создавались",
                        error=True)
            return

        # импорт здесь — чтобы не тянуть Report при загрузке модуля
        from Temperature_Measure import Report
        opened, missing = 0, []
        for path in paths:
            if os.path.exists(path):
                Report.open_pdf(path)
                opened += 1
            else:
                missing.append(path)
        if missing:
            _set_status(dpg, f"Задание N{job_id}: файлы не найдены: "
                             f"{'; '.join(missing)}", error=True)
        elif opened:
            _set_status(dpg, f"Задание N{job_id}: отправлено на печать "
                             f"файлов: {opened}")
        db.log_message(
            f"Печать из журнала, задание №{job_id} ({field}): "
            f"открыто {opened}, не найдено {len(missing)}",
            job_id, _current_operator())
    except Exception as exc:
        traceback.print_exc()
        _set_status(dpg, f"Ошибка печати: {exc}", error=True)


# ===========================================================================
#                     Архив выполненных заданий
# ===========================================================================
def on_archive_job(sender, data, user_data):
    """Переносит выполненное задание в архив (виден всем операторам)."""
    dpg, job_id = user_data
    operator = _current_operator()
    if db.archive_job(job_id, operator):
        _set_status(dpg, f"Задание N{job_id} перенесено в архив")
    else:
        _set_status(dpg, f"Задание N{job_id} нельзя убрать в архив: "
                         "оно ещё не завершено или уже в архиве",
                    error=True)
    refresh_tables(dpg)


def on_restore_job(sender, data, user_data):
    """Возвращает задание из архива во вкладку «Выполненные»."""
    dpg, job_id = user_data
    operator = _current_operator()
    if db.restore_job(job_id, operator):
        _set_status(dpg, f"Задание N{job_id} возвращено из архива")
    else:
        _set_status(dpg, f"Задание N{job_id} не найдено в архиве",
                    error=True)
    refresh_tables(dpg)


# ===========================================================================
#                             Отмена задания
# ===========================================================================
def on_cancel_job(sender, data, user_data):
    dpg, job_id = user_data
    operator = _current_operator()
    ok = db.cancel_job(job_id, operator)
    if ok:
        _set_status(dpg, f"Задание N{job_id} отменено")
    else:
        _set_status(dpg, f"Задание N{job_id} нельзя отменить: оно уже "
                         "взято в обработку или завершено", error=True)
    refresh_tables(dpg)
