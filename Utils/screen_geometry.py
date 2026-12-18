"""Геометрия вьюпорта с учётом панели задач Windows.

Проблема
    Вьюпорт, созданный размером с весь монитор (высота = высоте монитора,
    позиция (0, 0)), перекрывал панель задач: нижняя часть интерфейса
    оказывалась под панелью. Кроме того, Windows считает такое окно
    "перекрывающим весь экран" (restore-прямоугольник накрывает монитор),
    поэтому при максимизации разворачивало его на весь монитор ПОВЕРХ
    панели задач - и часть интерфейса пропадала из вида.

Решение
    - safe_viewport_geometry(): вьюпорт создаётся в пределах рабочей
      области экрана (SPI_GETWORKAREA: монитор минус панель задач) с
      учётом высоты заголовка/рамки окна. Restore-прямоугольник больше не
      накрывает монитор целиком, поэтому максимизация выполняется
      стандартно - в пределах рабочей области, панель задач остаётся
      видимой, интерфейс не скрывается.
    - clamp_viewport_to_work_area(): страховка в resize-колбэке. Если
      клиентская область вьюпорта всё же оказалась выше/шире рабочей
      области (например, окно вручную растянули на весь монитор, а затем
      развернули), она аккуратно возвращается в пределы рабочей области.

Обе функции безопасны: любые ошибки (не Windows, нет dpg-контекста,
отказ системного вызова) переводят их в режим "ничего не делать" и
сохраняют прежнее поведение. Модуль не импортирует dearpygui на верхнем
уровне, чтобы чистые функции можно было тестировать без GUI.

Используется в main.py (основное приложение) и Power_Measure/main_gui.py
(RT - Montage Control).
"""
import ctypes
import sys

# SystemParametersInfo: получить рабочую область (монитор минус панель задач)
SPI_GETWORKAREA = 0x0030

# Минимально разумный размер вьюпорта (защита от вырожденных значений)
_MIN_WIDTH = 640
_MIN_HEIGHT = 480

# Допуск в пикселях: не считаем выходом за рабочую область
_CLAMP_TOLERANCE = 2

# Дополнительный запас: окно с рамкой должно быть СТРОГО меньше монитора
# (совпадение размеров Windows тоже считает «полным экраном»)
_FRAME_SAFETY = 2

# Резерв под заголовок/рамку окна, если системные метрики недоступны
_DEFAULT_DECOR_ALLOWANCE = 48


class _RECT(ctypes.Structure):
    _fields_ = [
        ('left', ctypes.c_long),
        ('top', ctypes.c_long),
        ('right', ctypes.c_long),
        ('bottom', ctypes.c_long),
    ]


def get_work_area():
    """Рабочая область основного монитора: (x, y, width, height).

    На Windows - SystemParametersInfoW(SPI_GETWORKAREA): монитор минус
    панель задач (в тех же координатах, что и GLFW/DearPyGui). На других
    платформах или при ошибке - None.
    """
    if sys.platform != 'win32':
        return None
    try:
        rect = _RECT()
        ok = ctypes.windll.user32.SystemParametersInfoW(
            SPI_GETWORKAREA, 0, ctypes.byref(rect), 0)
        if not ok:
            return None
        width = int(rect.right) - int(rect.left)
        height = int(rect.bottom) - int(rect.top)
        if width <= 0 or height <= 0:
            return None
        return (int(rect.left), int(rect.top), width, height)
    except Exception:
        return None


def _decor_allowance():
    """Высота заголовка + рамки окна Windows (выступ за клиентскую область).

    GetSystemMetrics возвращает значения с учётом DPI процесса, поэтому
    они согласованы с координатами GLFW/DearPyGui.
    """
    try:
        user32 = ctypes.windll.user32
        sm_caption = user32.GetSystemMetrics(4)    # SM_CYCAPTION
        sm_frame = user32.GetSystemMetrics(33)     # SM_CYFRAME
        sm_padded = user32.GetSystemMetrics(92)    # SM_CXPADDEDBORDER
        allowance = int(sm_caption) + 2 * (int(sm_frame) + int(sm_padded))
        if allowance > 0:
            return allowance
    except Exception:
        pass
    return _DEFAULT_DECOR_ALLOWANCE


def safe_viewport_geometry(monitor):
    """Геометрия вьюпорта (x, y, width, height), не перекрывающая панель задач.

    monitor - объект screeninfo (атрибуты x, y, width, height).

    Рабочая область (SPI_GETWORKAREA) описывает только основной монитор,
    поэтому учитывается лишь для монитора в позиции (0, 0); для остальных
    мониторов и на не-Windows платформах возвращается полный размер
    монитора (прежнее поведение).
    """
    mon_x = int(getattr(monitor, 'x', 0) or 0)
    mon_y = int(getattr(monitor, 'y', 0) or 0)
    mon_w = int(getattr(monitor, 'width', 0) or 0)
    mon_h = int(getattr(monitor, 'height', 0) or 0)

    if mon_w <= 0 or mon_h <= 0:
        return (mon_x, mon_y, mon_w, mon_h)

    work = get_work_area()
    if not work or mon_x != 0 or mon_y != 0:
        return (mon_x, mon_y, mon_w, mon_h)

    wx, wy, ww, wh = work
    # Высота панели задач - по разнице полного размера монитора и рабочей
    # области (не полагаемся на константы темы Windows).
    taskbar_h = max(0, mon_h - wh)
    decor = _decor_allowance()

    width = max(_MIN_WIDTH, min(ww, mon_w))
    # Клиентская область:
    #   1) не заходит в зону панели задач: height <= wh;
    #   2) окно вместе с рамкой/заголовком (decor) СТРОГО не накрывает
    #      монитор целиком: height <= wh + taskbar_h - decor - запас,
    #      иначе Windows максимизирует его поверх панели задач.
    height = max(_MIN_HEIGHT,
                 min(wh, wh + taskbar_h - decor - _FRAME_SAFETY))
    return (wx, wy, width, height)


def clamp_viewport_to_work_area(monitor=None):
    """Вернуть клиентскую область вьюпорта в пределы рабочей области.

    Вызывать из resize-колбэка DearPyGui (после setup_dearpygui). Если
    вьюпорт выше/шире рабочей области (окно уходит под панель задач),
    размеры аккуратно подгоняются. True - если размеры были изменены.

    monitor - объект screeninfo основного монитора: правка применяется
    только когда вьюпорт находится на этом мониторе (рабочая область из
    SPI_GETWORKAREA относится именно к нему); на других мониторах
    вьюпорт не трогается.
    """
    if sys.platform != 'win32':
        return False
    work = get_work_area()
    if not work:
        return False

    try:
        import dearpygui.dearpygui as dpg
        pos = dpg.get_viewport_pos()
        width = int(dpg.get_viewport_width() or 0)
        height = int(dpg.get_viewport_height() or 0)
    except Exception:
        return False

    # Правка только для вьюпорта на мониторе, для которого известна
    # рабочая область (см. докстринг).
    if monitor is not None:
        try:
            mon_x = int(getattr(monitor, 'x', 0) or 0)
            mon_y = int(getattr(monitor, 'y', 0) or 0)
            mon_w = int(getattr(monitor, 'width', 0) or 0)
            mon_h = int(getattr(monitor, 'height', 0) or 0)
            px, py = int(pos[0]), int(pos[1])
            if mon_w > 0 and mon_h > 0:
                inside = (mon_x <= px < mon_x + mon_w
                          and mon_y <= py < mon_y + mon_h)
                if not inside:
                    return False
        except Exception:
            pass

    if width <= 0 or height <= 0:
        return False

    _, _, ww, wh = work
    new_w, new_h = width, height
    changed = False
    if height - wh > _CLAMP_TOLERANCE:      # выше рабочей области
        new_h = wh
        changed = True
    if width - ww > _CLAMP_TOLERANCE:       # шире рабочей области
        new_w = ww
        changed = True
    if not changed:
        return False

    try:
        if new_h != height:
            dpg.set_viewport_height(new_h)
        if new_w != width:
            dpg.set_viewport_width(new_w)
        return True
    except Exception:
        return False
