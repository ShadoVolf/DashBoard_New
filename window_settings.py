"""Сохранение размеров и положения окон (изменения пользователя).

Как работает:
    - один раз в секунду (троттлинг, чтобы не грузить UI и диск) опрашивает
      все окна DearPyGui через window_settings.tick() из главного цикла;
    - при первом обнаружении окна применяет к нему сохранённые
      размер/положение (восстановление после перезапуска);
    - при изменении пользователем размера/положения окна обновляет кэш и
      записывает изменения в window_layout.json рядом с программой;
    - при выходе main.py вызывает save_now() - финальное сохранение.

Правила трекинга:
    - сохраняются только окна со строковым тегом (тег определяется через
      dpg.get_item_alias: dpg.get_windows() возвращает числовые id, а
      восстанавливать можно только именованные окна - их тег живёт
      между запусками);
    - не сохраняются окна с autosize, а также окна с no_resize+no_move
      (пользователь всё равно не может их изменить);
    - не сохраняются окна адаптивной раскладки модулей (см. _IGNORE_TAGS):
      модуль перекладывает их сам при каждом resize вьюпорта;
    - скрытые окна не опрашиваются (их последнее показанное состояние
      уже сохранено).

Управляется настройкой Options: 'save_window_layout'
(окно «Настройки», пункт 'Сохранять размеры и положение окон').

Кнопка 'Сбросить раскладку окон' (окно «Настройки», раздел «Окна»)
вызывает reset_layout(): возвращает окнам исходные размеры/положения
(снимок фиксируется при создании окна в этой сессии) и удаляет
сохранённые пользовательские изменения (window_layout.json).
"""
import json
import os
import time

import dearpygui.dearpygui as dpg

LAYOUT_FILENAME = 'window_layout.json'
_TICK_INTERVAL = 1.0  # сек между опросами окон

# Окна адаптивной раскладки модулей: их размер/положение пересчитывается
# от вьюпорта при каждом resize (Temperature_Measure._layout,
# Spektr_Komplekt.windows), поэтому пользовательские значения сохранять
# нельзя - модуль всё равно перекроет.
_IGNORE_TAGS = {
    'select_measure_file_windows',
    'measure_window',
    'stat_result_window',
    'SpektrKomplekt_MainWindow',
}

# Временные диалоги-сообщения: создаются заново и центрируются при каждом
# показе - восстановление старой позиции только мешает.
_IGNORE_PREFIXES = ('Message_windows_',)

_KNOWN_WINDOWS: dict = {}   # тег окна -> внутренний item id (меняется при пересоздании)
_STORE: dict = {}             # tag -> {'pos': [x, y], 'size': [w, h]}
_DEFAULTS: dict = {}          # tag -> исходная (кодовая) раскладка окна,
                              # снятая при его создании в этой сессии;
                              # нужна кнопке 'Сбросить раскладку окон'
_DIRTY = False                # кэш изменён, но ещё не записан на диск
_LOADED = False
_LAST_CHECK = 0.0


# =============================================================================
# Настройка включения (Options) и файл хранения
# =============================================================================
def is_enabled() -> bool:
    """True = сохранение/восстановление раскладки окон включено."""
    try:
        from Options import is_window_layout_saving_enabled
        return bool(is_window_layout_saving_enabled())
    except Exception:
        return True


def _layout_path() -> str:
    try:
        from Options import get_app_directory
        base = get_app_directory()
    except Exception:
        base = os.getcwd()
    return os.path.join(base, LAYOUT_FILENAME)


def _ensure_loaded():
    global _LOADED, _STORE
    if _LOADED:
        return
    _LOADED = True
    path = _layout_path()
    if not os.path.isfile(path):
        _STORE = {}
        return
    try:
        with open(path, 'r', encoding='utf-8') as f:
            data = json.load(f)
        if isinstance(data, dict):
            _STORE = {
                str(k): v for k, v in data.items()
                if isinstance(v, dict)
            }
        print(f'[WindowLayout] загружено {len(_STORE)} окон из {path}')
    except Exception as e:
        print(f'[WindowLayout] не удалось прочитать {path}: {e}')


def _write():
    """Записать кэш на диск (атомарно, через временный файл)."""
    global _DIRTY
    _DIRTY = False
    path = _layout_path()
    tmp = path + '.tmp'
    try:
        with open(tmp, 'w', encoding='utf-8') as f:
            json.dump(_STORE, f, ensure_ascii=False, indent=1)
        os.replace(tmp, path)
    except Exception as e:
        print(f'[WindowLayout] ошибка записи {path}: {e}')


def forget_saved():
    """Сбросить сохранённую раскладку (файл и кэш)."""
    global _STORE, _DIRTY
    _STORE = {}
    _DIRTY = False
    try:
        os.remove(_layout_path())
        print('[WindowLayout] сохранённая раскладка удалена')
    except OSError:
        pass


# =============================================================================
# Чтение состояния окна
# =============================================================================
def _window_config(tag):
    try:
        return dpg.get_item_configuration(tag)
    except Exception:
        return None


def _is_trackable(tag, cfg):
    """Окно вообще имеет смысл сохранять?"""
    if cfg is None:
        return False
    if cfg.get('autosize', False):
        return False  # размер вычисляет DPG, пользователь его не меняет
    if cfg.get('no_resize', False) and cfg.get('no_move', False):
        return False  # пользователь ничего изменить не может
    return True


def _window_state(tag, cfg):
    """Текущее состояние окна: (x, y, w, h)."""
    try:
        pos = dpg.get_item_pos(tag)
        pos = (int(pos[0]), int(pos[1]))
    except Exception:
        p = cfg.get('pos') or (0, 0)
        pos = (int(p[0]), int(p[1]))
    try:
        size = (int(dpg.get_item_width(tag) or 0),
                int(dpg.get_item_height(tag) or 0))
    except Exception:
        size = (int(cfg.get('width') or 0), int(cfg.get('height') or 0))
    return pos + size


# =============================================================================
# Восстановление и захват состояния
# =============================================================================
def _apply_geometry(tag, data):
    """Применить к окну размер/положение из словаря (если корректны)."""
    if not data:
        return False
    cfg = _window_config(tag)
    if cfg is None or not _is_trackable(tag, cfg):
        return False
    try:
        size = data.get('size') or (0, 0)
        if (not cfg.get('no_resize', False)
                and not cfg.get('autosize', False)
                and int(size[0]) > 0 and int(size[1]) > 0):
            dpg.configure_item(tag, width=int(size[0]), height=int(size[1]))
        if not cfg.get('no_move', False):
            pos = data.get('pos') or (0, 0)
            dpg.set_item_pos(tag, (int(pos[0]), int(pos[1])))
        return True
    except Exception as e:
        print(f'[WindowLayout] не удалось применить геометрию к {tag}: {e}')
        return False


def _apply_to_window(tag):
    """Применить сохранённые размер/положение (если есть)."""
    _apply_geometry(tag, _STORE.get(tag))


def _remember_default(tag, cfg=None):
    """Запомнить исходную (кодовую) раскладку окна этой сессии.

    Вызывается при первом обнаружении окна - ДО применения сохранённых
    пользовательских изменений, поэтому фиксирует именно размеры/положение,
    заданные кодом при создании окна. Нужна для reset_layout().
    """
    if cfg is None:
        cfg = _window_config(tag)
    if cfg is None or not _is_trackable(tag, cfg):
        return
    try:
        if not dpg.is_item_shown(tag):
            return
    except Exception:
        pass
    state = _window_state(tag, cfg)
    if state[2] > 0 and state[3] > 0:
        _DEFAULTS[tag] = {'pos': [state[0], state[1]], 'size': [state[2], state[3]]}


def _capture(tag, cfg=None):
    """Запомнить текущее состояние окна. True - если оно изменилось."""
    global _DIRTY
    if cfg is None:
        cfg = _window_config(tag)
    if cfg is None or not _is_trackable(tag, cfg):
        return False
    try:
        if not dpg.is_item_shown(tag):
            return False  # скрытые окна не опрашиваем
    except Exception:
        pass
    state = _window_state(tag, cfg)
    if state[2] <= 0 or state[3] <= 0:
        return False
    saved = {'pos': [state[0], state[1]], 'size': [state[2], state[3]]}
    if _STORE.get(tag) != saved:
        _STORE[tag] = saved
        _DIRTY = True
        return True
    return False


def _is_ignored(tag):
    return tag in _IGNORE_TAGS or tag.startswith(_IGNORE_PREFIXES)


def _resolve_tag(item_id):
    """Строковый тег окна по его id (для сохранения между запусками).

    dpg.get_windows() возвращает числовые id, поэтому именованные окна
    разрешаем через get_item_alias. Окна без тега (None) сохранять
    нельзя - их id генерируется заново при каждом запуске.
    """
    if isinstance(item_id, str):
        return item_id
    try:
        alias = dpg.get_item_alias(item_id)
        if alias:
            return str(alias)
    except Exception:
        pass
    return None


def _discovery_pass():
    """Один проход по всем окнам: восстановить новое, захватить изменения."""
    global _DIRTY
    _ensure_loaded()
    try:
        all_windows = list(dpg.get_windows())
    except Exception:
        return
    # Окна, удалённые во время работы, забываем из реестра.
    for tag in list(_KNOWN_WINDOWS.keys()):
        try:
            if not dpg.does_item_exist(tag):
                _KNOWN_WINDOWS.pop(tag, None)
        except Exception:
            pass

    changed = False
    for item_id in all_windows:
        tag = _resolve_tag(item_id)
        if not tag or _is_ignored(tag):
            continue
        cfg = _window_config(tag)
        if _KNOWN_WINDOWS.get(tag) != item_id:
            # Новое окно или пересозданное (id сменился):
            # запоминаем его исходную (кодовую) раскладку...
            _KNOWN_WINDOWS[tag] = item_id
            _remember_default(tag, cfg)
            # ...и применяем сохранённые пользовательские размер/положение.
            _apply_to_window(tag)
        changed |= _capture(tag, cfg)
    if changed:
        _write()


# =============================================================================
# Публичное API
# =============================================================================
def reset_session():
    """Сбросить состояние сессии (реестр окон, кэш перечитывается с диска).

    Нужно только при пересоздании dpg-контекста внутри одного процесса
    (тесты); при обычном перезапуске приложения процесс новый и состояние
    и так пустое.
    """
    global _KNOWN_WINDOWS, _DEFAULTS, _STORE, _LOADED, _DIRTY
    _KNOWN_WINDOWS = {}
    _DEFAULTS = {}
    _STORE = {}
    _LOADED = False
    _DIRTY = False


def reset_layout() -> int:
    """Сбросить раскладку окон (кнопка 'Сбросить раскладку окон').

    1) возвращает открытым окнам исходные (кодовые) размеры и положения -
       снимки, зафиксированные при создании каждого окна в этой сессии;
    2) удаляет сохранённые пользовательские изменения (window_layout.json
       и кэш), чтобы после перезапуска окна открылись с исходными размерами.

    Работает независимо от настройки save_window_layout: это явное
    действие пользователя, а не режим сохранения.
    Возвращает число окон, к которым применён сброс.
    """
    count = 0
    for tag in list(_DEFAULTS.keys()):
        if _is_ignored(tag):
            continue
        try:
            if not dpg.does_item_exist(tag):
                _DEFAULTS.pop(tag, None)
                continue
        except Exception:
            continue
        if _apply_geometry(tag, _DEFAULTS.get(tag)):
            count += 1
    forget_saved()
    print(f'[WindowLayout] раскладка сброшена (окон: {count}), '
          'сохранённые изменения удалены')
    return count


def apply_all():
    """Немедленно применить сохранённую раскладку ко всем текущим окнам.

    Вызывается из main.py один раз при старте (после создания окон).
    """
    if not is_enabled():
        return
    try:
        _discovery_pass()
    except Exception as e:
        print(f'[WindowLayout] apply_all: {e}')


def tick():
    """Периодический опрос окон. Вызывать из главного цикла каждый кадр.

    Внутри троттлинг: реальная работа выполняется не чаще, чем раз в
    _TICK_INTERVAL секунд.
    """
    global _LAST_CHECK
    if not is_enabled():
        return
    now = time.monotonic()
    if now - _LAST_CHECK < _TICK_INTERVAL:
        return
    _LAST_CHECK = now
    try:
        _discovery_pass()
    except Exception as e:
        print(f'[WindowLayout] tick: {e}')


def save_now():
    """Финальное сохранение состояния всех окон (при выходе)."""
    if not is_enabled():
        return
    try:
        _discovery_pass()
    except Exception as e:
        print(f'[WindowLayout] save_now: {e}')
    if _DIRTY:
        _write()
