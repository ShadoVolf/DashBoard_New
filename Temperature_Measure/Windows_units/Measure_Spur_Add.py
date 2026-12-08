from Temperature_Measure import _layout
from Temperature_Measure import _theme
from Temperature_Measure.Report_Export.spur_export import export_spur_data
from Temperature_Measure.Spur_Operations import add_spur_files


def create_add_spur_window(dpg):
    for tag in ('spur_add_measure_window', 'spur_dir_selector'):
        if dpg.does_item_exist(tag):
            dpg.delete_item(tag)

    pos, size = _layout.dialog_rect(fraction_w=0.48, fraction_h=0.62,
                                    min_w=640, min_h=480,
                                    max_w=920, max_h=820)

    with dpg.window(label="Добавление АЧХ резонатора",
                    width=size[0], height=size[1], pos=pos,
                    tag='spur_add_measure_window'):
        _theme.section("Протокол")
        dpg.add_text("Как сопоставлять файлы", color=_theme.MUTED_RGB)
        dpg.add_radio_button(
            items=["По номеру", "По позиции"], horizontal=True,
            tag="measure_spur_add_select_type")
        dpg.add_input_text(label='Номер протокола',
                           tag='spur_add_measure_id_sel', width=220)

        with dpg.file_dialog(
                directory_selector=True, show=False,
                callback=lambda s, a: dpg.set_value('spur_selected_dir',
                                                     a['file_path_name']),
                tag="spur_dir_selector", width=700, height=460):
            pass

        _theme.section("Папка с файлами АЧХ")
        dpg.add_input_text(tag='spur_selected_dir', readonly=True, width=-1,
                           hint="Папка не выбрана")
        with dpg.group(horizontal=True):
            dpg.add_button(label="Выбрать папку",
                           callback=lambda: dpg.show_item("spur_dir_selector"),
                           tag='add_spur_select_dir_button', width=160, height=30)
            dpg.add_button(label="Записать",
                           callback=lambda: add_spur_files(
                               dpg,
                               measure_id=int(dpg.get_value('spur_add_measure_id_sel')),
                               folder_path=dpg.get_value('spur_selected_dir'),
                               progress_bar_tag="add_spur_progress",
                               log_widget_tag='add_spur_log_process_window',
                               file_type=dpg.get_value('measure_spur_add_select_type')),
                           tag='add_spur_begin_write_button', width=140, height=30)
            dpg.add_button(label='Экспорт',
                           callback=lambda: export_spur_data(
                               dpg,
                               measure_id=int(dpg.get_value('spur_add_measure_id_sel'))),
                           tag='export_spur_start_button', enabled=False,
                           width=120, height=30)

        _theme.section("Ход записи")
        dpg.add_progress_bar(tag="add_spur_progress", default_value=0.0,
                             width=-1, height=12)
        dpg.add_text('Журнал', color=_theme.MUTED_RGB)
        dpg.add_input_text(tag='add_spur_log_process_window',
                           multiline=True, readonly=True,
                           width=-1, height=-1,
                           tracked=True, track_offset=1.0)

    _theme.bind('spur_add_measure_window')
    _theme.bind_primary('add_spur_begin_write_button')
    _theme.bind_progress('add_spur_progress')
