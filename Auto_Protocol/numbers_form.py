"""Отдельная форма ручного задания номеров модуля «Автообработка протоколов».

По образцу окна «Выбор номеров» модуля Temperature_Measure
(Windows_units/Measure_Number_Window.py), но для отложенного задания:
файл данных ещё не загружен, поэтому структура круга берётся из БД
(справочники auto_protocol_circle_type_list и auto_protocol_circle_types).

Порядок работы:
  1. Оператор выбирает установку в форме нового задания и нажимает
     «Номера...» в строке позиции задания;
  2. В открывшейся форме выбирает ТИП КРУГА (из справочника типов),
     затем круг (из кругов этого типа для данной установки) и, при
     необходимости, ставит галочку «С нагрузочной ёмкостью» — тогда
     позиция под ёмкость не показывается;
  3. Задаёт номера: заполнение диапазона позиций (Начало/Конец/Номер)
     или ручной ввод в таблице;
  4. «Сохранить» переносит номера в строку позиции задания: первый
     номер, выбранный круг, галочку ёмкости, границы диапазона и
     точную карту «позиция: номер» по всем заполненным позициям.

Размеры элементов (combo, поля ввода, таблица) вычисляются от размера
окна формы: форма занимает большую часть экрана, элементы её заполняют.

Форма не использует MEASURE_DATA (состояние ручного модуля не
затрагивается): все данные хранятся в локальном состоянии модуля.
"""
import re
import traceback

import dearpygui.dearpygui as dpg
import pandas as pd

from theme_settings import ui_theme
from Auto_Protocol import constants as C
from Auto_Protocol import db
from Auto_Protocol.job_items import numbers_map_to_str

# Локальное состояние формы (аналог active_slot_number + numbers_select_dict
# в ручном модуле, но без обращения к MEASURE_DATA).
# 'row' — индекс строки позиции задания в форме нового задания (ui),
# для которой открыта форма (None — старый режим без позиций).
_STATE = {
    'machine': None,
    'machine_type': None,
    'circle_type': None,
    'circle': None,
    'hide_cap': False,
    'cap_position': None,
    'df': pd.DataFrame(columns=['Positions', 'Numbers']),
    'start_pos': None,
    'end_pos': None,
    'row': None,
    # размеры элементов, вычисляемые от размера окна формы
    'ui': {'combo_w': 260, 'input_w': 260, 'cell_w': 260},
}


# ===========================================================================
# Открытие формы
# ===========================================================================
def open_numbers_form(dpg, machine, row=None):
    """Открывает окно задания номеров для выбранной установки.

    :param row: индекс строки позиции задания (ui._JOB_ROWS), для которой
                задаются номера; None — старый режим (поле «Начальный номер»).
    """
    machine = (machine or '').strip()
    machine_type = db.get_machine_type(machine) if machine else None
    if machine_type is None:
        _set_status('Выберите установку в форме нового задания', error=True)
        return

    _STATE.update({
        'machine': machine,
        'machine_type': machine_type,
        'circle_type': None,
        'circle': None,
        'hide_cap': False,
        'cap_position': None,
        'df': pd.DataFrame(columns=['Positions', 'Numbers']),
        'start_pos': None,
        'end_pos': None,
        'row': row,
    })

    if dpg.does_item_exist(C.NUMBERS_WINDOW_TAG):
        dpg.delete_item(C.NUMBERS_WINDOW_TAG)

    pos, size = _dialog_rect()
    # масштаб элементов от ширины окна формы
    _STATE['ui'] = {
        'combo_w': max(140, int(size[0] * 0.30)),
        'input_w': max(140, int(size[0] * 0.30)),
        'cell_w': max(140, int(size[0] * 0.32)),
    }

    with dpg.window(label="Задание номеров", width=size[0], height=size[1],
                    pos=pos, tag=C.NUMBERS_WINDOW_TAG, no_collapse=True):
        dpg.add_text(f"Установка: {machine} (тип {machine_type})",
                     tag=C.NUM_INFO_TEXT_TAG,
                     color=ui_theme.color_for("header"))
        ui_theme.register_text(C.NUM_INFO_TEXT_TAG, "header")
        ui_theme.hint("Выберите тип круга и круг; при необходимости отметьте "
                      "позицию под нагрузочную ёмкость")
        with dpg.group(horizontal=True):
            type_names = db.list_circle_type_names()
            if not type_names:
                type_names = ['']
            dpg.add_combo(type_names, label='Тип круга',
                          tag=C.NUM_TYPE_COMBO_TAG,
                          width=_STATE['ui']['combo_w'],
                          default_value=type_names[0],
                          callback=on_type_changed, user_data=dpg)
            dpg.add_combo([], label='Круг', tag=C.NUM_CIRCLE_COMBO_TAG,
                          width=_STATE['ui']['combo_w'],
                          default_value='',
                          callback=on_circle_changed, user_data=dpg)
            dpg.add_checkbox(label='С нагрузочной ёмкостью',
                             tag=C.NUM_CAP_CHECK_TAG,
                             callback=on_cap_toggled, user_data=dpg)
        dpg.add_separator()
        # таблица позиций растягивается на всю оставшуюся высоту формы
        with dpg.child_window(tag=C.NUM_CONTAINER_TAG, height=-1,
                              border=False):
            _rebuild_table(dpg)
        dpg.add_separator()
        with dpg.group(horizontal=True):
            dpg.add_combo([], label='Начало', tag=C.NUM_START_COMBO_TAG,
                          width=_STATE['ui']['combo_w'], default_value='')
            dpg.add_combo([], label='Конец', tag=C.NUM_END_COMBO_TAG,
                          width=_STATE['ui']['combo_w'], default_value='')
            dpg.add_input_text(label='Номер',
                               width=_STATE['ui']['input_w'],
                               tag=C.NUM_FIRST_INPUT_TAG, on_enter=True,
                               callback=on_fill_range, user_data=dpg)
            dpg.add_button(label='<<<', width=50,
                           callback=on_fill_range, user_data=dpg)
        dpg.add_separator()
        dpg.add_text('', tag=C.NUM_STATUS_TAG, color=ui_theme.color_for("warn"))
        ui_theme.register_text(C.NUM_STATUS_TAG, "warn")
        with dpg.group(horizontal=True):
            dpg.add_button(label='Сохранить', tag=C.NUM_SAVE_BUTTON_TAG,
                           callback=on_save, user_data=dpg)
            ui_theme.bind_primary(C.NUM_SAVE_BUTTON_TAG)
            dpg.add_button(label='Очистить', tag=C.NUM_CLEAR_BUTTON_TAG,
                           callback=on_clear, user_data=dpg)
            ui_theme.bind_danger(C.NUM_CLEAR_BUTTON_TAG)
    ui_theme.bind(C.NUMBERS_WINDOW_TAG)

    # выбор типа и круга по умолчанию -> заполнение таблицы позиций
    try:
        on_type_changed(None, type_names[0], dpg)
    except Exception:
        traceback.print_exc()

    try:
        from Temperature_Measure import _layout
        _layout.center_on_screen(C.NUMBERS_WINDOW_TAG)
    except Exception:
        pass


def _dialog_rect():
    """Размер формы от размера экрана (как в Temperature_Measure)."""
    try:
        from Temperature_Measure import _layout
        return _layout.dialog_rect(fraction_w=0.55, fraction_h=0.92,
                                   min_w=560, min_h=640,
                                   max_w=1100, max_h=1400)
    except Exception:
        return (120, 40), (700, 700)


# ===========================================================================
# Построение таблицы позиций круга
# ===========================================================================
def _pos_number(pos):
    """Числовая часть позиции ('A12' -> 12, 'L003' -> 3)."""
    match = re.match(r'^[A-Za-z]+(\d+)$', str(pos))
    return int(match.group(1)) if match else None


def _circle_row():
    """Данные выбранного круга (dict, с COALESCE по типу круга) или None."""
    circle = _STATE.get('circle')
    if not circle or not _STATE.get('machine_type'):
        return None
    return db.get_circle(_STATE['machine_type'], circle)


def _visible_positions():
    """Список видимых позиций (без позиции под ёмкость, если галочка стоит)."""
    positions = _STATE['df']['Positions'].tolist()
    if _STATE.get('hide_cap') and _STATE.get('cap_position') is not None:
        cap = int(_STATE['cap_position'])
        positions = [p for p in positions
                     if _pos_number(p) != cap]
    return positions


def _set_status(text, error=False):
    color = ui_theme.color_for("bad") if error else ui_theme.color_for("ok")
    try:
        dpg.configure_item(C.NUM_STATUS_TAG, default_value=text, color=color)
    except Exception:
        print(f"[Auto_Protocol/numbers] {text}")


def on_type_changed(sender, app_data, dpg):
    """При смене типа круга перезаполняет список кругов и таблицу."""
    circle_type = (dpg.get_value(C.NUM_TYPE_COMBO_TAG) or '').strip()
    _STATE['circle_type'] = circle_type or None

    circles_df = db.list_circle_types(_STATE['machine_type'],
                                      circle_type or None)
    circle_names = (circles_df['Circle_Name'].astype(str).tolist()
                    if not circles_df.empty else [])
    if not circle_names:
        circle_names = ['']
        _set_status(f"Для типа круга '{circle_type}' на установке "
                    f"{_STATE['machine_type']} нет кругов в справочнике "
                    f"auto_protocol_circle_types", error=True)
    try:
        if dpg.does_item_exist(C.NUM_CIRCLE_COMBO_TAG):
            dpg.configure_item(C.NUM_CIRCLE_COMBO_TAG, items=circle_names,
                               default_value=circle_names[0])
    except Exception:
        traceback.print_exc()
    on_circle_changed(None, circle_names[0], dpg)


def on_circle_changed(sender, app_data, dpg):
    """Пересоздаёт таблицу позиций при смене круга."""
    circle = (dpg.get_value(C.NUM_CIRCLE_COMBO_TAG) or '').strip()
    _STATE['circle'] = circle or None
    _STATE['hide_cap'] = bool(dpg.get_value(C.NUM_CAP_CHECK_TAG)) \
        if dpg.does_item_exist(C.NUM_CAP_CHECK_TAG) else False

    circle_row = _circle_row()
    if circle_row is None:
        _STATE['df'] = pd.DataFrame(columns=['Positions', 'Numbers'])
        if circle:
            _set_status(f"Круг '{circle}' не найден в справочнике "
                        f"auto_protocol_circle_types", error=True)
        _rebuild_table(dpg)
        _refresh_bound_combos(dpg)
        return

    count = int(circle_row.get('Positions_Count') or 0)
    cap = circle_row.get('Load_Cap_Position')
    _STATE['cap_position'] = None if pd.isna(cap) else int(cap)

    machine_type = _STATE['machine_type']
    labels = [db.position_label(machine_type, circle, n)
              for n in range(1, count + 1)]
    _STATE['df'] = pd.DataFrame({'Positions': labels,
                                 'Numbers': [''] * len(labels)})
    _rebuild_table(dpg)
    _refresh_bound_combos(dpg)


def on_cap_toggled(sender, app_data, dpg):
    """Пересоздаёт таблицу при переключении галочки нагрузочной ёмкости.

    Если галочка стоит - позиция под ёмкость не показывается
    (и в неё не вносятся номера).
    """
    _STATE['hide_cap'] = bool(dpg.get_value(C.NUM_CAP_CHECK_TAG))
    _rebuild_table(dpg)
    _refresh_bound_combos(dpg)


def _rebuild_table(dpg):
    """Пересоздаёт таблицу позиций/номеров внутри контейнера формы.

    Таблица растягивается на всю доступную высоту контейнера
    (height=-1), ширины колонок задаются от ширины окна формы.
    """
    if dpg.does_item_exist(C.NUM_TABLE_TAG):
        dpg.delete_item(C.NUM_TABLE_TAG)

    cell_w = _STATE['ui']['cell_w']
    with dpg.table(parent=C.NUM_CONTAINER_TAG,
                   tag=C.NUM_TABLE_TAG, header_row=True,
                   borders_innerH=True, borders_outerH=True,
                   borders_innerV=True, borders_outerV=True,
                   scrollX=False, scrollY=True, height=-1,
                   policy=dpg.mvTable_SizingFixedFit):
        dpg.add_table_column(label='N', width_fixed=True,
                             init_width_or_weight=50)
        dpg.add_table_column(label='Позиция', width_fixed=True,
                             init_width_or_weight=110)
        dpg.add_table_column(label='Номер', width_fixed=True,
                             init_width_or_weight=cell_w + 30)

        df = _STATE['df']
        visible = set(_visible_positions())
        shown = 0
        for row_idx in df.index:
            pos = str(df.at[row_idx, 'Positions'])
            if pos not in visible:
                continue
            shown += 1
            value = df.at[row_idx, 'Numbers']
            value = '' if pd.isna(value) else str(value)
            with dpg.table_row(parent=C.NUM_TABLE_TAG):
                dpg.add_text(str(shown))
                dpg.add_text(pos)
                dpg.add_input_text(
                    tag=f"ap_num_cell_{row_idx}", width=cell_w,
                    default_value=value, on_enter=True,
                    callback=on_cell_changed,
                    user_data=(row_idx, pos))


def _refresh_bound_combos(dpg):
    """Обновляет списки Начало/Конец по видимым позициям."""
    positions = _visible_positions()
    first = positions[0] if positions else ''
    last = positions[-1] if positions else ''
    for tag, default in ((C.NUM_START_COMBO_TAG, first),
                         (C.NUM_END_COMBO_TAG, last)):
        try:
            if dpg.does_item_exist(tag):
                dpg.configure_item(tag, items=positions,
                                   default_value=default)
        except Exception:
            pass


# ===========================================================================
# Ввод номеров
# ===========================================================================
def on_cell_changed(sender, app_data, user_data):
    """Ручной ввод номера в ячейку таблицы."""
    row_idx, pos = user_data
    _STATE['df'].at[row_idx, 'Numbers'] = (app_data or '').strip()


def on_fill_range(sender, app_data, dpg):
    """Заполняет номера от позиции «Начало» до позиции «Конец».

    Аналог add_ser_numbers_callback ручного модуля (fill_numbers),
    но поверх локального DataFrame формы.
    """
    try:
        start_pos = dpg.get_value(C.NUM_START_COMBO_TAG)
        end_pos = dpg.get_value(C.NUM_END_COMBO_TAG)
        first_number = (dpg.get_value(C.NUM_FIRST_INPUT_TAG) or '').strip()
        if not first_number:
            _set_status('Укажите начальный номер', error=True)
            return
        if not re.match(r'^[A-Za-z]{0,3}\d{1,6}$', first_number):
            _set_status('Неверный формат номера (пример: T0001)', error=True)
            return
        if not start_pos or not end_pos:
            _set_status('Выберите начальную и конечную позиции', error=True)
            return

        first_number = first_number.upper()
        letters = re.match(r'^([A-Za-z]{0,3})', first_number).group(1)
        digits = re.sub(r'^[A-Za-z]*', '', first_number)
        start_num = int(digits) if digits else 0
        num_len = len(digits) if digits else 1

        positions = _visible_positions()
        try:
            i1 = positions.index(start_pos)
            i2 = positions.index(end_pos)
        except ValueError:
            _set_status('Позиции не найдены в выбранном круге', error=True)
            return
        if i1 > i2:
            i1, i2 = i2, i1

        df = _STATE['df']
        pos_to_idx = {str(df.at[i, 'Positions']): i for i in df.index}
        for offset, pos in enumerate(positions[i1:i2 + 1]):
            df.at[pos_to_idx[pos], 'Numbers'] = \
                f"{letters}{start_num + offset:0{num_len}d}"

        _rebuild_table(dpg)
        _set_status(f"Заполнено позиций: {i2 - i1 + 1}")
    except Exception as exc:
        traceback.print_exc()
        _set_status(f"Ошибка заполнения: {exc}", error=True)


def on_clear(sender, app_data, dpg):
    """Очищает все номера формы (аналог clear_numbers_callback)."""
    if not _STATE['df'].empty:
        _STATE['df']['Numbers'] = ''
    _rebuild_table(dpg)
    _set_status('Номера очищены')


# ===========================================================================
# Сохранение в форму нового задания
# ===========================================================================
def on_save(sender, app_data, dpg):
    """Переносит результат в форму нового задания и закрывает окно.

    При открытии для строки позиции задания (row is not None) в строку
    пишутся: первый номер, круг, галочка ёмкости, границы диапазона и
    точная карта «позиция: номер» по всем заполненным позициям.
    В старом режиме (row is None) в форму пишется только первый номер.
    """
    df = _STATE['df']
    numbers = [str(v).strip().upper() for v in df['Numbers'].tolist()]
    numbers = [n for n in numbers if n and n != '0000']
    first_number = numbers[0] if numbers else \
        (dpg.get_value(C.NUM_FIRST_INPUT_TAG) or '').strip().upper()

    if not _STATE.get('circle'):
        _set_status('Выберите круг перед сохранением', error=True)
        return
    if not first_number:
        _set_status('Не задан ни один номер', error=True)
        return

    positions = _visible_positions()
    _STATE['start_pos'] = positions[0] if positions else None
    _STATE['end_pos'] = positions[-1] if positions else None

    # точная карта «позиция: номер» по заполненным позициям таблицы
    visible = set(positions)
    pairs = []
    for idx in df.index:
        pos = str(df.at[idx, 'Positions'])
        num = str(df.at[idx, 'Numbers']).strip().upper()
        if num and num != '0000' and pos in visible:
            pairs.append((pos, num))
    numbers_map = numbers_map_to_str(pairs)

    try:
        # ленивый импорт против циклической зависимости ui <-> numbers_form
        from Auto_Protocol import ui
        if _STATE.get('row') is not None:
            ui.apply_item_numbers(
                dpg, _STATE['row'], circle=_STATE['circle'],
                circle_type=_STATE.get('circle_type'),
                hide_cap=bool(_STATE.get('hide_cap')),
                start_pos=_STATE['start_pos'], end_pos=_STATE['end_pos'],
                first_number=first_number, numbers_map=numbers_map)
            ui._set_status(
                dpg, f"Номера позиции N{_STATE['row'] + 1}: круг "
                     f"{_STATE['circle']} (тип {_STATE['circle_type']}), "
                     f"первый номер {first_number}, позиций {len(pairs)}")
        else:
            if dpg.does_item_exist(C.NUMBERS_TAG):
                dpg.set_value(C.NUMBERS_TAG, first_number)
            ui._set_status(dpg, f"Номера заданы: круг {_STATE['circle']} "
                                f"(тип {_STATE['circle_type']}), "
                                f"первый номер {first_number}, "
                                f"позиций {len(numbers)}")
    except Exception:
        traceback.print_exc()
        print(f"[Auto_Protocol/numbers] Номера заданы: "
              f"круг {_STATE['circle']}, первый номер {first_number}")

    if dpg.does_item_exist(C.NUMBERS_WINDOW_TAG):
        dpg.delete_item(C.NUMBERS_WINDOW_TAG)


def get_selection():
    """Возвращает выбор формы (dict) или None, если круг не выбран."""
    if not _STATE.get('circle'):
        return None
    return {
        'circle': _STATE['circle'],
        'circle_type': _STATE.get('circle_type'),
        'hide_cap': bool(_STATE.get('hide_cap')),
        'start_pos': _STATE.get('start_pos'),
        'end_pos': _STATE.get('end_pos'),
        'first_number': None,
    }


def reset():
    """Сбрасывает локальное состояние формы (после создания задания)."""
    _STATE.update({
        'machine': None,
        'machine_type': None,
        'circle_type': None,
        'circle': None,
        'hide_cap': False,
        'cap_position': None,
        'df': pd.DataFrame(columns=['Positions', 'Numbers']),
        'start_pos': None,
        'end_pos': None,
        'row': None,
    })
