import pandas as pd
import dearpygui.dearpygui as dpg
from Options import get_shared_engine
from Temperature_Measure import _layout
from Temperature_Measure import _theme


def apply_cell_color(row_data, column):
    if column in ['Status', 'Positions', 'Numbers']:
        if row_data.get('Status') == 'Брак':
            return _theme.BAD_RGB
        if row_data.get('Status') == 'Годен':
            return _theme.OK_RGB
        return _theme.TEXT_RGB
    status_col = f"{column}_status"
    if status_col in row_data:
        return _theme.BAD_RGB if not row_data[status_col] else _theme.TEXT_RGB
    return _theme.TEXT_RGB


def create_measure_table_window(dpg, data, data_status: pd.DataFrame,
                                 spc: pd.DataFrame):
    engine = get_shared_engine()
    sql = "SELECT `Parameter_Name`, `Note_mini` FROM `spc_map_table`"
    spc_map = pd.read_sql(sql, engine)

    pos, size = _layout.dialog_rect(fraction_w=0.72, fraction_h=0.82,
                                    min_w=800, min_h=600,
                                    max_w=1500, max_h=1200)
    create_spc_table_window(dpg, spc, spc_map, main_pos=pos,
                             main_size=size)

    header_mapping = dict(zip(spc_map['Parameter_Name'],
                              spc_map['Note_mini']))

    # NEW: параметры ТГК — заголовки (в spc_map_table их нет; столбцы
    # добавляются по отметкам спецификации через Make_Measure.load_spc_map).
    header_mapping.setdefault('Ftgk', 'Ftgk, ppm')
    header_mapping.setdefault('Rtgk', 'Rtgk, Ом')

    data_merged = data.drop(columns=['Status', 'Anomal_Status', 'Status2'],
                            errors='ignore')
    data_status = data_status.drop(columns=['Error_Code'], errors='ignore')
    merged_data = pd.merge(data_merged, data_status,
                           on=['Positions', 'Numbers'], how='left')
    merged_data['Status'] = merged_data['Status'].map(
        {True: 'Годен', False: 'Брак'})

    displayed_columns = []
    for col in merged_data.columns:
        if col in ['Status', 'Positions', 'Numbers', 'Status2']:
            displayed_columns.append({
                'original': col,
                'display': 'Статус' if col == 'Status' else
                           'Позиция' if col == 'Positions' else
                           'Номер' if col == 'Numbers' else 'Измерение',
            })
        else:
            if not col.endswith('_status') and col not in ('SETUPNUM',
                                                            'Position_index'):
                displayed_columns.append({
                    'original': col,
                    'display': header_mapping.get(col, col),
                })

    with dpg.window(label="Таблица измерений", width=size[0],
                    height=size[1], pos=pos,
                    tag='measure_data_table_window'):
        good = 0
        bad = 0
        if 'Status' in merged_data.columns:
            good = int((merged_data['Status'] == 'Годен').sum())
            bad = int((merged_data['Status'] == 'Брак').sum())
        with dpg.group(horizontal=True):
            _theme.text(f"Всего  {len(merged_data)}", role='muted')
            _theme.text(f"Годных  {good}", role='ok')
            _theme.text(f"Брак  {bad}",
                         role='bad' if bad else 'muted')
        _theme.hint("Красным отмечены параметры вне допуска.")
        with dpg.table(header_row=True, resizable=True, row_background=True,
                       borders_innerH=True, borders_outerH=True,
                       borders_innerV=True, tag='measure_data_table',
                       scrollY=True, scrollX=True, height=-1,
                       freeze_rows=1):
            for col_info in displayed_columns:
                dpg.add_table_column(label=col_info['display'])

            col_origs = [c['original'] for c in displayed_columns]
            for row_dict in merged_data.to_dict('records'):
                with dpg.table_row(parent='measure_data_table'):
                    for orig_col in col_origs:
                        cell_value = row_dict.get(orig_col)
                        color = apply_cell_color(row_dict, orig_col)
                        dpg.add_text(str(cell_value), color=color)
    _theme.bind('measure_data_table_window')


def create_spc_table_window(dpg, spc, spc_map, main_pos=None,
                             main_size=None):
    header_mapping = dict(zip(spc_map['Parameter_Name'],
                              spc_map['Note_mini']))

    # NEW: параметры ТГК — заголовки (в spc_map_table их нет)
    header_mapping.setdefault('Ftgk', 'Ftgk, ppm')
    header_mapping.setdefault('Rtgk', 'Rtgk, Ом')

    spc_display = spc.copy()
    spc_display['Parameter'] = spc['Parameter'].map(header_mapping).fillna(
        spc['Parameter'])
    spc_display = spc_display[['Parameter', 'Max', 'Min']].fillna('---')

    sw, sh = _layout.screen_size()
    norms_w = max(280, min(420, int(sw * 0.20)))
    norms_h = max(240, min(400, int(sh * 0.35)))

    if main_pos and main_size:
        norms_x = main_pos[0] + main_size[0] + 10
        if norms_x + norms_w > sw - 10:
            norms_x = max(10, main_pos[0] - norms_w - 10)
        norms_y = main_pos[1]
    else:
        norms_x = max(10, sw - norms_w - 10)
        norms_y = 60

    if dpg.does_item_exist('measure_norms_window'):
        dpg.delete_item('measure_norms_window')

    with dpg.window(label="Нормы параметров",
                    width=norms_w, height=norms_h,
                    pos=(norms_x, norms_y),
                    tag='measure_norms_window'):
        _theme.section("Допуски")
        with dpg.table(header_row=True, borders_innerH=True,
                       borders_outerH=True, borders_innerV=True,
                       row_background=True, scrollY=True, height=-1):
            header_translations = {'Parameter': 'Параметр',
                                    'Max': 'Макс', 'Min': 'Мин'}
            for column in spc_display.columns:
                dpg.add_table_column(
                    label=header_translations.get(column, column))

            for _, row in spc_display.iterrows():
                with dpg.table_row():
                    for col in spc_display.columns:
                        cell_value = row[col]
                        if isinstance(cell_value, float):
                            cell_value = (f"{cell_value:.3f}"
                                          if cell_value % 1
                                          else f"{cell_value:.0f}")
                        else:
                            cell_value = str(cell_value)
                        color = (_theme.ACCENT_RGB if col == 'Parameter'
                                 else _theme.TEXT_RGB)
                        dpg.add_text(cell_value, color=color)
    _theme.bind('measure_norms_window')