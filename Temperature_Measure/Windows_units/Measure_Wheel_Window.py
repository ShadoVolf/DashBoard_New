"""Окно «Измерительный круг» модуля обработки измерений.

Оператор либо выбирает круг из таблицы справочника (ПКМ по ячейке
ID -> «Выбрать»), либо вводит номер вручную («Ручной ввод»,
минимум 4 цифры). Таблица справочника: Тип установки | Корпус |
Количество позиций | ID | Статус | Дата ремонта (Очистки) | note.

Окно открывается из колонки «ID круга» таблицы партий окна
«Обработка измерений» (аналогично выбору МСК).
"""
from Temperature_Measure import _layout
from Temperature_Measure import _theme
from Temperature_Measure.Wheel_ID import (
    WHEEL_STATUSES,
    add_wheel_record,
    get_wheel_directory,
    is_valid_wheel_id,
    normalize_wheel_id,
)
from Temperature_Measure.measure_data_class import MEASURE_DATA

# (заголовок, ширина) колонок таблицы справочника
_DIRECTORY_COLS = [
    ('Тип установки', 120),
    ('Корпус', 90),
    ('Количество позиций', 120),
    ('ID', 90),
    ('Статус', 90),
    ('Дата ремонта (Очистки)', 140),
    ('note', 200),
]

# Popup-окна dearpygui — корневые: удаление таблицы их НЕ удаляет,
# теги остаются занятыми и повторная сборка падает с
# "Alias already exists". Запоминаем и удаляем явно (как
# _RES_DYNAMIC_TAGS в Measure_windows).
_DYNAMIC_TAGS = []


def _drop_dynamic_tags(dpg):
    for tag in _DYNAMIC_TAGS:
        if dpg.does_item_exist(tag):
            dpg.delete_item(tag)
    _DYNAMIC_TAGS.clear()


def create_set_wheel_windows(sender, dpg):
    """Окно выбора ID измерительного круга для активного слота.

    sender — тег пункта «Выбрать» колонки «ID круга»
    (wheel_set_<slot>_select).
    """
    result = str(sender).split('_')
    slot = result[2]
    MEASURE_DATA.active_slot_number = slot

    for tag in ('wheel_directory_table', 'wheel_directory_group',
                'wheel_add_form_window'):
        if dpg.does_item_exist(tag):
            dpg.delete_item(tag)
    if dpg.does_item_exist('wheel_select_window'):
        dpg.delete_item('wheel_select_window')

    pos, size = _layout.dialog_rect(fraction_w=0.60, fraction_h=0.52,
                                    min_w=820, min_h=420,
                                    max_w=1100, max_h=660)
    with dpg.window(label="Измерительный круг",
                    width=size[0], height=size[1], pos=pos,
                    tag='wheel_select_window'):
        _theme.hint(
            'ID круга указывается по желанию. Либо выберите строку из '
            'справочника (ПКМ по ID), либо введите номер вручную.',
            wrap=size[0] - 40,
        )
        _theme.text('', tag='wheel_hint_text', role='accent')
        _theme.section("Справочник измерительных кругов")
        _build_directory_table(dpg, slot)
        _theme.section("Ручной ввод")
        with dpg.group(horizontal=True):
            with dpg.group(width=200):
                _theme.text("ID круга (минимум 4 цифры)", role="muted")
                dpg.add_input_text(hint="Пример: 1207", decimal=True,
                                   tag='wheel_manual_input', width=-1,
                                   on_enter=True,
                                   callback=set_wheel_manual,
                                   user_data=dpg)
            dpg.add_spacer(width=12)
            dpg.add_button(label="Задать", width=120, height=30,
                           tag='wheel_manual_button',
                           callback=set_wheel_manual, user_data=dpg)
        _theme.bind_primary('wheel_manual_button')
        with dpg.collapsing_header(label="Добавить круг в справочник",
                                   tag='wheel_add_header'):
            with dpg.group(horizontal=True):
                with dpg.group(width=160):
                    _theme.text("Тип установки", role="muted")
                    dpg.add_input_text(hint="Например: ТЧХ2200",
                                       tag='wheel_add_setup_type', width=-1)
                with dpg.group(width=120):
                    _theme.text("Корпус", role="muted")
                    dpg.add_input_text(tag='wheel_add_housing', width=-1)
                with dpg.group(width=120):
                    _theme.text("Кол-во позиций", role="muted")
                    dpg.add_input_text(tag='wheel_add_positions',
                                       decimal=True, width=-1)
                with dpg.group(width=120):
                    _theme.text("ID (минимум 4 цифры)", role="muted")
                    dpg.add_input_text(tag='wheel_add_id', decimal=True,
                                       width=-1)
            with dpg.group(horizontal=True):
                with dpg.group(width=140):
                    _theme.text("Статус", role="muted")
                    dpg.add_combo(list(WHEEL_STATUSES), width=-1,
                                  tag='wheel_add_status',
                                  default_value=WHEEL_STATUSES[0])
                with dpg.group(width=140):
                    _theme.text("Дата ремонта (Очистки)", role="muted")
                    dpg.add_input_text(hint="дд.мм.гггг",
                                       tag='wheel_add_repair_date',
                                       width=-1)
                with dpg.group(width=200):
                    _theme.text("note", role="muted")
                    dpg.add_input_text(tag='wheel_add_note', width=-1)
            dpg.add_spacer(height=4)
            with dpg.group(horizontal=True):
                dpg.add_button(label="Добавить", width=140, height=30,
                               tag='wheel_add_button',
                               callback=add_wheel_record_callback,
                               user_data=dpg)
                _theme.text('', tag='wheel_add_status_text')
    _theme.bind('wheel_select_window')
    _update_directory_hint(dpg)


def _build_directory_table(dpg, slot):
    """Таблица справочника: строка на круг, ПКМ по ID -> «Выбрать»."""
    _drop_dynamic_tags(dpg)
    for tag in ('wheel_directory_table', 'wheel_directory_group'):
        if dpg.does_item_exist(tag):
            dpg.delete_item(tag)
    with dpg.group(horizontal=False, tag='wheel_directory_group',
                   parent='wheel_select_window'):
        directory = get_wheel_directory()
        rows = max(6, min(12, len(directory)))
        with dpg.table(header_row=True, row_background=True,
                       borders_innerH=True, borders_outerH=True,
                       borders_innerV=True, borders_outerV=True,
                       scrollX=True, scrollY=True, height=28 * (rows + 1),
                       policy=dpg.mvTable_SizingFixedFit,
                       tag='wheel_directory_table',
                       resizable=True):
            for label, width in _DIRECTORY_COLS:
                dpg.add_table_column(label=label, width_fixed=True,
                                     init_width_or_weight=width)
            if directory is None or directory.empty:
                with dpg.table_row(parent='wheel_directory_table'):
                    for i in range(len(_DIRECTORY_COLS)):
                        dpg.add_text('—' if i else
                                     'Справочник пуст. Добавьте круг ниже.',
                                     color=_theme.MUTED_RGB)
                return
            for index, row in directory.iterrows():
                wid = str(row.get('Wheel_ID') or '')
                with dpg.table_row(parent='wheel_directory_table'):
                    dpg.add_text(str(row.get('Setup_Type') or ''))
                    dpg.add_text(str(row.get('Housing') or ''))
                    dpg.add_text(str(row.get('Positions') or ''))
                    row_tag = f'wheel_dir_{index}_id'
                    dpg.add_selectable(label=wid, tag=row_tag)
                    pop_tag = f'wheel_dir_{index}_select'
                    with dpg.popup(row_tag, min_size=[90, 30]):
                        dpg.add_selectable(
                            label="Выбрать",
                            callback=select_wheel_from_directory,
                            user_data=[dpg, wid, slot],
                            tag=pop_tag,
                        )
                    _DYNAMIC_TAGS.append(pop_tag)
                    dpg.add_text(str(row.get('Status') or ''))
                    dpg.add_text(str(row.get('Repair_Date') or ''))
                    dpg.add_text(str(row.get('Note') or ''))


def _update_directory_hint(dpg, message='', color=None):
    """Строка состояния окна: текущий выбор слота или результат действия."""
    if not dpg.does_item_exist('wheel_hint_text'):
        return
    slot = MEASURE_DATA.active_slot_number
    current = MEASURE_DATA.get_wheel_id(slot)
    text = message or (
        f"Партия {slot}: ID круга = {current}"
        if current else
        f"Партия {slot}: ID круга не указан (необязательно)"
    )
    dpg.set_value('wheel_hint_text', text)
    if color is not None:
        dpg.configure_item('wheel_hint_text', color=color)


def select_wheel_from_directory(sender, data, user):
    """«Выбрать» в таблице справочника: назначить круг активному слоту."""
    (dpg, wid, slot) = user
    if not is_valid_wheel_id(wid):
        _update_directory_hint(dpg, f'Некорректный ID круга: {wid!r}',
                               color=_theme.BAD_RGB)
        return
    MEASURE_DATA.add_wheel_id(slot, wid)
    dpg.configure_item('wheel_' + str(slot) + '_select', label=wid)
    _update_directory_hint(dpg, f'Круг {wid} выбран для партии {slot}',
                           color=_theme.OK_RGB)
    if dpg.does_item_exist('wheel_select_window'):
        dpg.delete_item('wheel_select_window')


def set_wheel_manual(sender, data, dpg):
    """Ручной ввод номера круга (минимум 4 цифры)."""
    slot = MEASURE_DATA.active_slot_number
    wid = normalize_wheel_id(dpg.get_value('wheel_manual_input'))
    if not wid or not is_valid_wheel_id(wid):
        _update_directory_hint(dpg, 'ID круга — минимум 4 цифры',
                               color=_theme.BAD_RGB)
        return
    MEASURE_DATA.add_wheel_id(slot, wid)
    dpg.configure_item('wheel_' + str(slot) + '_select', label=wid)
    _update_directory_hint(dpg, f'Круг {wid} задан для партии {slot}',
                           color=_theme.OK_RGB)
    if dpg.does_item_exist('wheel_select_window'):
        dpg.delete_item('wheel_select_window')


def add_wheel_record_callback(sender, data, dpg):
    """«Добавить» в форме справочника: добавить/обновить круг."""
    ok, message = add_wheel_record(
        setup_type=dpg.get_value('wheel_add_setup_type'),
        housing=dpg.get_value('wheel_add_housing'),
        positions=dpg.get_value('wheel_add_positions'),
        wheel_id=dpg.get_value('wheel_add_id'),
        status=dpg.get_value('wheel_add_status'),
        repair_date=dpg.get_value('wheel_add_repair_date'),
        note=dpg.get_value('wheel_add_note'),
    )
    slot = MEASURE_DATA.active_slot_number
    if ok:
        # перечитать справочник и перестроить таблицу
        _build_directory_table(dpg, slot)
        for tag in ('wheel_add_setup_type', 'wheel_add_housing',
                    'wheel_add_positions', 'wheel_add_id',
                    'wheel_add_repair_date', 'wheel_add_note'):
            if dpg.does_item_exist(tag):
                dpg.set_value(tag, '')
        _update_directory_hint(dpg, message, color=_theme.OK_RGB)
    else:
        _update_directory_hint(dpg, message, color=_theme.BAD_RGB)
