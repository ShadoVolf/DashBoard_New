"""Единая тема модуля «Измерения».

Тёмная панель прибора: плотные отступы, скругления, один акцентный
цвет для главного действия. Шрифт подключается только к окнам модуля
(Segoe UI на Windows, Liberation Sans в Linux) и не подменяет шрифт
всего приложения.

Теги кнопок «ПУСК / уже обработано» сохранены:
    Use_button_theme      — действие ещё не выполнено
    Not_Use_button_theme  — действие уже выполнено
"""
import os

import dearpygui.dearpygui as dpg


# --- палитра (RGBA) -------------------------------------------------------
BG = (16, 20, 28, 255)
BG_CHILD = (20, 26, 36, 255)
BG_POPUP = (24, 30, 42, 255)
BG_INPUT = (32, 40, 56, 255)
BG_INPUT_HOVER = (42, 54, 74, 255)
BG_INPUT_ACTIVE = (48, 66, 92, 255)
BORDER = (62, 78, 102, 255)
BORDER_SOFT = (44, 56, 74, 255)
ACCENT = (64, 176, 214, 255)
ACCENT_HOVER = (96, 198, 230, 255)
ACCENT_ACTIVE = (36, 136, 172, 255)
ACCENT_SOFT = (24, 92, 118, 255)
TEXT = (232, 238, 246, 255)
MUTED = (154, 168, 188, 255)
DIM = (110, 124, 146, 255)
OK = (96, 204, 160, 255)
OK_BG = (28, 78, 66, 255)
WARN = (232, 184, 84, 255)
BAD = (232, 120, 112, 255)
WHITE = (248, 250, 252, 255)
HEADER = (22, 48, 66, 255)
TITLE = (14, 28, 40, 255)
TITLE_ON = (18, 56, 78, 255)
ROW = (20, 26, 36, 255)
ROW_ALT = (26, 34, 48, 255)

# Короткие RGB для dpg.add_text(color=...)
ACCENT_RGB = ACCENT[:3]
MUTED_RGB = MUTED[:3]
OK_RGB = OK[:3]
WARN_RGB = WARN[:3]
BAD_RGB = BAD[:3]
TEXT_RGB = TEXT[:3]
PSI_RGB = (255, 132, 108)    # ПСИ — тёплый красный, как раньше по смыслу
OTK_RGB = (96, 210, 150)     # ОТК — зелёный
SAVED_RGB = (150, 206, 176)  # «Сохранено» — подтверждение, не ошибка

THEME = "tm_modern_theme"
PRIMARY_BTN = "tm_btn_primary"
PROGRESS = "tm_progress_theme"
DISPLAY = "tm_display_field"

_FONT = None
_FONT_BOLD = None
_READY = False

_FONT_REGULAR = (
    r"C:\Windows\Fonts\segoeui.ttf",
    r"C:\Windows\Fonts\arial.ttf",
    r"C:\Windows\Fonts\tahoma.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
)
_FONT_BOLD_PATHS = (
    r"C:\Windows\Fonts\segoeuib.ttf",
    r"C:\Windows\Fonts\arialbd.ttf",
    r"C:\Windows\Fonts\tahomabd.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
)


def _first_existing(paths):
    for path in paths:
        if path and os.path.isfile(path):
            return path
    return None


def _add_color(name, rgba):
    enum = getattr(dpg, name, None)
    if enum is None:
        return
    try:
        dpg.add_theme_color(enum, rgba)
    except Exception:
        pass


def _add_style(name, *values):
    enum = getattr(dpg, name, None)
    if enum is None:
        return
    try:
        dpg.add_theme_style(enum, *values)
    except Exception:
        pass


def _load_fonts():
    """Шрифт с кириллицей. Ошибка загрузки не должна ломать окна."""
    global _FONT, _FONT_BOLD
    if _FONT is not None:
        return
    regular = _first_existing(_FONT_REGULAR)
    if not regular:
        _FONT = False
        return
    bold = _first_existing(_FONT_BOLD_PATHS)
    try:
        with dpg.font_registry():
            with dpg.font(regular, 15) as font:
                dpg.add_font_range_hint(dpg.mvFontRangeHint_Default)
                dpg.add_font_range_hint(dpg.mvFontRangeHint_Cyrillic)
                _FONT = font
            if bold:
                with dpg.font(bold, 15) as font_bold:
                    dpg.add_font_range_hint(dpg.mvFontRangeHint_Default)
                    dpg.add_font_range_hint(dpg.mvFontRangeHint_Cyrillic)
                    _FONT_BOLD = font_bold
    except Exception:
        _FONT = False
        _FONT_BOLD = None


def _button_theme(tag, bg, hover, active, text):
    if dpg.does_item_exist(tag):
        return
    with dpg.theme(tag=tag):
        with dpg.theme_component(dpg.mvButton):
            dpg.add_theme_color(dpg.mvThemeCol_Button, bg)
            dpg.add_theme_color(dpg.mvThemeCol_ButtonHovered, hover)
            dpg.add_theme_color(dpg.mvThemeCol_ButtonActive, active)
            dpg.add_theme_color(dpg.mvThemeCol_Text, text)
            dpg.add_theme_color(dpg.mvThemeCol_Border, bg)
            _add_style("mvStyleVar_FrameRounding", 6)
            _add_style("mvStyleVar_FramePadding", 10, 5)


def ensure():
    """Создать тему один раз за сессию."""
    global _READY
    if _READY and dpg.does_item_exist(THEME):
        return
    _load_fonts()

    if not dpg.does_item_exist(THEME):
        with dpg.theme(tag=THEME):
            with dpg.theme_component(dpg.mvAll):
                _add_color("mvThemeCol_Text", TEXT)
                _add_color("mvThemeCol_TextDisabled", DIM)
                _add_color("mvThemeCol_WindowBg", BG)
                _add_color("mvThemeCol_ChildBg", BG_CHILD)
                _add_color("mvThemeCol_PopupBg", BG_POPUP)
                _add_color("mvThemeCol_Border", BORDER)
                _add_color("mvThemeCol_BorderShadow", (0, 0, 0, 0))
                _add_color("mvThemeCol_FrameBg", BG_INPUT)
                _add_color("mvThemeCol_FrameBgHovered", BG_INPUT_HOVER)
                _add_color("mvThemeCol_FrameBgActive", BG_INPUT_ACTIVE)
                _add_color("mvThemeCol_TitleBg", TITLE)
                _add_color("mvThemeCol_TitleBgActive", TITLE_ON)
                _add_color("mvThemeCol_TitleBgCollapsed", TITLE)
                _add_color("mvThemeCol_MenuBarBg", TITLE)
                _add_color("mvThemeCol_ScrollbarBg", BG)
                _add_color("mvThemeCol_ScrollbarGrab", (70, 86, 110, 255))
                _add_color("mvThemeCol_ScrollbarGrabHovered", (92, 112, 140, 255))
                _add_color("mvThemeCol_ScrollbarGrabActive", ACCENT)
                _add_color("mvThemeCol_CheckMark", ACCENT)
                _add_color("mvThemeCol_SliderGrab", ACCENT)
                _add_color("mvThemeCol_SliderGrabActive", ACCENT_HOVER)
                _add_color("mvThemeCol_Button", (40, 52, 70, 255))
                _add_color("mvThemeCol_ButtonHovered", (54, 72, 96, 255))
                _add_color("mvThemeCol_ButtonActive", ACCENT_SOFT)
                _add_color("mvThemeCol_Header", HEADER)
                _add_color("mvThemeCol_HeaderHovered", (36, 78, 104, 255))
                _add_color("mvThemeCol_HeaderActive", ACCENT_SOFT)
                _add_color("mvThemeCol_Separator", BORDER_SOFT)
                _add_color("mvThemeCol_SeparatorHovered", ACCENT)
                _add_color("mvThemeCol_SeparatorActive", ACCENT_HOVER)
                _add_color("mvThemeCol_ResizeGrip", (70, 90, 112, 90))
                _add_color("mvThemeCol_ResizeGripHovered", ACCENT)
                _add_color("mvThemeCol_ResizeGripActive", ACCENT_HOVER)
                _add_color("mvThemeCol_Tab", (32, 44, 60, 255))
                _add_color("mvThemeCol_TabHovered", ACCENT_SOFT)
                _add_color("mvThemeCol_TabActive", ACCENT_SOFT)
                _add_color("mvThemeCol_TabUnfocused", (28, 36, 48, 255))
                _add_color("mvThemeCol_TabUnfocusedActive", (32, 52, 70, 255))
                _add_color("mvThemeCol_TableHeaderBg", HEADER)
                _add_color("mvThemeCol_TableBorderStrong", BORDER)
                _add_color("mvThemeCol_TableBorderLight", BORDER_SOFT)
                _add_color("mvThemeCol_TableRowBg", ROW)
                _add_color("mvThemeCol_TableRowBgAlt", ROW_ALT)
                _add_color("mvThemeCol_TextSelectedBg", (36, 110, 140, 160))
                _add_color("mvThemeCol_PlotHistogram", ACCENT)
                _add_color("mvThemeCol_PlotHistogramHovered", ACCENT_HOVER)
                _add_color("mvThemeCol_NavHighlight", ACCENT)
                _add_style("mvStyleVar_WindowRounding", 8)
                _add_style("mvStyleVar_ChildRounding", 8)
                _add_style("mvStyleVar_FrameRounding", 6)
                _add_style("mvStyleVar_PopupRounding", 8)
                _add_style("mvStyleVar_ScrollbarRounding", 8)
                _add_style("mvStyleVar_GrabRounding", 6)
                _add_style("mvStyleVar_TabRounding", 6)
                _add_style("mvStyleVar_WindowPadding", 12, 10)
                _add_style("mvStyleVar_FramePadding", 8, 5)
                _add_style("mvStyleVar_ItemSpacing", 8, 6)
                _add_style("mvStyleVar_ItemInnerSpacing", 6, 4)
                _add_style("mvStyleVar_CellPadding", 8, 5)
                _add_style("mvStyleVar_ScrollbarSize", 12)
                _add_style("mvStyleVar_WindowBorderSize", 1)
                _add_style("mvStyleVar_FrameBorderSize", 0)
                _add_style("mvStyleVar_IndentSpacing", 16)

    _button_theme(
        PRIMARY_BTN,
        (18, 118, 152, 255),
        (32, 154, 192, 255),
        (14, 92, 122, 255),
        WHITE,
    )
    # Готово к запуску — тот же акцент, что и главное действие.
    _button_theme(
        "Use_button_theme",
        (18, 118, 152, 255),
        (32, 154, 192, 255),
        (14, 92, 122, 255),
        WHITE,
    )
    # Уже выполнено — приглушённый, чтобы не конкурировать с «ПУСК».
    _button_theme(
        "Not_Use_button_theme",
        (42, 58, 56, 255),
        (56, 76, 72, 255),
        (36, 50, 48, 255),
        (176, 204, 190, 255),
    )
    if not dpg.does_item_exist(PROGRESS):
        with dpg.theme(tag=PROGRESS):
            with dpg.theme_component(dpg.mvProgressBar):
                _add_color("mvThemeCol_PlotHistogram", ACCENT)
                _add_color("mvThemeCol_PlotHistogramHovered", ACCENT_HOVER)
                _add_color("mvThemeCol_FrameBg", BG_INPUT)
                _add_style("mvStyleVar_FrameRounding", 6)
    if not dpg.does_item_exist(DISPLAY):
        with dpg.theme(tag=DISPLAY):
            with dpg.theme_component(dpg.mvInputText):
                _add_color("mvThemeCol_FrameBg", (26, 36, 50, 255))
                _add_color("mvThemeCol_FrameBgHovered", (30, 42, 58, 255))
                _add_color("mvThemeCol_FrameBgActive", (30, 42, 58, 255))
                _add_color("mvThemeCol_Border", BORDER_SOFT)
                _add_style("mvStyleVar_FrameRounding", 6)
                _add_style("mvStyleVar_FrameBorderSize", 1)
    _READY = True


def bind(tag):
    """Повесить тему (и шрифт модуля) на окно."""
    if not tag or not dpg.does_item_exist(tag):
        return
    try:
        ensure()
        dpg.bind_item_theme(tag, THEME)
    except Exception:
        return
    if _FONT:
        try:
            dpg.bind_item_font(tag, _FONT)
        except Exception:
            pass


def bind_primary(tag):
    if not tag or not dpg.does_item_exist(tag):
        return
    try:
        ensure()
        dpg.bind_item_theme(tag, PRIMARY_BTN)
    except Exception:
        pass


def bind_progress(tag):
    if not tag or not dpg.does_item_exist(tag):
        return
    try:
        ensure()
        dpg.bind_item_theme(tag, PROGRESS)
    except Exception:
        pass


def bind_display(tag):
    if not tag or not dpg.does_item_exist(tag):
        return
    try:
        ensure()
        dpg.bind_item_theme(tag, DISPLAY)
    except Exception:
        pass


def section(title):
    """Заголовок блока: акцент + линия."""
    try:
        ensure()
    except Exception:
        pass
    dpg.add_spacer(height=2)
    text_id = dpg.add_text(title, color=ACCENT_RGB)
    if _FONT_BOLD:
        try:
            dpg.bind_item_font(text_id, _FONT_BOLD)
        except Exception:
            pass
    dpg.add_separator()


def hint(text):
    dpg.add_text(text, color=MUTED_RGB, wrap=0)


def field(caption, tag, width, **kwargs):
    """Подпись над полем. Тег поля не меняется."""
    with dpg.group():
        dpg.add_text(caption, color=MUTED_RGB)
        dpg.add_input_text(tag=tag, width=width, **kwargs)
