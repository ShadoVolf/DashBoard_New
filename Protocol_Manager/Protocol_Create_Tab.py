"""Вкладка «Создание протокола» (каскад + печать + даты)."""
import pandas as pd
import dearpygui.dearpygui as dpg
from collections import defaultdict

from Temperature_Measure import _layout
from theme_settings import ui_theme
from Archive_View.Archive_Data import (
    get_archive_types, get_archive_specs_by_type, get_archive_msk_list,
    get_archive_dates_list, get_archive_files_list, load_archive_data,
    load_measure_ids_by_msk, load_archive_by_measure_id, parse_numbers_input,
    find_measure_ids_by_numbers, load_archive_by_numbers,
    rename_fields_to_parameters, log_missing_params,
    search_archive_msk,
)
from Archive_View.Archive_Helpers import _filter_good_only
from Archive_View.Archive_Constants import ALL_MSK, MODE_ONLY_NUM, MODE_FULL_MSK

from . import Protocol_Constants as _C
from .Protocol_Common import (
    _pm_status, _show_warning, _show_info,
    _pm_fill_norms, _pm_fill_info, _pm_current_psi_type,
    _pm_load_spc_map_for_display, _pm_resolve_display_spc,
    _build_display_cols, _render_data_table,
)
from .Protocol_Data import update_psidata_make_dates
from .Protocol_MarkerDates import (
    load_marker_ranges, load_msk_launch_dates,
    clear_marker_dates_cache, resolve_make_dates_preview,
    apply_marker_make_dates_detailed,
)
from .Protocol_Print import print_custom_protocol


# ============================================================================
# Bootstrap
# ============================================================================
def _pm_bootstrap():
    from .Protocol_Common import clear_presentation_params_cache
    clear_presentation_params_cache()

    try:
        types = get_archive_types()
        dpg.configure_item('pm_type_combo', items=types)
        if types:
            dpg.set_value('pm_type_combo', types[0])
            _pm_on_type_changed()
    except Exception as e:
        print(f"[Protocol] Ошибка инициализации: {e}")


# ============================================================================
# Каскад
# ============================================================================
def _pm_on_type_changed(sender=None, data=None):
    if _C._suppress_cascade:
        return
    rtype = dpg.get_value('pm_type_combo')
    specs = get_archive_specs_by_type(rtype) if rtype else []
    dpg.configure_item('pm_spc_combo', items=specs)
    dpg.set_value('pm_spc_combo', specs[0] if specs else '')
    _pm_on_spc_changed()


def _pm_on_spc_changed(sender=None, data=None):
    if _C._suppress_cascade:
        return
    spc = dpg.get_value('pm_spc_combo')
    msks = get_archive_msk_list(spc if spc else None)
    items = [ALL_MSK] + msks
    dpg.configure_item('pm_msk_combo', items=items)
    dpg.set_value('pm_msk_combo', msks[0] if msks else ALL_MSK)
    _pm_on_msk_changed()
    _pm_fill_norms(spc)


def _pm_on_msk_changed(sender=None, data=None):
    if _C._suppress_cascade:
        return
    if dpg.does_item_exist('pm_measure_id_input'):
        dpg.set_value('pm_measure_id_input', '')

    msk_val = dpg.get_value('pm_msk_combo')
    if msk_val == ALL_MSK:
        for tag in ('pm_date_combo', 'pm_file_combo', 'pm_measure_id_combo'):
            dpg.configure_item(tag, items=[])
            dpg.set_value(tag, '')
        return

    msk = msk_val or None
    spc = dpg.get_value('pm_spc_combo')

    dates = get_archive_dates_list(msk, spc if spc else None)
    dpg.configure_item('pm_date_combo', items=dates)
    dpg.set_value('pm_date_combo', dates[0] if dates else '')

    mids = load_measure_ids_by_msk(msk) if msk else []
    dpg.configure_item('pm_measure_id_combo', items=mids)
    dpg.set_value('pm_measure_id_combo', mids[0] if mids else '')

    _pm_on_date_changed()


def _pm_on_date_changed(sender=None, data=None):
    if _C._suppress_cascade:
        return
    msk_val = dpg.get_value('pm_msk_combo')
    if msk_val == ALL_MSK:
        return
    msk = msk_val or None
    spc = dpg.get_value('pm_spc_combo')
    date = dpg.get_value('pm_date_combo')
    files = get_archive_files_list(msk, spc if spc else None,
                                   date if date else None)
    dpg.configure_item('pm_file_combo', items=files)
    dpg.set_value('pm_file_combo', files[0] if files else '')


def _pm_on_measure_id_pick(sender=None, data=None):
    mid = dpg.get_value('pm_measure_id_combo')
    if not mid:
        return
    dpg.set_value('pm_measure_id_input', str(mid))
    _pm_on_measure_id_enter()


def _pm_on_measure_id_enter(sender=None, data=None):
    raw = dpg.get_value('pm_measure_id_input')
    if raw is None:
        return
    raw_str = str(raw).strip()
    if not raw_str.isdigit():
        return
    mid = int(raw_str)
    if mid <= 0:
        return

    info = load_archive_by_measure_id(mid)
    if info is None:
        _pm_status(f'ID {mid} не найден в psidata')
        return

    _C._suppress_cascade = True
    try:
        if info['rtype']:
            dpg.set_value('pm_type_combo', info['rtype'])
            dpg.configure_item('pm_spc_combo',
                               items=get_archive_specs_by_type(info['rtype']))
        if info['spc']:
            dpg.set_value('pm_spc_combo', info['spc'])
        if info['msk']:
            msks = get_archive_msk_list(info['spc'])
            dpg.configure_item('pm_msk_combo', items=[ALL_MSK] + msks)
            dpg.set_value('pm_msk_combo', info['msk'])
        mids = load_measure_ids_by_msk(info['msk']) if info['msk'] else []
        dpg.configure_item('pm_measure_id_combo', items=mids)
        dpg.set_value('pm_measure_id_combo', mid if mid in mids else '')
        dpg.set_value('pm_measure_id_input', str(mid))
    finally:
        _C._suppress_cascade = False

    _pm_on_date_changed()
    if dpg.does_item_exist('pm_numbers_input'):
        dpg.set_value('pm_numbers_input', '')
    _pm_reload_data()


# ============================================================================
# Поиск МСК
# ============================================================================
def _pm_on_msk_search(sender=None, data=None):
    if not dpg.does_item_exist('pm_msk_search_input'):
        return
    partial = (dpg.get_value('pm_msk_search_input') or '').strip()
    if not partial:
        _pm_status('Введите часть номера МСК')
        return

    _pm_status(f'Поиск МСК по "{partial}"...')
    try:
        dpg.split_frame()
    except Exception:
        pass

    matches = search_archive_msk(partial)
    items = [ALL_MSK] + list(matches) if matches else [ALL_MSK]
    dpg.configure_item('pm_msk_combo', items=items)
    dpg.set_value('pm_msk_combo', matches[0] if matches else ALL_MSK)
    _pm_on_msk_changed()

    if matches:
        _pm_status(f'Поиск МСК по "{partial}": найдено {len(matches)}')
    else:
        _pm_status(f'Поиск МСК по "{partial}": ничего не найдено')


def _pm_on_clear_msk_search(sender=None, data=None):
    if dpg.does_item_exist('pm_msk_search_input'):
        dpg.set_value('pm_msk_search_input', '')
    _pm_on_spc_changed()


def _pm_on_clear_numbers(sender=None, data=None):
    if dpg.does_item_exist('pm_numbers_input'):
        dpg.set_value('pm_numbers_input', '')
    _pm_reload_data()


# ============================================================================
# Загрузка данных
# ============================================================================
def _pm_reload_data():
    only_good = dpg.get_value('pm_only_good_check')

    numbers_filter = None
    if dpg.does_item_exist('pm_numbers_input'):
        numbers_filter = parse_numbers_input(
            dpg.get_value('pm_numbers_input') or '')

    mid_str = dpg.get_value('pm_measure_id_input')
    measure_id = None
    if mid_str is not None:
        ms = str(mid_str).strip()
        if ms.isdigit() and int(ms) > 0:
            measure_id = int(ms)

    if numbers_filter:
        if measure_id and dpg.does_item_exist('pm_measure_id_input'):
            dpg.set_value('pm_measure_id_input', '')
        mode = (dpg.get_value('pm_search_mode')
                if dpg.does_item_exist('pm_search_mode')
                else MODE_ONLY_NUM)
        _pm_status('Поиск по номерам...')
        try:
            dpg.split_frame()
        except Exception:
            pass

        mids = find_measure_ids_by_numbers(numbers_filter, only_good=False)
        if not mids:
            _pm_set_data(pd.DataFrame())
            _pm_status(f'По номерам ({len(numbers_filter)}): ничего не найдено')
            return

        df = load_archive_by_numbers(numbers_filter, mode,
                                     only_good=False, found_mids=mids)
        if only_good and df is not None and not df.empty:
            n_before = len(df)
            df = _filter_good_only(df, dpg.get_value('pm_spc_combo') or '')
            print(f"[Protocol] only_good: {n_before} -> {len(df)}")
        _pm_set_data(df)
        if df is None or df.empty:
            _pm_status(f'По номерам ({len(numbers_filter)}): пусто')
        else:
            n_mids = (df['Measure_ID'].nunique()
                      if 'Measure_ID' in df.columns else 0)
            mode_str = 'вся МСК' if mode == MODE_FULL_MSK else 'только номер'
            _pm_status(f'По номерам ({len(numbers_filter)}) | '
                       f'записей: {len(df)} | замеров: {n_mids} | '
                       f'режим: {mode_str}')
        return

    msk_val = dpg.get_value('pm_msk_combo') or None
    msk = None if msk_val == ALL_MSK else msk_val
    spc = dpg.get_value('pm_spc_combo') or None
    date = dpg.get_value('pm_date_combo') or None
    file = dpg.get_value('pm_file_combo') or None

    _pm_status('Загрузка...')
    try:
        dpg.split_frame()
    except Exception:
        pass

    if measure_id:
        df = load_archive_data(measure_id=measure_id, only_good=False)
    else:
        df = load_archive_data(msk=msk, spc=spc, date=date, file=file,
                               measure_id=None, only_good=False)

    if only_good and df is not None and not df.empty:
        n_before = len(df)
        df = _filter_good_only(df, spc or '')
        print(f"[Protocol] only_good: {n_before} -> {len(df)}")

    _pm_set_data(df)

    if df is None or df.empty:
        _pm_status('Данные не найдены')
    else:
        n_mid = df['Measure_ID'].nunique() if 'Measure_ID' in df.columns else 0
        _pm_status(f'Загружено: {len(df)} строк | Measure_ID: {n_mid} | '
                   f'Spc: {_pm_resolve_display_spc(df) or "-"}')


def _pm_set_data(df):
    _C._loaded_df = df
    _C._selected_numbers = {}
    _pm_fill_table(df)
    _pm_fill_info(df)
    _pm_fill_norms(_pm_resolve_display_spc(df))


def _pm_fill_table(df):
    if dpg.does_item_exist(_C.PM_TABLE_CONTAINER):
        for ch in dpg.get_item_children(_C.PM_TABLE_CONTAINER, 1) or []:
            dpg.delete_item(ch)

    if df is None or df.empty:
        dpg.add_text("- нет данных -", parent=_C.PM_TABLE_CONTAINER,
                     color=ui_theme.color_for("muted"))
        return

    spc_name = _pm_resolve_display_spc(df)
    spc_map = (_pm_load_spc_map_for_display(spc_name, _pm_current_psi_type())
               if spc_name else pd.DataFrame())

    if not spc_map.empty:
        log_missing_params(rename_fields_to_parameters(df), spc_map,
                           context=f"pm_fill_table spc={spc_name}")

    display_cols = _build_display_cols(df, spc_map, is_archive=False)
    _render_data_table(df, _C.PM_TABLE_CONTAINER, _C.PM_TABLE_TAG,
                       spc_map, display_cols, with_checkbox=True)


def _pm_on_psi_type_changed(sender=None, data=None):
    if _C._loaded_df is not None and not _C._loaded_df.empty:
        _pm_fill_table(_C._loaded_df)
    _pm_fill_norms(dpg.get_value('pm_spc_combo') or '')


# ============================================================================
# Выбор / печать
# ============================================================================
def _pm_select_all(sender=None, data=None):
    for pos_idx in _C._selected_numbers:
        tag = f'pm_sel_{pos_idx}'
        if dpg.does_item_exist(tag):
            dpg.set_value(tag, True)


def _pm_clear_selection(sender=None, data=None):
    for pos_idx in _C._selected_numbers:
        tag = f'pm_sel_{pos_idx}'
        if dpg.does_item_exist(tag):
            dpg.set_value(tag, False)


def _on_print_click(psi_type: str):
    if _C._loaded_df is None or _C._loaded_df.empty:
        _pm_status("Данные не загружены")
        return

    by_mid = defaultdict(list)
    for pos_idx, (mid, n) in _C._selected_numbers.items():
        tag = f'pm_sel_{pos_idx}'
        if dpg.does_item_exist(tag) and dpg.get_value(tag):
            if mid is not None and n != '':
                by_mid[mid].append(n)

    if not by_mid:
        _pm_status("Не выбрано ни одного номера")
        return

    total = sum(len(v) for v in by_mid.values())
    _pm_status(f"Генерация {psi_type}: {total} номеров "
               f"в {len(by_mid)} замерах...")
    try:
        dpg.split_frame()
    except Exception:
        pass

    spc_name = dpg.get_value('pm_spc_combo') or None
    for mid, nums in by_mid.items():
        try:
            print_custom_protocol(mid, nums, psi_type, spc_name=spc_name)
        except Exception as e:
            print(f"[Protocol] Ошибка печати ID={mid}: {e}")


# ============================================================================
# Установка дат для выбранных номеров
# ============================================================================
_CR_DATE_HINT_MARKER = (
    "Режим marker: для каждого номера ищется МСК по диапазону Begin..End "
    "(с учётом префикса серии), дата = Month.Year (ММ.ГГГГ)."
)
_CR_DATE_HINT_LAUNCH = (
    "Режим msk_rk: сначала по таблице marker (Begin..End) определяется МСК, "
    "затем дата берётся из колонки «дата запуска» таблицы msk_rk (ДД.ММ.ГГГГ)."
)


def _on_cr_launch_mode_toggle(sender, app_data):
    if dpg.does_item_exist('pm_cr_dates_mode_hint'):
        dpg.set_value(
            'pm_cr_dates_mode_hint',
            _CR_DATE_HINT_LAUNCH if app_data else _CR_DATE_HINT_MARKER,
        )


def _render_cr_dates_preview_table(rows: list):
    if not dpg.does_item_exist('pm_cr_dates_preview_table'):
        return
    children = dpg.get_item_children('pm_cr_dates_preview_table', 1) or []
    for ch in children:
        dpg.delete_item(ch)

    if not rows:
        with dpg.table_row(parent='pm_cr_dates_preview_table'):
            dpg.add_text("—")
            dpg.add_text("—")
            dpg.add_text("—")
            dpg.add_text("—")
            ui_theme.hint("Нет номеров для отображения")
        return

    ok_c = ui_theme.color_for("ok")
    warn_c = ui_theme.color_for("warn")
    bad_c = ui_theme.color_for("bad")
    txt_c = ui_theme.color_for("text")
    status_map = {
        'matched':        ("OK", ok_c),
        'ambiguous':      ("Пересечение МСК", warn_c),
        'not_found':      ("Не найден в marker", bad_c),
        'no_date':        ("Нет Month/Year", warn_c),
        'no_launch_date': ("Нет даты запуска", warn_c),
        'invalid_number': ("Некорректный номер", bad_c),
    }
    for mid, d in rows:
        label, color = status_map.get(d.status, (d.status, txt_c))
        status_text = f"{label}: {d.note}" if d.note else label
        with dpg.table_row(parent='pm_cr_dates_preview_table'):
            dpg.add_text(str(mid))
            dpg.add_text(d.number or "—")
            dpg.add_text(d.msk or "—")
            dpg.add_text(d.date_str or "—",
                         color=ok_c if d.date_str else bad_c)
            dpg.add_text(status_text, color=color)


def _open_create_dates_dialog():
    by_mid = defaultdict(list)
    for pos_idx, (mid, n) in _C._selected_numbers.items():
        tag = f'pm_sel_{pos_idx}'
        if dpg.does_item_exist(tag) and dpg.get_value(tag):
            if mid is not None and n != '':
                by_mid[mid].append(str(n))
    if not by_mid:
        _pm_status("Не отмечено ни одного номера")
        return

    if dpg.does_item_exist(_C.PM_CREATE_DATES_DLG):
        dpg.delete_item(_C.PM_CREATE_DATES_DLG)

    total_nums = sum(len(v) for v in by_mid.values())
    sw, sh = _layout.screen_size()
    W = min(760, max(580, sw - 80))
    H = min(640, max(500, sh - 80))
    with dpg.window(label="Установка дат для отмеченных номеров",
                    tag=_C.PM_CREATE_DATES_DLG, modal=True,
                    width=W, height=H,
                    pos=(max(20, (sw - W) // 2),
                         max(20, (sh - H) // 2))):
        ui_theme.text(
            f"Выбрано замеров: {len(by_mid)}   |   Отмечено номеров: {total_nums}",
            role="header",
        )
        dpg.add_spacer(height=4)

        ui_theme.section("1. Ручная установка дат (единая дата для выбранных номеров)")
        with dpg.group(horizontal=True):
            ui_theme.text("Дата изготовления (MakeDate):", role="muted")
            dpg.add_spacer(width=8)
            dpg.add_input_text(
                tag='pm_cr_mk_date_input', width=-1,
                hint="ММ.ГГГГ или ДД.ММ.ГГГГ",
            )
        with dpg.group(horizontal=True):
            ui_theme.text("Дата перепроверки (MakeDate1):", role="muted")
            dpg.add_spacer(width=4)
            dpg.add_input_text(
                tag='pm_cr_mk_date1_input', width=-1,
                hint="ДД.ММ.ГГГГ",
            )
        dpg.add_spacer(height=6)
        with dpg.group(horizontal=True):
            b_apply = dpg.add_button(
                label="Применить вручную", width=180,
                callback=lambda: _save_create_dates(by_mid))
            ui_theme.bind_primary(b_apply)
            dpg.add_button(
                label="Закрыть", width=120,
                callback=lambda: dpg.delete_item(_C.PM_CREATE_DATES_DLG))

        dpg.add_spacer(height=6)
        ui_theme.section("2. Автоматический подбор MakeDate (по маркировке)")
        dpg.add_checkbox(
            label="По дате запуска (из таблицы msk_rk)",
            tag='pm_cr_use_launch_date',
            default_value=False,
            callback=_on_cr_launch_mode_toggle,
        )
        dpg.add_text(
            _CR_DATE_HINT_MARKER,
            tag='pm_cr_dates_mode_hint',
            color=ui_theme.color_for("accent"),
            wrap=W - 40,
        )
        ui_theme.register_text('pm_cr_dates_mode_hint', "accent")
        dpg.add_spacer(height=6)
        with dpg.group(horizontal=True):
            dpg.add_button(
                label="Проверить подбор", width=170,
                callback=lambda: _preview_create_make_dates_from_marker(by_mid))
            b_fill = dpg.add_button(
                label="Заполнить MakeDate", width=180,
                callback=lambda: _apply_create_make_dates_from_marker(by_mid))
            ui_theme.bind_primary(b_fill)
            dpg.add_button(
                label="Обновить справочники", width=180,
                callback=_reload_create_marker_cache)

        dpg.add_spacer(height=6)
        dpg.add_progress_bar(default_value=0.0, width=-1,
                             tag='pm_cr_dates_progress',
                             overlay="0 %")
        ui_theme.bind_progress('pm_cr_dates_progress')
        dpg.add_text(
            "Нажмите «Проверить подбор» для предпросмотра или «Заполнить MakeDate» для записи в БД.",
            tag='pm_cr_dates_progress_text',
            color=ui_theme.color_for("muted"),
        )
        ui_theme.register_text('pm_cr_dates_progress_text', "muted")
        dpg.add_spacer(height=4)

        with dpg.table(
            tag='pm_cr_dates_preview_table',
            header_row=True,
            row_background=True,
            borders_innerH=True,
            borders_outerH=True,
            borders_innerV=True,
            borders_outerV=True,
            scrollY=True,
            height=-1,
        ):
            dpg.add_table_column(label="ID замера", width_fixed=True, init_width_or_weight=85)
            dpg.add_table_column(label="Номер", width_fixed=True, init_width_or_weight=110)
            dpg.add_table_column(label="МСК", width_fixed=True, init_width_or_weight=145)
            dpg.add_table_column(label="MakeDate", width_fixed=True, init_width_or_weight=105)
            dpg.add_table_column(label="Статус / Примечание", width_stretch=True)

        with dpg.table_row(parent='pm_cr_dates_preview_table'):
            dpg.add_text("—")
            dpg.add_text("—")
            dpg.add_text("—")
            dpg.add_text("—")
            ui_theme.hint("Предпросмотр ещё не запускался")
    ui_theme.bind(_C.PM_CREATE_DATES_DLG)


def _set_create_dates_progress(done: int, total: int,
                               text_msg: str | None = None,
                               color=None):
    if color is None:
        color = ui_theme.color_for("ok")
    """Обновляет индикатор выполнения на форме установки дат."""
    if dpg.does_item_exist('pm_cr_dates_progress'):
        frac = (done / total) if total > 0 else 1.0
        dpg.set_value('pm_cr_dates_progress', frac)
        dpg.configure_item('pm_cr_dates_progress',
                           overlay=f"{int(round(frac * 100))} %")
    if dpg.does_item_exist('pm_cr_dates_progress_text'):
        msg = text_msg if text_msg is not None else f"Обработано замеров: {done} из {total}"
        dpg.set_value('pm_cr_dates_progress_text', msg)
        dpg.configure_item('pm_cr_dates_progress_text', color=color)
    try:
        dpg.split_frame()
    except Exception:
        pass


def _reload_create_marker_cache():
    clear_marker_dates_cache()
    _set_create_dates_progress(0, 1, "Обновление справочников marker и msk_rk...", ui_theme.color_for("header"))
    try:
        ranges = load_marker_ranges(force_reload=True)
        launch = load_msk_launch_dates(force_reload=True)
        _set_create_dates_progress(
            1, 1,
            f"Справочники обновлены: marker={len(ranges)} диап., msk_rk={len(launch)} ключей.",
            ui_theme.color_for("ok"),
        )
    except Exception as e:
        _set_create_dates_progress(0, 1, f"Ошибка загрузки справочников: {e}", ui_theme.color_for("bad"))
        _show_warning("Ошибка БД", f"Не удалось обновить справочники:\n{e}")


def _save_create_dates(by_mid: dict):
    md  = (dpg.get_value('pm_cr_mk_date_input') or '').strip()
    md1 = (dpg.get_value('pm_cr_mk_date1_input') or '').strip()
    if not md and not md1:
        _show_warning("Даты", "Не введена ни одна дата")
        return
    total = 0
    done = 0
    total_mids = len(by_mid)
    _set_create_dates_progress(0, total_mids, "Запись дат в psidata...", ui_theme.color_for("header"))
    for mid, nums in by_mid.items():
        try:
            total += update_psidata_make_dates(
                int(mid), nums,
                make_date=md or None,
                make_date1=md1 or None)
        except Exception as e:
            _show_warning("Ошибка БД", f"Measure_ID={mid}:\n{e}")
            return
        done += 1
        _set_create_dates_progress(done, total_mids)
    _pm_status(f"Даты обновлены для {total} номеров")
    dpg.delete_item(_C.PM_CREATE_DATES_DLG)
    _show_info("Даты", f"Обновлено записей psidata: {total}")


def _preview_create_make_dates_from_marker(by_mid: dict):
    use_launch = bool(
        dpg.does_item_exist('pm_cr_use_launch_date')
        and dpg.get_value('pm_cr_use_launch_date')
    )
    total_mids = len(by_mid)
    _set_create_dates_progress(0, total_mids, "Проверка соответствий в БД...", (180, 220, 255))
    try:
        ranges = load_marker_ranges()
        launch_dates = load_msk_launch_dates() if use_launch else None
    except Exception as e:
        _set_create_dates_progress(0, total_mids, f"Ошибка чтения БД: {e}", (255, 115, 115))
        _show_warning("Ошибка БД", f"Не удалось загрузить справочники:\n{e}")
        return

    preview_rows = []
    done = 0
    for mid, nums in by_mid.items():
        details = resolve_make_dates_preview(
            nums,
            ranges=ranges,
            use_launch_date=use_launch,
            launch_dates=launch_dates,
        )
        for d in details:
            preview_rows.append((mid, d))
        done += 1
        _set_create_dates_progress(done, total_mids)

    _render_cr_dates_preview_table(preview_rows)
    total_nums = len(preview_rows)
    found = sum(1 for _, d in preview_rows if d.date_str)
    ambiguous = sum(1 for _, d in preview_rows if d.status == 'ambiguous')
    missing = total_nums - found
    color = ui_theme.color_for("ok") if missing == 0 and ambiguous == 0 else ui_theme.color_for("warn")
    mode_lbl = "по дате запуска (msk_rk)" if use_launch else "по маркировке (marker)"
    _set_create_dates_progress(
        total_mids, total_mids,
        f"Предпросмотр ({mode_lbl}): найдено {found} из {total_nums}, "
        f"без даты {missing}, пересечений МСК {ambiguous}.",
        color,
    )


def _apply_create_make_dates_from_marker(by_mid: dict):
    """MakeDate по маркировке / дате запуска для отмеченных номеров."""
    use_launch = bool(
        dpg.does_item_exist('pm_cr_use_launch_date')
        and dpg.get_value('pm_cr_use_launch_date')
    )
    mode_lbl = "по дате запуска (msk_rk)" if use_launch else "по маркировке (marker)"
    total_nums = sum(len(v) for v in by_mid.values())
    total_mids = len(by_mid)
    _set_create_dates_progress(0, total_mids, f"Загрузка справочников ({mode_lbl})...", (180, 220, 255))
    _pm_status(f"MakeDate {mode_lbl}: загрузка таблиц...")

    try:
        ranges = load_marker_ranges()
        launch_dates = load_msk_launch_dates() if use_launch else None
    except Exception as e:
        _show_warning("Ошибка БД", f"Не удалось загрузить справочники:\n{e}")
        return
    if not ranges:
        _show_warning("Маркировка",
                      "В таблице marker нет подходящих записей (MSK/Begin/End)")
        return

    done = 0
    updated_total = 0
    missing_all: list[str] = []
    preview_rows = []
    for mid, nums in by_mid.items():
        try:
            upd, missing, details = apply_marker_make_dates_detailed(
                int(mid),
                nums,
                ranges=ranges,
                use_launch_date=use_launch,
                launch_dates=launch_dates,
            )
            updated_total += upd
            missing_all.extend(missing)
            for d in details:
                preview_rows.append((mid, d))
        except Exception as e:
            _show_warning("Ошибка БД", f"Measure_ID={mid}:\n{e}")
            return
        done += 1
        _set_create_dates_progress(done, total_mids)

    _render_cr_dates_preview_table(preview_rows)
    ambiguous = sum(1 for _, d in preview_rows if d.status == 'ambiguous')
    status_color = ui_theme.color_for("ok") if not missing_all and ambiguous == 0 else ui_theme.color_for("warn")
    _set_create_dates_progress(
        total_mids, total_mids,
        f"Готово ({mode_lbl}): обновлено {updated_total} из {total_nums}, "
        f"без даты {len(missing_all)}, пересечений МСК {ambiguous}.",
        status_color,
    )

    msg = (f"MakeDate ({mode_lbl}): обновлено записей psidata: "
           f"{updated_total} из {total_nums}")
    if ambiguous:
        msg += f"\nПересечений диапазонов МСК: {ambiguous} (выбран самый узкий диапазон)"
    if missing_all:
        sample = ', '.join(missing_all[:10])
        if len(missing_all) > 10:
            sample += '...'
        msg += f"\nБез даты: {len(missing_all)} ({sample})"
    _pm_status(msg)
    _show_info("Автоподбор MakeDate", msg)


# ============================================================================
# Построение вкладки
# ============================================================================
def _build_create_tab():
    with dpg.group(horizontal=True):
        with dpg.group(width=160):
            dpg.add_text("Тип резонатора")
            dpg.add_combo([], tag='pm_type_combo', width=160,
                          callback=_pm_on_type_changed)
        with dpg.group(width=200):
            dpg.add_text("Спецификация")
            dpg.add_combo([], tag='pm_spc_combo', width=200,
                          callback=_pm_on_spc_changed)
        with dpg.group(width=160):
            dpg.add_text("МСК")
            dpg.add_combo([], tag='pm_msk_combo', width=160,
                          callback=_pm_on_msk_changed)
        with dpg.group(width=140):
            dpg.add_text("Дата")
            dpg.add_combo([], tag='pm_date_combo', width=140,
                          callback=_pm_on_date_changed)
        with dpg.group(width=180):
            dpg.add_text("Файл")
            dpg.add_combo([], tag='pm_file_combo', width=180)

    with dpg.group(horizontal=True):
        with dpg.group(width=320):
            dpg.add_text("Поиск МСК по части номера")
            dpg.add_input_text(tag='pm_msk_search_input', width=320,
                               hint="456  |  25-2456", on_enter=True,
                               callback=lambda s, a: _pm_on_msk_search())
        with dpg.group(width=120):
            dpg.add_spacer(height=18)
            dpg.add_button(label='Найти МСК', width=120,
                           callback=lambda s, a: _pm_on_msk_search())
        with dpg.group(width=120):
            dpg.add_spacer(height=18)
            dpg.add_button(label='Очистить МСК', width=120,
                           callback=_pm_on_clear_msk_search)

    with dpg.group(horizontal=True):
        with dpg.group(width=150):
            dpg.add_text("ID замера (Enter)")
            dpg.add_input_text(tag='pm_measure_id_input', width=150,
                               decimal=True, on_enter=True,
                               callback=_pm_on_measure_id_enter)
        with dpg.group(width=160):
            dpg.add_text("Список ID")
            dpg.add_combo([], tag='pm_measure_id_combo', width=160,
                          callback=_pm_on_measure_id_pick)
        with dpg.group(width=150):
            dpg.add_spacer(height=18)
            dpg.add_checkbox(label="Только годные",
                             tag='pm_only_good_check')
        with dpg.group(width=130):
            dpg.add_spacer(height=18)
            b_load = dpg.add_button(label='Загрузить', width=130,
                                    callback=lambda s, a: _pm_reload_data())
            ui_theme.bind_primary(b_load)

    with dpg.group(horizontal=True):
        with dpg.group(width=420):
            dpg.add_text("Номера (одиночный / список / диапазон)")
            dpg.add_input_text(
                tag='pm_numbers_input', width=420,
                hint="JN4450  |  JN4450,JN4451  |  JN4450-JN4460",
                on_enter=True,
                callback=lambda s, a: _pm_reload_data())
        with dpg.group(width=230):
            dpg.add_text("Режим поиска по номерам")
            dpg.add_radio_button(
                [MODE_ONLY_NUM, MODE_FULL_MSK],
                tag='pm_search_mode',
                horizontal=True, default_value=MODE_ONLY_NUM)
        with dpg.group(width=140):
            dpg.add_spacer(height=18)
            b_clr = dpg.add_button(label='Очистить', width=140,
                                   callback=_pm_on_clear_numbers)
            ui_theme.bind_danger(b_clr)

    dpg.add_separator()
    dpg.add_text("", tag=_C.PM_STATUS_TAG, color=ui_theme.color_for("ok"))
    ui_theme.register_text(_C.PM_STATUS_TAG, "ok")
    dpg.add_separator()

    with dpg.child_window(tag='pm_main_area', width=-1, height=-70,
                          border=False):
        with dpg.group(horizontal=True):
            with dpg.child_window(tag='pm_table_child', width=-360,
                                  height=-1, border=False):
                with dpg.group(tag=_C.PM_TABLE_CONTAINER):
                    ui_theme.hint("- нажмите <Загрузить> для поиска -")
            with dpg.child_window(width=340, height=-1, border=True):
                _build_pm_info_panel()

    with dpg.group(horizontal=True):
        b_psi = dpg.add_button(label="Печать ПСИ", width=170, height=42,
                               callback=lambda: _on_print_click("ПСИ"))
        ui_theme.bind_primary(b_psi)
        dpg.add_button(label="Печать Предъявительский (ОТК)",
                       width=250, height=42,
                       callback=lambda: _on_print_click("ОТК"))
        dpg.add_button(
            label="Печать паспорта",
            width=250,
            height=42,
            callback=lambda: _on_print_passport_click("ПСИ")  # для паспорта всегда ПСИ
        )
        dpg.add_spacer(width=20)
        dpg.add_button(label="Выбрать все", width=140, height=42,
                       callback=_pm_select_all)
        dpg.add_button(label="Снять все", width=140, height=42,
                       callback=_pm_clear_selection)
        dpg.add_button(label="Установить даты (выбранные)",
                       width=240, height=42,
                       callback=_open_create_dates_dialog)


def _on_print_passport_click(psi_type: str):
    if _C._loaded_df is None or _C._loaded_df.empty:
        _pm_status("Данные не загружены")
        return
    # Для паспорта всегда используем нормы ПСИ
    psi_type = "ПСИ"
    by_mid = defaultdict(list)
    for pos_idx, (mid, n) in _C._selected_numbers.items():
        tag = f'pm_sel_{pos_idx}'
        if dpg.does_item_exist(tag) and dpg.get_value(tag):
            by_mid[mid].append(n)
    if not by_mid:
        _pm_status("Не выбрано ни одного номера")
        return
    for mid, nums in by_mid.items():
        try:
            from .Protocol_Passport import print_passport_for_protocol
            print_passport_for_protocol(mid)
        except Exception as e:
            print(f"[Protocol] Ошибка печати паспорта ID={mid}: {e}")

def _build_pm_info_panel():
    ui_theme.section("Информация о записи")

    def info_row(label, tag):
        with dpg.group(horizontal=True):
            ui_theme.text(f"{label}:", role="header")
            dpg.add_text("", tag=tag)

    info_row("МСК", 'pm_info_msk')
    info_row("Файл", 'pm_info_file')
    info_row("Спецификация", 'pm_info_spc')
    info_row("Дата", 'pm_info_date')
    info_row("Время", 'pm_info_time')
    info_row("ID замера", 'pm_info_measure_id')
    info_row("Записей", 'pm_info_count')

    ui_theme.section("Параметры спецификации")
    with dpg.group(horizontal=True):
        ui_theme.text("Тип протокола:", role="header")
        dpg.add_combo(['ПСИ', 'ОТК'],
                      tag='pm_psi_type_combo', width=120,
                      default_value='ОТК',
                      callback=_pm_on_psi_type_changed)
    with dpg.group(tag=_C.PM_NORMS_GROUP):
        dpg.add_text("- спецификация не выбрана -",
                     tag='pm_norms_hint', color=ui_theme.color_for("muted"))
        ui_theme.register_text('pm_norms_hint', "muted")