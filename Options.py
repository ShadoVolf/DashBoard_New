import os
from datetime import date
from datetime import datetime
from urllib.parse import urlparse
import serial
import glob

# Параметры подключения
server = 'SQL4\\SQLAPPS'  # Имя сервера и экземпляра
database = 'RqSql'  # Имя базы данных
username = 'msql'  # Логин
password = 'MkndKfEquAqDexj'  # Пароль


def get_connection_string():
    sqlengine = 'mysql+mysqlconnector://xampp:43FPa!29S8HQeAW@MES1:3306/coordinator'
    return sqlengine


def parse_connection_string():
    """Парсит URI подключения и извлекает параметры."""
    try:
        parsed = urlparse(get_connection_string())
        return {
            'user': parsed.username,
            'password': parsed.password,
            'host': parsed.hostname,
            'port': parsed.port,
            'database': parsed.path.lstrip('/')
        }
    except Exception as e:
        print(f"Ошибка парсинга URI: {e}")
        return None


_shared_engine = None


def get_shared_engine():
    """Singleton SQLAlchemy engine с connection pool для повторного использования."""
    global _shared_engine
    if _shared_engine is None:
        from sqlalchemy import create_engine
        _shared_engine = create_engine(
            str(get_connection_string()),
            pool_pre_ping=True,
            pool_recycle=3600,
        )
    return _shared_engine


def get_MSSQL_connection_string():
    sqlengine = f"mssql+pyodbc://{username}:{password}@{server}/{database}?driver=ODBC+Driver+17+for+SQL+Server"
    return sqlengine


def get_measure_protokol_path():
    """Возвращает путь к файлам протоколов"""
    # Получаем текущую директорию запуска программы
    current_directory = os.getcwd()

    # Формируем путь к папке "Протоколы"
    protocols_path = os.path.join(current_directory, "Протоколы")

    # Создаем папку, если она не существует
    os.makedirs(protocols_path, exist_ok=True)
    return protocols_path


def get_rt_measure_protokol_path():
    """Возвращает путь к файлам протоколов"""
    # Получаем текущую директорию запуска программы
    current_directory = os.getcwd()

    # Формируем путь к папке "Протоколы"
    protocols_path = os.path.join(current_directory, "Измерения")

    # Создаем папку, если она не существует
    os.makedirs(protocols_path, exist_ok=True)
    return protocols_path


# Возвращает путь к папке с катинками для программы
def get_pict_path():
    """Возвращает путь к файлам протоколов"""
    # Получаем текущую директорию запуска программы
    current_directory = os.getcwd()

    # Формируем путь к папке "Pictures"
    path = os.path.join(current_directory, "Pictures")

    # Создаем папку, если она не существует
    os.makedirs(path, exist_ok=True)
    return path


# Возвращает текущую диекторию запуска программы
def get_system_path():
    return os.getcwd()


def get_current_date() -> str:
    """Возвращает текущую дату в формате 'dd.mm.yyyy'"""
    return date.today().strftime("%d.%m.%Y")


def get_current_datetime() -> str:
    """Возвращает текущую дату и время в формате 'dd.mm.yyyy HH.MM.SS'"""
    return datetime.now().strftime("%d.%m.%Y %H:%M:%S")


def get_current_time() -> str:
    """Возвращает текущую дату и время в формате 'dd.mm.yyyy HH.MM.SS'"""
    return datetime.now().strftime("%H:%M:%S")


# Центрирует заданное окно в контексте
def center_window(dpg, name_window):
    viewport_width = dpg.get_viewport_client_width()
    viewport_height = dpg.get_viewport_client_height()
    window_width = dpg.get_item_width(name_window)
    window_height = dpg.get_item_height(name_window)
    x = (viewport_width - window_width) // 2
    y = (viewport_height - window_height) // 2
    dpg.set_item_pos(name_window, [x, y])


# Возвращает список доступный com портов в системе
def get_available_com_ports():
    """Возвращает список доступных COM-портов."""
    if os.name == 'nt':  # Windows
        ports = ['COM' + str(i + 1) for i in range(256)]
    elif os.name == 'posix':  # Linux/macOS
        ports = glob.glob('/dev/ttyACM*') + glob.glob('/dev/ttyUSB*') + glob.glob('/dev/ttyS*')
    else:
        raise EnvironmentError('Unsupported operating system')

    available_ports = []
    for port in ports:
        try:
            # Попытка открыть порт (без реального использования) для проверки его доступности.
            with serial.Serial(port):
                available_ports.append(port)
        except serial.SerialException:
            pass  # Порт недоступен
    return available_ports


# Выводит окно с сообщением
def show_message(dpg, header, message):
    from theme_settings import ui_theme
    tag = f'Message_windows_{header}'
    if dpg.does_item_exist(tag):
        dpg.delete_item(tag)
    with dpg.window(width=360, height=220,
                    label=header,
                    tag=tag):
        ui_theme.section(str(header))
        for row in message:
            dpg.add_text(str(row), wrap=330)
        dpg.add_spacer(height=8)
        btn = dpg.add_button(
            label='Закрыть', width=110,
            callback=lambda s, a, u: dpg.delete_item(tag) if dpg.does_item_exist(tag) else None,
        )
    ui_theme.bind(tag)
    ui_theme.bind_primary(btn)
    center_window(dpg, tag)


def show_message_inf(dpg, header, message):
    from theme_settings import ui_theme
    win_tag = f'Message_windows_{header}'
    txt_tag = f'Message_windows_text_{header}'
    if dpg.does_item_exist(win_tag):
        dpg.delete_item(win_tag)
    if dpg.does_item_exist(txt_tag):
        dpg.delete_item(txt_tag)
    with dpg.window(width=900, height=220,
                    label=header,
                    tag=win_tag):
        dpg.add_input_text(tag=txt_tag,
                           multiline=True,
                           readonly=True,
                           width=-1,
                           height=-1,
                           tracked=True,
                           track_offset=1.0)
        temp = ""
        for row in message:
            temp = f'{temp}\n{row}' if temp else str(row)
        dpg.set_value(txt_tag, temp)
        dpg.set_item_height(txt_tag, -1)
    ui_theme.bind(win_tag)
    ui_theme.bind_display(txt_tag)
    center_window(dpg, win_tag)


# =============================================================================
# Настройки приложения (JSON в директории программы)
# =============================================================================
import json
import sys

APP_SETTINGS_FILENAME = 'app_settings.json'

_DEFAULT_APP_SETTINGS = {
    # True  — быстрый поиск (кэш справочников, score, все кандидаты <= ppm)
    # False — классический (SQL на каждый слот, только min ppm, sort по имени)
    'fast_spec_search': True,
    # True  — использовать sklearn-модель (AI) при подборе спецификаций.
    # Работает самостоятельно и совместно с быстрым/классическим режимом.
    'use_ai_spec': False,
    # Тема интерфейса: 'default' (Dear PyGui), 'dark', 'light'
    'ui_theme': 'default',
    # True  - сохранять размеры/положение окон и восстанавливать
    #         после перезапуска (window_settings.py)
    'save_window_layout': True,
}

_app_settings_cache = None


def get_app_directory() -> str:
    """
    Каталог программы (рядом с exe после компиляции).

    PyInstaller / Nuitka: dirname(sys.executable)
    Запуск из исходников: dirname(sys.argv[0]) или cwd.
    """
    if getattr(sys, 'frozen', False):
        return os.path.dirname(os.path.abspath(sys.executable))
    argv0 = os.path.abspath(sys.argv[0]) if sys.argv and sys.argv[0] else ''
    if argv0 and not argv0.endswith(('.py', '.pyw')):
        return os.path.dirname(argv0)
    if argv0:
        d = os.path.dirname(argv0)
        if d:
            return d
    return os.getcwd()


def get_app_settings_path() -> str:
    return os.path.join(get_app_directory(), APP_SETTINGS_FILENAME)


def _ensure_settings_file() -> dict:
    """Читает JSON; при отсутствии или ошибке создаёт файл с defaults."""
    path = get_app_settings_path()
    if not os.path.isfile(path):
        data = dict(_DEFAULT_APP_SETTINGS)
        try:
            with open(path, 'w', encoding='utf-8') as f:
                json.dump(data, f, ensure_ascii=False, indent=2)
            print(f'[Settings] создан {path}')
        except Exception as e:
            print(f'[Settings] не удалось создать {path}: {e}')
        return data
    try:
        with open(path, 'r', encoding='utf-8') as f:
            data = json.load(f)
        if not isinstance(data, dict):
            raise ValueError('settings root is not object')
        changed = False
        for k, v in _DEFAULT_APP_SETTINGS.items():
            if k not in data:
                data[k] = v
                changed = True
        if changed:
            save_app_settings(data)
        return data
    except Exception as e:
        print(f'[Settings] ошибка чтения {path}: {e}, пересоздаём')
        data = dict(_DEFAULT_APP_SETTINGS)
        try:
            with open(path, 'w', encoding='utf-8') as f:
                json.dump(data, f, ensure_ascii=False, indent=2)
        except Exception as e2:
            print(f'[Settings] не удалось пересоздать: {e2}')
        return data


def load_app_settings(force: bool = False) -> dict:
    """Загружает настройки (с кэшем в памяти)."""
    global _app_settings_cache
    if _app_settings_cache is not None and not force:
        return _app_settings_cache
    _app_settings_cache = _ensure_settings_file()
    return _app_settings_cache


def save_app_settings(data: dict = None) -> bool:
    """Сохраняет настройки на диск и обновляет кэш."""
    global _app_settings_cache
    if data is None:
        data = _app_settings_cache if _app_settings_cache is not None else dict(_DEFAULT_APP_SETTINGS)
    path = get_app_settings_path()
    try:
        with open(path, 'w', encoding='utf-8') as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        _app_settings_cache = dict(data)
        print(f'[Settings] сохранено -> {path}')
        return True
    except Exception as e:
        print(f'[Settings] ошибка записи {path}: {e}')
        return False


def is_fast_spec_search_enabled() -> bool:
    """True = быстрый автоподбор спецификаций (по умолчанию)."""
    return bool(load_app_settings().get('fast_spec_search', True))


def set_fast_spec_search(enabled: bool) -> bool:
    data = load_app_settings()
    data['fast_spec_search'] = bool(enabled)
    return save_app_settings(data)


def is_ai_spec_enabled() -> bool:
    """True = использовать sklearn-модель при подборе спецификаций."""
    return bool(load_app_settings().get('use_ai_spec', False))


def set_ai_spec_enabled(enabled: bool) -> bool:
    data = load_app_settings()
    data['use_ai_spec'] = bool(enabled)
    ok = save_app_settings(data)
    if ok and enabled:
        try:
            from Temperature_Measure.Models.predict_spc_model import get_model
            get_model(force_reload=True)
        except Exception as e:
            print(f'[Settings] AI model preload: {e}')
    return ok


def get_ui_theme() -> str:
    """Текущая сохранённая тема интерфейса ('default' | 'dark' | 'light')."""
    val = str(load_app_settings().get('ui_theme', 'default')).strip().lower()
    if val not in ('default', 'dark', 'light'):
        return 'default'
    return val


def set_ui_theme(mode: str) -> bool:
    mode = str(mode or 'default').strip().lower()
    if mode not in ('default', 'dark', 'light'):
        mode = 'default'
    data = load_app_settings()
    data['ui_theme'] = mode
    return save_app_settings(data)


def is_window_layout_saving_enabled() -> bool:
    """True = сохранять размеры/положение окон (восстановление после перезапуска)."""
    return bool(load_app_settings().get('save_window_layout', True))


def set_window_layout_saving(enabled: bool) -> bool:
    data = load_app_settings()
    data['save_window_layout'] = bool(enabled)
    return save_app_settings(data)


def create_settings_window(dpg):
    """Окно «Настройки» (меню Файл -> Настройки)."""
    from theme_settings import ui_theme
    from Temperature_Measure import _layout

    tag = 'app_settings_window'
    if dpg.does_item_exist(tag):
        dpg.delete_item(tag)

    settings = load_app_settings(force=True)
    fast = bool(settings.get('fast_spec_search', True))
    use_ai = bool(settings.get('use_ai_spec', False))
    save_layout = bool(settings.get('save_window_layout', True))
    saved_theme = get_ui_theme()

    label_to_mode = {v: k for k, v in ui_theme.THEME_LABELS.items()}
    mode_labels = [
        ui_theme.THEME_LABELS[ui_theme.MODE_DEFAULT],
        ui_theme.THEME_LABELS[ui_theme.MODE_DARK],
        ui_theme.THEME_LABELS[ui_theme.MODE_LIGHT],
    ]
    current_label = ui_theme.THEME_LABELS.get(
        saved_theme, ui_theme.THEME_LABELS[ui_theme.MODE_DEFAULT]
    )

    def _on_theme_preview(sender, app_data, user_data):
        mode = label_to_mode.get(app_data, ui_theme.MODE_DEFAULT)
        ui_theme.apply_theme(mode, save=False)

    def _on_save(sender, app_data, user_data):
        val = dpg.get_value('settings_fast_spec_search')
        set_fast_spec_search(bool(val))
        ai_val = dpg.get_value('settings_use_ai_spec')
        set_ai_spec_enabled(bool(ai_val))

        chosen_label = dpg.get_value('settings_ui_theme')
        chosen_mode = label_to_mode.get(chosen_label, ui_theme.MODE_DEFAULT)
        set_ui_theme(chosen_mode)
        ui_theme.apply_theme(chosen_mode, save=False)

        layout_val = dpg.get_value('settings_save_window_layout')
        set_window_layout_saving(bool(layout_val))

        try:
            from Temperature_Measure.Analyze_Data import clear_spec_cache
            clear_spec_cache()
        except Exception:
            pass
        mode_txt = 'быстрый' if val else 'классический'
        ai_txt = 'вкл' if ai_val else 'выкл'
        layout_txt = 'вкл' if layout_val else 'выкл'
        print(
            f'[Settings] режим поиска спецификаций: {mode_txt}; '
            f'AI: {ai_txt}; тема: {chosen_mode}; '
            f'сохранение окон: {layout_txt}'
        )
        if dpg.does_item_exist(tag):
            dpg.delete_item(tag)

    def _on_cancel(sender, app_data, user_data):
        if ui_theme.current_mode() != saved_theme:
            ui_theme.apply_theme(saved_theme, save=False)
        if dpg.does_item_exist(tag):
            dpg.delete_item(tag)

    def _on_save_model_db(sender, app_data, user_data):
        try:
            from Temperature_Measure.Models.predict_spc_model import (
                save_model_to_db, ensure_db_table,
            )
            ensure_db_table()
            ok = save_model_to_db(name='spc_model', note='from settings UI')
            result = 'OK' if ok else 'FAIL'
            print(f'[Settings] сохранение модели в БД: {result}')
        except Exception as e:
            print(f'[Settings] save model to DB: {e}')

    def _plural_windows(n: int) -> str:
        n = int(n)
        if n % 10 == 1 and n % 100 != 11:
            return f'{n} окно'
        if n % 10 in (2, 3, 4) and n % 100 not in (12, 13, 14):
            return f'{n} окна'
        return f'{n} окон'

    def _on_reset_layout(sender, app_data, user_data):
        """Кнопка 'Сбросить раскладку окон' (см. window_settings.reset_layout)."""
        count = None
        try:
            import window_settings
            count = window_settings.reset_layout()
            print(f'[Settings] раскладка окон сброшена (окон: {count})')
        except Exception as e:
            print(f'[Settings] сброс раскладки окон: {e}')
        if not dpg.does_item_exist('settings_reset_layout_status'):
            return
        if count is None:
            dpg.set_value(
                'settings_reset_layout_status',
                'Не удалось сбросить раскладку (подробности в консоли).',
            )
        else:
            dpg.set_value(
                'settings_reset_layout_status',
                f'Раскладка сброшена ({_plural_windows(count)}). '
                'Файл сохранённых изменений удалён.',
            )

    pos, size = _layout.dialog_rect(
        fraction_w=0.34, fraction_h=0.60,
        min_w=540, min_h=580, max_w=680, max_h=760,
    )

    with dpg.window(
        label='Настройки',
        tag=tag,
        width=size[0],
        height=size[1],
        pos=pos,
        modal=False,
        no_collapse=True,
        on_close=_on_cancel,
    ):
        ui_theme.section('Оформление интерфейса')
        ui_theme.hint(
            'Выберите тему оформления (применяется сразу ко всем модулям):',
            wrap=size[0] - 40,
        )
        dpg.add_radio_button(
            items=mode_labels,
            tag='settings_ui_theme',
            default_value=current_label,
            callback=_on_theme_preview,
        )
        dpg.add_spacer(height=6)

        ui_theme.section('Окна')
        dpg.add_checkbox(
            label='Сохранять размеры и положение окон',
            tag='settings_save_window_layout',
            default_value=save_layout,
        )
        ui_theme.hint(
            'Вкл. - изменения размеров и положения окон сохраняются \n'
            'и восстанавливаются после перезапуска программы. \n'
            'Выкл. - все окна открываются с исходными размерами.',
            wrap=size[0] - 40,
        )
        dpg.add_button(
            label='Сбросить раскладку окон',
            tag='settings_reset_layout_btn',
            width=220,
            callback=_on_reset_layout,
        )
        ui_theme.hint(
            'Возвращает всем окнам исходные размеры и положения \n'
            '(сразу и после следующего запуска): сохранённые \n'
            'пользовательские изменения удаляются.',
            wrap=size[0] - 40,
        )
        ui_theme.hint('', tag='settings_reset_layout_status', wrap=size[0] - 40)
        dpg.add_spacer(height=6)

        ui_theme.section('Поиск спецификаций')
        dpg.add_checkbox(
            label='Быстрый поиск спецификаций',
            tag='settings_fast_spec_search',
            default_value=fast,
        )
        ui_theme.hint(
            'Вкл. - кэш справочников, ranking по score, все кандидаты <= ppm. \n'
            'Выкл. - классический режим (SQL на каждый слот, только min ppm).',
            wrap=size[0] - 40,
        )
        dpg.add_spacer(height=6)
        dpg.add_checkbox(
            label='Использовать AI',
            tag='settings_use_ai_spec',
            default_value=use_ai,
        )
        ui_theme.hint(
            'Вкл. - sklearn-модель (Models/spc_model) участвует в подборе: \n'
            'переупорядочивает кандидатов и может работать одна / вместе \n'
            'с быстрым или классическим режимом.',
            wrap=size[0] - 40,
        )
        dpg.add_spacer(height=6)
        dpg.add_button(
            label='Сохранить модель AI в БД',
            width=220,
            callback=_on_save_model_db,
        )
        dpg.add_spacer(height=12)
        with dpg.group(horizontal=True):
            save_btn = dpg.add_button(
                label='Сохранить', tag='settings_save_btn',
                width=130, height=30, callback=_on_save,
            )
            dpg.add_button(
                label='Отмена', width=120, height=30, callback=_on_cancel,
            )
        dpg.add_spacer(height=6)
        ui_theme.hint(f'Файл: {get_app_settings_path()}', wrap=size[0] - 40)

    ui_theme.bind(tag)
    ui_theme.bind_primary(save_btn)
    try:
        center_window(dpg, tag)
    except Exception:
        pass
