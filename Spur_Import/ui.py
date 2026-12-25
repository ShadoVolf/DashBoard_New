"""Окно «Измерения нежелательных резонансов (Импорт)».

Импорт результатов измерений нежелательных резонансов из файлов QCC
установки S&A 250B (Saunders) в базу данных.

Формат записи - как у модуля Temperature_Measure:
заголовок psi_measure_id + строки psidata (уровни в дБ) +
строки psidata_spur (сопротивления по температурам).

Меню: Измерения -> «Измерения нежелательных резонансов (Импорт)».
"""
from __future__ import annotations

import os
import traceback

import dearpygui.dearpygui as dpg

from theme_settings import ui_theme as _theme
from Temperature_Measure import _layout
from Utils.measure_wheels import parse_wheel_ids, save_measure_wheels

from . import db_writer, qcc_reader

WINDOW_TAG = 'spur_import_window'
FILE_DIALOG_TAG = 'spur_import_file_dialog'

# Теги элементов
T_PATH = 'spur_import_path'
T_INFO = 'spur_import_info'
T_TABLE_GROUP = 'spur_import_preview_group'
T_TABLE = 'spur_import_preview'
T_MSK = 'spur_import_msk'
T_TYPE = 'spur_import_type'
T_SPEC = 'spur_import_spec'
T_MODE = 'spur_import_mode'
T_MEASURE = 'spur_import_measure'
T_MEASURE_REFRESH = 'spur_import_measure_refresh'
T_WHEELS = 'spur_import_wheels'
T_TEMP = 'spur_import_temp'
T_WRITE_BTN = 'spur_import_write_btn'
T_PROGRESS = 'spur_import_progress'
T_LOG = 'spur_import_log'

MODE_NEW = 'Создать новый замер'
MODE_ATTACH = 'Присоединить к замеру'

PREVIEW_COLUMNS = [
    ('Кристалл', 'n'),
    ('Дата', 'date_time'),
    ('RR, Ом', 'rr_ohm'),
    ('SPUR, Ом', 'spur_ohm'),
    ('SPRR', 'sprr'),
    ('SSDB, дБ', 'ssdb_db'),
    ('Rsp1, дБ', '_rsp1'),
    ('Статус', '_status'),
]

# Состояние окна: разобранный файл и список Measure_ID комбобокса
_state = {
    'qcc': None,            # qcc_reader.QccFile
    'measure_ids': [],      # list[int] параллельно элементам комбобокса
    'measure_labels': [],   # list[str]
}


# ============================================================================
#                            Вспомогательные
# ============================================================================

def _log(message: str):
    """Сообщение в журнал выполнения (с меткой времени)."""
    from datetime import datetime
    stamp = datetime.now().strftime('%H:%M:%S')
    line = f'[{stamp}] {message}'
    print(f'[Spur_Import] {message}')
    if dpg.does_item_exist(T_LOG):
        current = dpg.get_value(T_LOG) or ''
        dpg.set_value(T_LOG, (current + '\n' + line).strip('\n'))


def _progress(value: float):
    if dpg.does_item_exist(T_PROGRESS):
        dpg.set_value(T_PROGRESS, value)
        dpg.configure_item(T_PROGRESS, overlay=f'{int(value * 100)}%')


def _current_operator() -> str:
    """Имя оператора из авторизации (Фамилия Имя)."""
    try:
        from Authorization.Login import LoginUser
        login = LoginUser.login
        if len(login) >= 6:
            return f'{str(login[3]).strip()} {str(login[5]).strip()}'.strip()
    except Exception:
        pass
    return ''


def _fmt(value, digits: int = 2) -> str:
    """Число для таблицы предпросмотра; None -> пусто."""
    if value is None:
        return ''
    try:
        return f'{float(value):.{digits}f}'
    except (TypeError, ValueError):
        return str(value)


def _set_enabled(tag: str, enabled: bool):
    if dpg.does_item_exist(tag):
        dpg.configure_item(tag, enabled=enabled)


# ============================================================================
#                          Чтение файла QCC
# ============================================================================

def _on_file_selected(sender, app_data):
    path = app_data.get('file_path_name', '') if isinstance(app_data, dict) else str(app_data)
    if dpg.does_item_exist(T_PATH):
        dpg.set_value(T_PATH, path)


def _on_read_click(sender=None, app_data=None):
    """Прочитать выбранный QCC-файл и показать предпросмотр."""
    _log('Чтение файла...')
    _progress(0)
    path = dpg.get_value(T_PATH) if dpg.does_item_exist(T_PATH) else ''
    path = str(path or '').strip()
    if not path:
        _log('ОШИБКА: файл не выбран')
        return
    if not path.lower().endswith('.qcc'):
        _log('ОШИБКА: ожидается файл с расширением .qcc (S&A 250B)')
        return

    try:
        qcc = qcc_reader.read_qcc(path)
    except ImportError as e:
        _log(f'ОШИБКА: {e}')
        return
    except ValueError as e:
        _log(f'ОШИБКА: {e}')
        return
    except Exception as e:
        _log(f'ОШИБКА чтения файла: {e}')
        traceback.print_exc()
        return

    _state['qcc'] = qcc
    _fill_preview(qcc)
    _suggest_params(qcc)
    _set_enabled(T_WRITE_BTN, len(qcc.crystals) > 0)

    ref = qcc.reference_frequency
    ref_txt = f'{ref / 1e6:g} МГц' if ref else 'нет'
    _log(f'Файл прочитан: {qcc.file_name}')
    _log(f'Кристаллов: {len(qcc.crystals)}, опорная частота: {ref_txt}, '
         f'версия формата: {qcc.format_version or "нет"}')
    if dpg.does_item_exist(T_INFO):
        dpg.set_value(
            T_INFO,
            f'{qcc.file_name}  |  кристаллов: {len(qcc.crystals)}  |  '
            f'опорная частота: {ref_txt}')
    _progress(1.0)


def _fill_preview(qcc: qcc_reader.QccFile):
    """Таблица предпросмотра результатов."""
    if dpg.does_item_exist(T_TABLE):
        dpg.delete_item(T_TABLE)

    # таблица пересоздаётся в фиксированной группе внутри окна,
    # чтобы не "уехать" в конец окна при повторном чтении файла
    with dpg.table(header_row=True, resizable=True,
                   row_background=True, no_host_extendX=True,
                   policy=dpg.mvTable_SizingFixedFit,
                   scrollY=True, height=220,
                   parent=T_TABLE_GROUP, tag=T_TABLE):
        for label, _key in PREVIEW_COLUMNS:
            dpg.add_table_column(label=label)

        for c in qcc.crystals:
            values = {
                'n': c.n,
                'date_time': (c.date_time or '')[:10],
                'rr_ohm': _fmt(c.rr_ohm),
                'spur_ohm': _fmt(c.spur_ohm),
                'sprr': _fmt(c.sprr),
                'ssdb_db': _fmt(c.ssdb_db),
                '_rsp1': _fmt(qcc_reader.rsp1_db(c.sprr, c.spur_ohm, c.rr_ohm)),
                '_status': 'PASS' if c.ok else (c.first_failure or 'Fail'),
            }
            with dpg.table_row():
                for _label, key in PREVIEW_COLUMNS:
                    dpg.add_text(str(values.get(key, '')))


def _suggest_params(qcc: qcc_reader.QccFile):
    """Подстановка МСК-независимых подсказок: тип и номинал."""
    type_hint = qcc_reader.suggest_type_from_file_name(qcc.file_name)
    nominal = qcc_reader.suggest_nominal_from_file_name(qcc.file_name)

    types = db_writer.load_resonator_types()
    if dpg.does_item_exist(T_TYPE):
        dpg.configure_item(T_TYPE, items=types)
        if type_hint:
            matched = [t for t in types
                       if str(t).strip().upper() == type_hint.upper()]
            if matched:
                dpg.set_value(T_TYPE, matched[0])
                _on_type_changed()

    if nominal is None and qcc.reference_frequency:
        nominal = qcc.reference_frequency / 1e6
    if nominal is not None:
        _log(f'Подсказка: номинал из имени файла - {nominal:g} МГц')


def _on_type_changed(sender=None, app_data=None):
    """Смена типа резонатора - обновить список спецификаций."""
    rtype = dpg.get_value(T_TYPE) if dpg.does_item_exist(T_TYPE) else ''
    specs = db_writer.load_specifications(str(rtype or '').strip())
    if dpg.does_item_exist(T_SPEC):
        dpg.configure_item(T_SPEC, items=specs, default_value='')


def _on_spec_changed(sender=None, app_data=None):
    """Выбор спецификации - подставить тип и показать номинал."""
    spec = str(dpg.get_value(T_SPEC) or '').strip()
    if not spec:
        return
    info = db_writer.load_spec_info(spec)
    if info.get('type') and dpg.does_item_exist(T_TYPE):
        dpg.set_value(T_TYPE, str(info['type']))
    nominal_txt = ''
    try:
        nominal_txt = f", номинал {float(info['nominal']):g} МГц"
    except (KeyError, TypeError, ValueError):
        pass
    _log(f'Спецификация: {spec}{nominal_txt}')


def _on_mode_changed(sender=None, app_data=None):
    mode = str(dpg.get_value(T_MODE) or '')
    attach = mode == MODE_ATTACH
    _set_enabled(T_MEASURE, attach)
    _set_enabled(T_MEASURE_REFRESH, attach)
    if attach:
        _refresh_measures()


def _refresh_measures(sender=None, app_data=None):
    """Обновить список замеров (по МСК, если задан)."""
    msk = str(dpg.get_value(T_MSK) or '').strip() if dpg.does_item_exist(T_MSK) else ''
    records = db_writer.load_measure_ids(msk=msk, limit=200)
    labels = []
    ids = []
    for r in records:
        mid = r.get('MeasureID')
        if mid is None:
            continue
        file_name = str(r.get('File') or '')
        prog = str(r.get('Program_Type') or '')
        labels.append(f'{mid} - {file_name} [{prog}]'.strip())
        ids.append(int(mid))
    _state['measure_ids'] = ids
    _state['measure_labels'] = labels
    if dpg.does_item_exist(T_MEASURE):
        dpg.configure_item(T_MEASURE, items=labels)
    _log(f'Замеров в списке: {len(ids)}'
         + (f' (МСК {msk})' if msk else ''))


def _selected_measure_id() -> int:
    """Measure_ID, выбранный в комбобоксе (или 0)."""
    if not dpg.does_item_exist(T_MEASURE):
        return 0
    label = str(dpg.get_value(T_MEASURE) or '')
    try:
        idx = _state['measure_labels'].index(label)
        return int(_state['measure_ids'][idx])
    except (ValueError, IndexError):
        # строка могла быть введена вручную - берём число в начале
        token = label.split('-')[0].strip().split(' ')[0]
        try:
            return int(token)
        except ValueError:
            return 0


# ============================================================================
#                            Запись в БД
# ============================================================================

def _on_write_click(sender=None, app_data=None):
    """Запись результатов в базу данных."""
    qcc = _state.get('qcc')
    if qcc is None or not qcc.crystals:
        _log('ОШИБКА: сначала прочитайте QCC-файл')
        return

    msk = str(dpg.get_value(T_MSK) or '').strip() if dpg.does_item_exist(T_MSK) else ''
    if not msk:
        _log('ОШИБКА: укажите МСК')
        return

    spec = str(dpg.get_value(T_SPEC) or '').strip() if dpg.does_item_exist(T_SPEC) else ''
    nominal = None
    if spec:
        info = db_writer.load_spec_info(spec)
        try:
            nominal = float(info.get('nominal'))
        except (TypeError, ValueError):
            nominal = None

    try:
        temp = float(dpg.get_value(T_TEMP))
    except (TypeError, ValueError):
        temp = 25.0

    mode = str(dpg.get_value(T_MODE) or '')
    operator = _current_operator()
    date_report, time_report = _now_date_time()

    # номера измерительных кругов (необязательно): целые числа
    # через запятую/пробел; пусто - круги не привязываются
    wheels = parse_wheel_ids(
        dpg.get_value(T_WHEELS) if dpg.does_item_exist(T_WHEELS) else '')

    _set_enabled(T_WRITE_BTN, False)
    _progress(0.05)

    try:
        serials = [c.n for c in qcc.crystals]
        ref_freq = qcc.reference_frequency

        if mode == MODE_ATTACH:
            # --- присоединение нежелательных резонансов к существующему замеру
            measure_id = _selected_measure_id()
            if not measure_id:
                _log('ОШИБКА: выберите замер (Measure_ID) для присоединения')
                return
            _log(f'Режим: присоединение к замеру {measure_id}')

            _progress(0.25)
            _log('Удаление прежних строк нежелательных резонансов...')
            deleted = db_writer.delete_spur_rows(measure_id, serials, temp)
            _log(f'Удалено строк: {deleted}')

            _progress(0.5)
            spur_rows = [qcc_reader.build_spur_row(c, measure_id, msk, temp)
                         for c in qcc.crystals]
            n_spur = db_writer.insert_psidata_spur_rows(spur_rows)
            _log(f'psidata_spur: записано строк - {n_spur}')

            _progress(0.75)
            psi_update = []
            for c in qcc.crystals:
                rsp = qcc_reader.rsp1_db(c.sprr, c.spur_ohm, c.rr_ohm)
                psi_update.append({'N': c.n, 'Rsp1': rsp, 'Spur': rsp,
                                   'Rsp2': c.ssdb_db})
            n_upd = db_writer.update_psidata_spur_fields(psi_update, measure_id)
            _log(f'psidata: обновлено уровней (Rsp1/Spur/Rsp2) - {n_upd}')

            _log(f'ГОТОВО: замер {measure_id}, резонаторов {len(serials)}')
        else:
            # --- создание нового замера
            _progress(0.15)
            measure_id = db_writer.create_measure_id(
                msk=msk, file_name=qcc.file_name, operator=operator,
                notes='Импорт QCC: нежелательные резонансы')
            if not measure_id:
                _log('ОШИБКА: не удалось создать замер (psi_measure_id)')
                return
            _log(f'Создан замер Measure_ID = {measure_id}')

            _progress(0.35)
            psi_rows = [
                qcc_reader.build_psidata_row(
                    c, msk=msk, measure_id=measure_id, spc=spec,
                    nominal=nominal, file_name=qcc.file_name,
                    operator=operator, reference_frequency=ref_freq,
                    date_report=date_report, time_report=time_report)
                for c in qcc.crystals
            ]
            n_psi = db_writer.insert_psidata_rows(psi_rows)
            _log(f'psidata: записано строк - {n_psi}')

            _progress(0.65)
            spur_rows = [qcc_reader.build_spur_row(c, measure_id, msk, temp)
                         for c in qcc.crystals]
            n_spur = db_writer.insert_psidata_spur_rows(spur_rows)
            _log(f'psidata_spur: записано строк - {n_spur}')

            _log(f'ГОТОВО: замер {measure_id}, резонаторов {len(serials)}, '
                 f'температура точки {temp:g} C')

        # привязка измерительных кругов к замеру (если оператор внёс номера);
        # новые Wheel_ID автоматически попадают в справочник wheels
        if wheels:
            try:
                n_wheels = save_measure_wheels(measure_id, wheels)
                _log(f'measure_wheels: привязано кругов к замеру '
                     f'{measure_id} - {n_wheels} ({", ".join(map(str, wheels))})')
            except Exception as e:
                _log(f'ОШИБКА привязки измерительных кругов: {e}')

        _progress(1.0)
    except Exception as e:
        _log(f'ОШИБКА записи в БД: {e}')
        traceback.print_exc()
        _progress(0)
    finally:
        _set_enabled(T_WRITE_BTN, True)


def _now_date_time():
    from datetime import datetime
    now = datetime.now()
    return now.strftime('%d.%m.%Y'), now.strftime('%H:%M:%S')


# ============================================================================
#                              Создание окна
# ============================================================================

def create_spur_import_window():
    """Создать (или пересоздать) окно импорта нежелательных резонансов."""
    for tag in (WINDOW_TAG, FILE_DIALOG_TAG):
        if dpg.does_item_exist(tag):
            dpg.delete_item(tag)

    pos, size = _layout.dialog_rect(fraction_w=0.55, fraction_h=0.78,
                                    min_w=760, min_h=560,
                                    max_w=1100, max_h=940)

    with dpg.file_dialog(
            label='Выбор файла QCC (S&A 250B)',
            show=False, width=760, height=520,
            callback=_on_file_selected,
            tag=FILE_DIALOG_TAG):
        dpg.add_file_extension('.qcc', custom_text='QCC - протокол S&A 250B (*.qcc)')
        dpg.add_file_extension('.*', custom_text='Все файлы (*.*)')

    with dpg.window(label='Измерения нежелательных резонансов (Импорт)',
                    width=size[0], height=size[1], pos=pos,
                    tag=WINDOW_TAG, no_scrollbar=False):

        # --- Файл -----------------------------------------------------------
        _theme.section('Файл QCC (S&A 250B)')
        dpg.add_input_text(tag=T_PATH, readonly=True, width=-1,
                           hint='Файл не выбран')
        with dpg.group(horizontal=True):
            dpg.add_button(label='Выбрать файл', width=140, height=30,
                           callback=lambda: dpg.show_item(FILE_DIALOG_TAG),
                           tag='spur_import_pick_btn')
            dpg.add_button(label='Прочитать', width=140, height=30,
                           callback=_on_read_click,
                           tag='spur_import_read_btn')
            dpg.add_text('', tag=T_INFO, color=_theme.MUTED_RGB)

        # --- Предпросмотр -----------------------------------------------------
        _theme.section('Данные файла')
        # группа-контейнер: в ней пересоздаётся таблица предпросмотра
        with dpg.group(tag=T_TABLE_GROUP):
            pass

        # --- Параметры записи --------------------------------------------------
        _theme.section('Запись в базу данных')
        with dpg.group(horizontal=True):
            with dpg.group():
                _theme.text('МСК', role='muted')
                dpg.add_input_text(tag=T_MSK, width=200, hint='например 22-2501',
                                   decimal=False)
            with dpg.group():
                _theme.text('Тип резонатора', role='muted')
                dpg.add_combo(items=[], width=200, tag=T_TYPE,
                              callback=_on_type_changed)
            with dpg.group():
                _theme.text('Спецификация', role='muted')
                dpg.add_combo(items=[], width=280, tag=T_SPEC,
                              callback=_on_spec_changed)

        _theme.hint('Тип и спецификация подставляются по имени файла и нужны '
                    'для нового замера; при присоединении к существующему '
                    'замеру они не используются.', wrap=900)

        with dpg.group(horizontal=True):
            with dpg.group():
                _theme.text('Режим записи', role='muted')
                dpg.add_radio_button(items=[MODE_NEW, MODE_ATTACH],
                                     horizontal=True, default_value=MODE_NEW,
                                     tag=T_MODE, callback=_on_mode_changed)
            with dpg.group():
                _theme.text('Температура точки, C', role='muted')
                dpg.add_input_int(tag=T_TEMP, default_value=25, width=120,
                                  min_clamped=True, min_value=-100,
                                  max_clamped=True, max_value=300)

        with dpg.group(horizontal=True):
            with dpg.group():
                _theme.text('Замер (Measure_ID)', role='muted')
                dpg.add_combo(items=[], width=420, tag=T_MEASURE, enabled=False)
            dpg.add_button(label='Обновить список', width=150, height=30,
                           callback=_refresh_measures,
                           tag=T_MEASURE_REFRESH, enabled=False)

        with dpg.group():
            _theme.text('Измерительный круг (необязательно)', role='muted')
            dpg.add_input_text(
                tag=T_WHEELS, width=320, decimal=False,
                hint='Номер круга (Wheel_ID); несколько - через запятую, '
                     'например 12, 15')

        _theme.hint('Номер круга-носителя связывает замер с таблицей '
                    'measure_wheels; новые номера автоматически попадают '
                    'в справочник wheels. Пусто - не привязывать.', wrap=900)

        dpg.add_spacer(height=6)
        dpg.add_button(label='Записать в БД', width=180, height=34,
                       callback=_on_write_click, tag=T_WRITE_BTN, enabled=False)

        # --- Ход записи ---------------------------------------------------------
        _theme.section('Ход записи')
        dpg.add_progress_bar(tag=T_PROGRESS, default_value=0.0,
                             width=-1, height=14)
        dpg.add_input_text(tag=T_LOG, multiline=True, readonly=True,
                           width=-1, height=-1, tracked=True, track_offset=1.0)

    _theme.bind(WINDOW_TAG)
    _theme.bind_primary(T_WRITE_BTN)
    _theme.bind_primary('spur_import_read_btn')
    _theme.bind_progress(T_PROGRESS)
    _register_for_window_manager()


def _register_for_window_manager():
    try:
        from window_manager import register
        register(WINDOW_TAG, 'Импорт нежелательных резонансов',
                 lambda: create_spur_import_window())
    except Exception as e:
        print(f'[Spur_Import] window_manager register error: {e}')


def show_spur_import_window():
    """Показать окно (создать при необходимости)."""
    if dpg.does_item_exist(WINDOW_TAG):
        dpg.configure_item(WINDOW_TAG, show=True)
        try:
            dpg.focus_item(WINDOW_TAG)
        except Exception:
            pass
    else:
        create_spur_import_window()
