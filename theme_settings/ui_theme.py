"""Централизованная система тем приложения (По умолчанию / Тёмная / Светлая).

Режимы:
    'default' — стандартная тёмная тема Dear PyGui (как в оригинале)
    'dark'    — тёмная панель прибора (основа: модуль Temperature_Measure)
    'light'   — светлая панель прибора в той же эргономике и типографике

Экспортирует те же цвета и хелперы, что и Temperature_Measure._theme,
плюс живое переключение темы без перезапуска приложения через apply_theme(mode).
"""
import os
import weakref

import dearpygui.dearpygui as dpg

MODE_DEFAULT = "default"
MODE_DARK = "dark"
MODE_LIGHT = "light"

THEME_LABELS = {
    MODE_DEFAULT: "По умолчанию (Dear PyGui)",
    MODE_DARK: "Тёмная (современная)",
    MODE_LIGHT: "Светлая",
}

VALID_MODES = (MODE_DEFAULT, MODE_DARK, MODE_LIGHT)

# --- Палитры (RGBA) ----------------------------------------------------------
_PALETTES = {
    MODE_DARK: {
        "BG": (16, 20, 28, 255),
        "BG_CHILD": (20, 26, 36, 255),
        "BG_POPUP": (24, 30, 42, 255),
        "BG_INPUT": (32, 40, 56, 255),
        "BG_INPUT_HOVER": (42, 54, 74, 255),
        "BG_INPUT_ACTIVE": (48, 66, 92, 255),
        "BORDER": (62, 78, 102, 255),
        "BORDER_SOFT": (44, 56, 74, 255),
        "ACCENT": (64, 176, 214, 255),
        "ACCENT_HOVER": (96, 198, 230, 255),
        "ACCENT_ACTIVE": (36, 136, 172, 255),
        "ACCENT_SOFT": (24, 92, 118, 255),
        "TEXT": (232, 238, 246, 255),
        "MUTED": (154, 168, 188, 255),
        "DIM": (110, 124, 146, 255),
        "OK": (96, 204, 160, 255),
        "OK_BG": (28, 78, 66, 255),
        "WARN": (232, 184, 84, 255),
        "BAD": (232, 120, 112, 255),
        "WHITE": (248, 250, 252, 255),
        "HEADER": (22, 48, 66, 255),
        "TITLE": (14, 28, 40, 255),
        "TITLE_ON": (18, 56, 78, 255),
        "ROW": (20, 26, 36, 255),
        "ROW_ALT": (26, 34, 48, 255),
        "BTN_BG": (40, 52, 70, 255),
        "BTN_HOVER": (54, 72, 96, 255),
        "PRIMARY_BG": (18, 118, 152, 255),
        "PRIMARY_HOVER": (32, 154, 192, 255),
        "PRIMARY_ACTIVE": (14, 92, 122, 255),
        "PRIMARY_TEXT": (248, 250, 252, 255),
        "DONE_BG": (42, 58, 56, 255),
        "DONE_HOVER": (56, 76, 72, 255),
        "DONE_ACTIVE": (36, 50, 48, 255),
        "DONE_TEXT": (176, 204, 190, 255),
        "DANGER_BG": (154, 52, 52, 255),
        "DANGER_HOVER": (188, 68, 68, 255),
        "DANGER_ACTIVE": (126, 40, 40, 255),
        "DISPLAY_BG": (26, 36, 50, 255),
        "DISPLAY_HOVER": (30, 42, 58, 255),
        "SCROLL_GRAB": (70, 86, 110, 255),
        "SCROLL_HOVER": (92, 112, 140, 255),
        "TAB": (32, 44, 60, 255),
        "TAB_UNFOCUSED": (28, 36, 48, 255),
        "TAB_UNFOCUSED_ACT": (32, 52, 70, 255),
        "HEADER_HOVER": (36, 78, 104, 255),
        "SELECT_BG": (36, 110, 140, 160),
        "PLOT_BG": (18, 24, 34, 255),
        "PLOT_FRAME": (16, 20, 28, 255),
        "PLOT_GRID": (52, 66, 88, 130),
        "PLOT_LEGEND": (22, 28, 40, 230),
        "PSI_RGB": (255, 132, 108),
        "OTK_RGB": (96, 210, 150),
        "SAVED_RGB": (150, 206, 176),
    },
    MODE_LIGHT: {
        "BG": (242, 245, 250, 255),
        "BG_CHILD": (255, 255, 255, 255),
        "BG_POPUP": (255, 255, 255, 255),
        "BG_INPUT": (233, 238, 246, 255),
        "BG_INPUT_HOVER": (222, 230, 242, 255),
        "BG_INPUT_ACTIVE": (210, 222, 238, 255),
        "BORDER": (192, 204, 220, 255),
        "BORDER_SOFT": (216, 224, 236, 255),
        "ACCENT": (16, 120, 162, 255),
        "ACCENT_HOVER": (24, 142, 190, 255),
        "ACCENT_ACTIVE": (12, 96, 132, 255),
        "ACCENT_SOFT": (184, 220, 238, 255),
        "TEXT": (24, 32, 44, 255),
        "MUTED": (88, 102, 122, 255),
        "DIM": (136, 148, 166, 255),
        "OK": (22, 136, 82, 255),
        "OK_BG": (218, 244, 230, 255),
        "WARN": (176, 110, 10, 255),
        "BAD": (196, 52, 48, 255),
        "WHITE": (255, 255, 255, 255),
        "HEADER": (222, 232, 244, 255),
        "TITLE": (226, 233, 242, 255),
        "TITLE_ON": (204, 222, 240, 255),
        "ROW": (255, 255, 255, 255),
        "ROW_ALT": (244, 247, 252, 255),
        "BTN_BG": (226, 233, 243, 255),
        "BTN_HOVER": (208, 220, 236, 255),
        "PRIMARY_BG": (16, 120, 162, 255),
        "PRIMARY_HOVER": (24, 142, 190, 255),
        "PRIMARY_ACTIVE": (12, 96, 132, 255),
        "PRIMARY_TEXT": (255, 255, 255, 255),
        "DONE_BG": (214, 226, 222, 255),
        "DONE_HOVER": (196, 214, 208, 255),
        "DONE_ACTIVE": (182, 202, 196, 255),
        "DONE_TEXT": (44, 78, 70, 255),
        "DANGER_BG": (204, 64, 60, 255),
        "DANGER_HOVER": (222, 82, 78, 255),
        "DANGER_ACTIVE": (172, 48, 44, 255),
        "DISPLAY_BG": (247, 249, 252, 255),
        "DISPLAY_HOVER": (240, 244, 250, 255),
        "SCROLL_GRAB": (176, 188, 204, 255),
        "SCROLL_HOVER": (142, 158, 178, 255),
        "TAB": (226, 233, 242, 255),
        "TAB_UNFOCUSED": (236, 240, 246, 255),
        "TAB_UNFOCUSED_ACT": (210, 226, 240, 255),
        "HEADER_HOVER": (196, 218, 238, 255),
        "SELECT_BG": (150, 206, 232, 160),
        "PLOT_BG": (255, 255, 255, 255),
        "PLOT_FRAME": (242, 245, 250, 255),
        "PLOT_GRID": (196, 206, 220, 170),
        "PLOT_LEGEND": (250, 252, 255, 240),
        "PSI_RGB": (196, 62, 48),
        "OTK_RGB": (22, 136, 82),
        "SAVED_RGB": (28, 138, 92),
    },
    MODE_DEFAULT: {
        # Стандартная тёмная тема Dear PyGui (цвета подобраны под родной фон DPG)
        "BG": (37, 37, 38, 255),
        "BG_CHILD": (37, 37, 38, 255),
        "BG_POPUP": (37, 37, 38, 255),
        "BG_INPUT": (51, 51, 55, 255),
        "BG_INPUT_HOVER": (66, 66, 72, 255),
        "BG_INPUT_ACTIVE": (80, 80, 88, 255),
        "BORDER": (75, 75, 80, 255),
        "BORDER_SOFT": (60, 60, 65, 255),
        "ACCENT": (120, 190, 255, 255),
        "ACCENT_HOVER": (150, 210, 255, 255),
        "ACCENT_ACTIVE": (90, 160, 230, 255),
        "ACCENT_SOFT": (41, 74, 122, 255),
        "TEXT": (255, 255, 255, 255),
        "MUTED": (175, 175, 180, 255),
        "DIM": (128, 128, 128, 255),
        "OK": (110, 220, 145, 255),
        "OK_BG": (35, 85, 55, 255),
        "WARN": (245, 195, 85, 255),
        "BAD": (245, 110, 105, 255),
        "WHITE": (255, 255, 255, 255),
        "HEADER": (48, 48, 52, 255),
        "TITLE": (30, 30, 32, 255),
        "TITLE_ON": (41, 74, 122, 255),
        "ROW": (37, 37, 38, 255),
        "ROW_ALT": (45, 45, 48, 255),
        "BTN_BG": (51, 51, 55, 255),
        "BTN_HOVER": (66, 66, 72, 255),
        "PRIMARY_BG": (41, 105, 168, 255),
        "PRIMARY_HOVER": (56, 128, 198, 255),
        "PRIMARY_ACTIVE": (31, 86, 142, 255),
        "PRIMARY_TEXT": (255, 255, 255, 255),
        "DONE_BG": (62, 72, 66, 255),
        "DONE_HOVER": (76, 88, 80, 255),
        "DONE_ACTIVE": (52, 60, 56, 255),
        "DONE_TEXT": (185, 210, 190, 255),
        "DANGER_BG": (160, 48, 48, 255),
        "DANGER_HOVER": (195, 64, 64, 255),
        "DANGER_ACTIVE": (135, 38, 38, 255),
        "DISPLAY_BG": (45, 45, 49, 255),
        "DISPLAY_HOVER": (52, 52, 57, 255),
        "SCROLL_GRAB": (80, 80, 86, 255),
        "SCROLL_HOVER": (105, 105, 112, 255),
        "TAB": (48, 48, 52, 255),
        "TAB_UNFOCUSED": (38, 38, 40, 255),
        "TAB_UNFOCUSED_ACT": (45, 65, 92, 255),
        "HEADER_HOVER": (66, 108, 160, 255),
        "SELECT_BG": (66, 150, 250, 90),
        "PLOT_BG": (37, 37, 38, 255),
        "PLOT_FRAME": (37, 37, 38, 255),
        "PLOT_GRID": (80, 80, 90, 120),
        "PLOT_LEGEND": (30, 30, 32, 220),
        "PSI_RGB": (255, 132, 108),
        "OTK_RGB": (110, 220, 145),
        "SAVED_RGB": (150, 215, 175),
    },
}

_CURRENT_MODE = MODE_DEFAULT

# Активные константы уровня модуля (обновляются в apply_theme)
BG = _PALETTES[MODE_DEFAULT]["BG"]
BG_CHILD = _PALETTES[MODE_DEFAULT]["BG_CHILD"]
BG_POPUP = _PALETTES[MODE_DEFAULT]["BG_POPUP"]
BG_INPUT = _PALETTES[MODE_DEFAULT]["BG_INPUT"]
BG_INPUT_HOVER = _PALETTES[MODE_DEFAULT]["BG_INPUT_HOVER"]
BG_INPUT_ACTIVE = _PALETTES[MODE_DEFAULT]["BG_INPUT_ACTIVE"]
BORDER = _PALETTES[MODE_DEFAULT]["BORDER"]
BORDER_SOFT = _PALETTES[MODE_DEFAULT]["BORDER_SOFT"]
ACCENT = _PALETTES[MODE_DEFAULT]["ACCENT"]
ACCENT_HOVER = _PALETTES[MODE_DEFAULT]["ACCENT_HOVER"]
ACCENT_ACTIVE = _PALETTES[MODE_DEFAULT]["ACCENT_ACTIVE"]
ACCENT_SOFT = _PALETTES[MODE_DEFAULT]["ACCENT_SOFT"]
TEXT = _PALETTES[MODE_DEFAULT]["TEXT"]
MUTED = _PALETTES[MODE_DEFAULT]["MUTED"]
DIM = _PALETTES[MODE_DEFAULT]["DIM"]
OK = _PALETTES[MODE_DEFAULT]["OK"]
OK_BG = _PALETTES[MODE_DEFAULT]["OK_BG"]
WARN = _PALETTES[MODE_DEFAULT]["WARN"]
BAD = _PALETTES[MODE_DEFAULT]["BAD"]
WHITE = _PALETTES[MODE_DEFAULT]["WHITE"]
HEADER = _PALETTES[MODE_DEFAULT]["HEADER"]
TITLE = _PALETTES[MODE_DEFAULT]["TITLE"]
TITLE_ON = _PALETTES[MODE_DEFAULT]["TITLE_ON"]
ROW = _PALETTES[MODE_DEFAULT]["ROW"]
ROW_ALT = _PALETTES[MODE_DEFAULT]["ROW_ALT"]

ACCENT_RGB = ACCENT[:3]
MUTED_RGB = MUTED[:3]
DIM_RGB = DIM[:3]
OK_RGB = OK[:3]
WARN_RGB = WARN[:3]
BAD_RGB = BAD[:3]
TEXT_RGB = TEXT[:3]
HEADER_RGB = ACCENT_RGB
PSI_RGB = _PALETTES[MODE_DEFAULT]["PSI_RGB"]
OTK_RGB = _PALETTES[MODE_DEFAULT]["OTK_RGB"]
SAVED_RGB = _PALETTES[MODE_DEFAULT]["SAVED_RGB"]

# Обратная совместимость имён тегов
THEME = "tm_modern_theme"
PRIMARY_BTN = "tm_btn_primary"
PROGRESS = "tm_progress_theme"
DISPLAY = "tm_display_field"

_FONT = None
_FONT_BOLD = None
_THEMES_BUILT = False

# Реестры привязанных виджетов для живого переключения тем
_BOUND_WINDOWS: set = set()
_BOUND_PRIMARY: set = set()
_BOUND_USE: set = set()
_BOUND_NOT_USE: set = set()
_BOUND_DANGER: set = set()
_BOUND_PROGRESS: set = set()
_BOUND_DISPLAY: set = set()
_BOUND_RT_BTNS: dict = {}  # tag -> variant ('danger'|'info'|'purple'|'teal')
_BOUND_TEXTS: dict = {}    # tag -> role ('accent'|'muted'|'dim'|'ok'|'warn'|'bad'|'text'|'psi'|'otk'|'saved')
_BOUND_BOLDS: set = set()
_THEME_CALLBACKS: list = []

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


def _add_color(name, rgba, category=None):
    enum = getattr(dpg, name, None)
    if enum is None:
        return
    try:
        if category is not None:
            dpg.add_theme_color(enum, rgba, category=category)
        else:
            dpg.add_theme_color(enum, rgba)
    except Exception:
        pass


def _add_style(name, *values, category=None):
    enum = getattr(dpg, name, None)
    if enum is None:
        return
    try:
        if category is not None:
            dpg.add_theme_style(enum, *values, category=category)
        else:
            dpg.add_theme_style(enum, *values)
    except Exception:
        pass


def _load_fonts():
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


def _sync_module_globals(mode: str):
    global BG, BG_CHILD, BG_POPUP, BG_INPUT, BG_INPUT_HOVER, BG_INPUT_ACTIVE
    global BORDER, BORDER_SOFT, ACCENT, ACCENT_HOVER, ACCENT_ACTIVE, ACCENT_SOFT
    global TEXT, MUTED, DIM, OK, OK_BG, WARN, BAD, WHITE, HEADER, TITLE, TITLE_ON
    global ROW, ROW_ALT
    global ACCENT_RGB, MUTED_RGB, DIM_RGB, OK_RGB, WARN_RGB, BAD_RGB, TEXT_RGB, HEADER_RGB
    global PSI_RGB, OTK_RGB, SAVED_RGB

    p = _PALETTES[mode]
    BG = p["BG"]
    BG_CHILD = p["BG_CHILD"]
    BG_POPUP = p["BG_POPUP"]
    BG_INPUT = p["BG_INPUT"]
    BG_INPUT_HOVER = p["BG_INPUT_HOVER"]
    BG_INPUT_ACTIVE = p["BG_INPUT_ACTIVE"]
    BORDER = p["BORDER"]
    BORDER_SOFT = p["BORDER_SOFT"]
    ACCENT = p["ACCENT"]
    ACCENT_HOVER = p["ACCENT_HOVER"]
    ACCENT_ACTIVE = p["ACCENT_ACTIVE"]
    ACCENT_SOFT = p["ACCENT_SOFT"]
    TEXT = p["TEXT"]
    MUTED = p["MUTED"]
    DIM = p["DIM"]
    OK = p["OK"]
    OK_BG = p["OK_BG"]
    WARN = p["WARN"]
    BAD = p["BAD"]
    WHITE = p["WHITE"]
    HEADER = p["HEADER"]
    TITLE = p["TITLE"]
    TITLE_ON = p["TITLE_ON"]
    ROW = p["ROW"]
    ROW_ALT = p["ROW_ALT"]

    ACCENT_RGB = ACCENT[:3]
    MUTED_RGB = MUTED[:3]
    DIM_RGB = DIM[:3]
    OK_RGB = OK[:3]
    WARN_RGB = WARN[:3]
    BAD_RGB = BAD[:3]
    TEXT_RGB = TEXT[:3]
    HEADER_RGB = ACCENT_RGB
    PSI_RGB = p["PSI_RGB"]
    OTK_RGB = p["OTK_RGB"]
    SAVED_RGB = p["SAVED_RGB"]

    # Синхронизируем Temperature_Measure._theme, если уже импортирован
    import sys
    tm_mod = sys.modules.get("Temperature_Measure._theme")
    if tm_mod is not None and tm_mod is not sys.modules.get(__name__):
        for attr in (
            "BG", "BG_CHILD", "BG_POPUP", "BG_INPUT", "BG_INPUT_HOVER",
            "BG_INPUT_ACTIVE", "BORDER", "BORDER_SOFT", "ACCENT",
            "ACCENT_HOVER", "ACCENT_ACTIVE", "ACCENT_SOFT", "TEXT",
            "MUTED", "DIM", "OK", "OK_BG", "WARN", "BAD", "WHITE",
            "HEADER", "TITLE", "TITLE_ON", "ROW", "ROW_ALT",
            "ACCENT_RGB", "MUTED_RGB", "DIM_RGB", "OK_RGB", "WARN_RGB",
            "BAD_RGB", "TEXT_RGB", "HEADER_RGB", "PSI_RGB", "OTK_RGB", "SAVED_RGB",
        ):
            try:
                setattr(tm_mod, attr, globals()[attr])
            except Exception:
                pass


def _build_global_theme(tag: str, mode: str):
    if dpg.does_item_exist(tag):
        return
    p = _PALETTES[mode]
    plot_cat = getattr(dpg, "mvThemeCat_Plots", None)
    with dpg.theme(tag=tag):
        with dpg.theme_component(dpg.mvAll):
            _add_color("mvThemeCol_Text", p["TEXT"])
            _add_color("mvThemeCol_TextDisabled", p["DIM"])
            _add_color("mvThemeCol_WindowBg", p["BG"])
            _add_color("mvThemeCol_ChildBg", p["BG_CHILD"])
            _add_color("mvThemeCol_PopupBg", p["BG_POPUP"])
            _add_color("mvThemeCol_Border", p["BORDER"])
            _add_color("mvThemeCol_BorderShadow", (0, 0, 0, 0))
            _add_color("mvThemeCol_FrameBg", p["BG_INPUT"])
            _add_color("mvThemeCol_FrameBgHovered", p["BG_INPUT_HOVER"])
            _add_color("mvThemeCol_FrameBgActive", p["BG_INPUT_ACTIVE"])
            _add_color("mvThemeCol_TitleBg", p["TITLE"])
            _add_color("mvThemeCol_TitleBgActive", p["TITLE_ON"])
            _add_color("mvThemeCol_TitleBgCollapsed", p["TITLE"])
            _add_color("mvThemeCol_MenuBarBg", p["TITLE"])
            _add_color("mvThemeCol_ScrollbarBg", p["BG"])
            _add_color("mvThemeCol_ScrollbarGrab", p["SCROLL_GRAB"])
            _add_color("mvThemeCol_ScrollbarGrabHovered", p["SCROLL_HOVER"])
            _add_color("mvThemeCol_ScrollbarGrabActive", p["ACCENT"])
            _add_color("mvThemeCol_CheckMark", p["ACCENT"])
            _add_color("mvThemeCol_SliderGrab", p["ACCENT"])
            _add_color("mvThemeCol_SliderGrabActive", p["ACCENT_HOVER"])
            _add_color("mvThemeCol_Button", p["BTN_BG"])
            _add_color("mvThemeCol_ButtonHovered", p["BTN_HOVER"])
            _add_color("mvThemeCol_ButtonActive", p["ACCENT_SOFT"])
            _add_color("mvThemeCol_Header", p["HEADER"])
            _add_color("mvThemeCol_HeaderHovered", p["HEADER_HOVER"])
            _add_color("mvThemeCol_HeaderActive", p["ACCENT_SOFT"])
            _add_color("mvThemeCol_Separator", p["BORDER_SOFT"])
            _add_color("mvThemeCol_SeparatorHovered", p["ACCENT"])
            _add_color("mvThemeCol_SeparatorActive", p["ACCENT_HOVER"])
            _add_color("mvThemeCol_ResizeGrip", (p["BORDER"][0], p["BORDER"][1], p["BORDER"][2], 110))
            _add_color("mvThemeCol_ResizeGripHovered", p["ACCENT"])
            _add_color("mvThemeCol_ResizeGripActive", p["ACCENT_HOVER"])
            _add_color("mvThemeCol_Tab", p["TAB"])
            _add_color("mvThemeCol_TabHovered", p["ACCENT_SOFT"])
            _add_color("mvThemeCol_TabActive", p["ACCENT_SOFT"])
            _add_color("mvThemeCol_TabUnfocused", p["TAB_UNFOCUSED"])
            _add_color("mvThemeCol_TabUnfocusedActive", p["TAB_UNFOCUSED_ACT"])
            _add_color("mvThemeCol_TableHeaderBg", p["HEADER"])
            _add_color("mvThemeCol_TableBorderStrong", p["BORDER"])
            _add_color("mvThemeCol_TableBorderLight", p["BORDER_SOFT"])
            _add_color("mvThemeCol_TableRowBg", p["ROW"])
            _add_color("mvThemeCol_TableRowBgAlt", p["ROW_ALT"])
            _add_color("mvThemeCol_TextSelectedBg", p["SELECT_BG"])
            _add_color("mvThemeCol_PlotLines", p["ACCENT"])
            _add_color("mvThemeCol_PlotLinesHovered", p["ACCENT_HOVER"])
            _add_color("mvThemeCol_PlotHistogram", p["ACCENT"])
            _add_color("mvThemeCol_PlotHistogramHovered", p["ACCENT_HOVER"])
            _add_color("mvThemeCol_NavHighlight", p["ACCENT"])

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
            _add_style("mvStyleVar_FrameBorderSize", 1 if mode == MODE_LIGHT else 0)
            _add_style("mvStyleVar_IndentSpacing", 16)

        if plot_cat is not None:
            # category — параметр add_theme_color/add_theme_style, а НЕ theme_component:
            # dpg.theme_component() принимает только item_type (mvAll/конкретный тип),
            # передача category=plot_cat вызывала ошибку [1000] "category keyword does not exist".
            # Категория Plots указывается у каждого цвета отдельно.
            with dpg.theme_component(dpg.mvAll):
                _add_color("mvPlotCol_FrameBg", p["PLOT_FRAME"], category=plot_cat)
                _add_color("mvPlotCol_PlotBg", p["PLOT_BG"], category=plot_cat)
                _add_color("mvPlotCol_PlotBorder", p["BORDER"], category=plot_cat)
                _add_color("mvPlotCol_LegendBg", p["PLOT_LEGEND"], category=plot_cat)
                _add_color("mvPlotCol_LegendBorder", p["BORDER"], category=plot_cat)
                _add_color("mvPlotCol_LegendText", p["TEXT"], category=plot_cat)
                _add_color("mvPlotCol_TitleText", p["TEXT"], category=plot_cat)
                _add_color("mvPlotCol_InlayText", p["TEXT"], category=plot_cat)
                _add_color("mvPlotCol_AxisText", p["MUTED"], category=plot_cat)
                _add_color("mvPlotCol_AxisGrid", p["PLOT_GRID"], category=plot_cat)
                _add_color("mvPlotCol_AxisTick", p["BORDER"], category=plot_cat)
                _add_color("mvPlotCol_Selection", p["ACCENT_SOFT"], category=plot_cat)
                _add_color("mvPlotCol_Crosshairs", p["ACCENT"], category=plot_cat)


def _build_button_theme(tag: str, bg, hover, active, text, rounding=6, pad=(10, 5)):
    if dpg.does_item_exist(tag):
        return
    with dpg.theme(tag=tag):
        with dpg.theme_component(dpg.mvButton):
            dpg.add_theme_color(dpg.mvThemeCol_Button, bg)
            dpg.add_theme_color(dpg.mvThemeCol_ButtonHovered, hover)
            dpg.add_theme_color(dpg.mvThemeCol_ButtonActive, active)
            dpg.add_theme_color(dpg.mvThemeCol_Text, text)
            dpg.add_theme_color(dpg.mvThemeCol_Border, bg)
            _add_style("mvStyleVar_FrameRounding", rounding)
            _add_style("mvStyleVar_FramePadding", pad[0], pad[1])


def _build_progress_theme(tag: str, mode: str):
    if dpg.does_item_exist(tag):
        return
    p = _PALETTES[mode]
    with dpg.theme(tag=tag):
        with dpg.theme_component(dpg.mvProgressBar):
            _add_color("mvThemeCol_PlotHistogram", p["ACCENT"])
            _add_color("mvThemeCol_PlotHistogramHovered", p["ACCENT_HOVER"])
            _add_color("mvThemeCol_FrameBg", p["BG_INPUT"])
            _add_style("mvStyleVar_FrameRounding", 6)


def _build_display_theme(tag: str, mode: str):
    if dpg.does_item_exist(tag):
        return
    p = _PALETTES[mode]
    with dpg.theme(tag=tag):
        with dpg.theme_component(dpg.mvInputText):
            _add_color("mvThemeCol_FrameBg", p["DISPLAY_BG"])
            _add_color("mvThemeCol_FrameBgHovered", p["DISPLAY_HOVER"])
            _add_color("mvThemeCol_FrameBgActive", p["DISPLAY_HOVER"])
            _add_color("mvThemeCol_Border", p["BORDER_SOFT"])
            _add_style("mvStyleVar_FrameRounding", 6)
            _add_style("mvStyleVar_FrameBorderSize", 1)


def _rt_colors_for(mode: str, variant: str):
    is_light_m = (mode == MODE_LIGHT)
    if variant == "danger":
        return (
            (220, 72, 68, 255) if is_light_m else (210, 56, 56, 200),
            (236, 92, 88, 255) if is_light_m else (235, 72, 72, 230),
            (188, 52, 48, 255) if is_light_m else (175, 42, 42, 255),
            (255, 255, 255, 255),
        )
    if variant == "info":
        return (
            (58, 146, 212, 255) if is_light_m else (52, 128, 192, 180),
            (78, 166, 230, 255) if is_light_m else (72, 152, 218, 220),
            (42, 118, 178, 255) if is_light_m else (38, 106, 164, 255),
            (255, 255, 255, 255),
        )
    if variant == "purple":
        return (
            (136, 98, 206, 255) if is_light_m else (138, 96, 198, 180),
            (156, 118, 222, 255) if is_light_m else (160, 118, 220, 220),
            (112, 78, 178, 255) if is_light_m else (112, 74, 170, 255),
            (255, 255, 255, 255),
        )
    # teal
    return (
        (24, 150, 132, 255) if is_light_m else (36, 142, 130, 190),
        (36, 172, 152, 255) if is_light_m else (48, 168, 154, 225),
        (18, 122, 108, 255) if is_light_m else (26, 116, 106, 255),
        (255, 255, 255, 255),
    )


def _mode_theme_tag(prefix: str, mode: str) -> str:
    return f"ui_{prefix}_{mode}"


def _sync_legacy_themes(mode: str):
    """Создаёт/обновляет legacy-теги ('Use_button_theme', 'Not_Use_button_theme', ...)."""
    p = _PALETTES[mode]
    for tag in (
        "Use_button_theme", "Not_Use_button_theme",
        "tm_btn_primary", "tm_progress_theme", "tm_display_field",
        "tm_modern_theme", "progress_bar_theme", "progress_bar_theme_comp",
        "Use_button_theme_rt", "Use_button_theme_rt_comp",
        "Use_button_theme_rt_1", "Use_button_theme_rt_1_comp",
        "Use_button_theme_rt_2", "Use_button_theme_rt_2_comp",
        "Use_button_theme_rt_3", "Use_button_theme_rt_3_comp",
        "Use_button_theme_rt_regime", "Use_button_theme_rt_regime_comp",
        "Use_button_theme_rt_regime_1", "Use_button_theme_rt_regime_1_comp",
        "Use_button_theme_green_regime_1", "Use_button_theme_green_regime_1_comp",
        "rt_button_theme_rt_regime", "rt_button_theme_rt_regime_comp",
        "rt_port_combo_green", "rt_port_combo_green_comp",
        "rt_port_combo_red", "rt_port_combo_red_comp",
    ):
        if dpg.does_item_exist(tag):
            try:
                dpg.delete_item(tag)
            except Exception:
                pass

    _build_global_theme("tm_modern_theme", mode)
    _build_button_theme(
        "tm_btn_primary", p["PRIMARY_BG"], p["PRIMARY_HOVER"],
        p["PRIMARY_ACTIVE"], p["PRIMARY_TEXT"],
    )
    _build_button_theme(
        "Use_button_theme", p["PRIMARY_BG"], p["PRIMARY_HOVER"],
        p["PRIMARY_ACTIVE"], p["PRIMARY_TEXT"],
    )
    _build_button_theme(
        "Not_Use_button_theme", p["DONE_BG"], p["DONE_HOVER"],
        p["DONE_ACTIVE"], p["DONE_TEXT"],
    )
    _build_progress_theme("tm_progress_theme", mode)
    _build_display_theme("tm_display_field", mode)

    with dpg.theme(tag="progress_bar_theme"):
        with dpg.theme_component(dpg.mvProgressBar, tag="progress_bar_theme_comp"):
            dpg.add_theme_color(dpg.mvThemeCol_PlotHistogram, p["OK"])
            # mvPlotStyleVar_* обязан идти с категорией Plots, иначе он молча
            # проталкивается в стек ImGui-стилей с чужим enum-значением.
            _add_style(
                "mvPlotStyleVar_PlotPadding", 0, 0,
                category=getattr(dpg, "mvThemeCat_Plots", None),
            )

    rt_map = {
        "Use_button_theme_rt": "danger",
        "Use_button_theme_rt_1": "info",
        "Use_button_theme_rt_2": "purple",
        "Use_button_theme_rt_3": "teal",
        "Use_button_theme_rt_regime": "danger",
        "Use_button_theme_rt_regime_1": "info",
        "Use_button_theme_green_regime_1": "teal",
        "rt_button_theme_rt_regime": "danger",
    }
    for tag, variant in rt_map.items():
        bg, hv, ac, tx = _rt_colors_for(mode, variant)
        with dpg.theme(tag=tag):
            with dpg.theme_component(dpg.mvButton, tag=f"{tag}_comp"):
                dpg.add_theme_color(dpg.mvThemeCol_Button, bg)
                dpg.add_theme_color(dpg.mvThemeCol_ButtonHovered, hv)
                dpg.add_theme_color(dpg.mvThemeCol_ButtonActive, ac)
                dpg.add_theme_color(dpg.mvThemeCol_Text, tx)
                _add_style("mvStyleVar_FrameRounding", 10 if mode != MODE_DEFAULT else 20)

    for ctag, col_key in (("rt_port_combo_green", "OK"), ("rt_port_combo_red", "BAD")):
        with dpg.theme(tag=ctag):
            with dpg.theme_component(dpg.mvCombo, tag=f"{ctag}_comp"):
                dpg.add_theme_color(dpg.mvThemeCol_Text, p[col_key])


def ensure():
    """Создать неизменяемые темы всех режимов один раз за сессию."""
    global _THEMES_BUILT
    _load_fonts()
    if not _THEMES_BUILT or not dpg.does_item_exist("ui_global_dark"):
        _build_global_theme("ui_global_dark", MODE_DARK)
        _build_global_theme("ui_global_light", MODE_LIGHT)

        for mode in VALID_MODES:
            p = _PALETTES[mode]
            _build_button_theme(
                _mode_theme_tag("btn_primary", mode),
                p["PRIMARY_BG"], p["PRIMARY_HOVER"], p["PRIMARY_ACTIVE"], p["PRIMARY_TEXT"],
            )
            _build_button_theme(
                _mode_theme_tag("btn_use", mode),
                p["PRIMARY_BG"], p["PRIMARY_HOVER"], p["PRIMARY_ACTIVE"], p["PRIMARY_TEXT"],
            )
            _build_button_theme(
                _mode_theme_tag("btn_done", mode),
                p["DONE_BG"], p["DONE_HOVER"], p["DONE_ACTIVE"], p["DONE_TEXT"],
            )
            _build_button_theme(
                _mode_theme_tag("btn_danger", mode),
                p["DANGER_BG"], p["DANGER_HOVER"], p["DANGER_ACTIVE"], p["WHITE"],
            )
            _build_progress_theme(_mode_theme_tag("progress", mode), mode)
            _build_display_theme(_mode_theme_tag("display", mode), mode)
            for variant in ("danger", "info", "purple", "teal"):
                bg, hv, ac, tx = _rt_colors_for(mode, variant)
                _build_button_theme(
                    _mode_theme_tag(f"rt_{variant}", mode),
                    bg, hv, ac, tx,
                    rounding=10 if mode != MODE_DEFAULT else 20,
                    pad=(8, 4),
                )

        _sync_legacy_themes(_CURRENT_MODE)
        _THEMES_BUILT = True


def current_mode() -> str:
    return _CURRENT_MODE


def is_light() -> bool:
    return _CURRENT_MODE == MODE_LIGHT


def is_default() -> bool:
    return _CURRENT_MODE == MODE_DEFAULT


def color_for(role: str):
    mapping = {
        "accent": ACCENT_RGB,
        "header": ACCENT_RGB,
        "info": ACCENT_RGB,
        "muted": MUTED_RGB,
        "dim": DIM_RGB,
        "ok": OK_RGB,
        "warn": WARN_RGB,
        "bad": BAD_RGB,
        "text": TEXT_RGB,
        "psi": PSI_RGB,
        "otk": OTK_RGB,
        "saved": SAVED_RGB,
    }
    return mapping.get(role, TEXT_RGB)


def _prune_set(s: set):
    dead = [t for t in s if not dpg.does_item_exist(t)]
    for t in dead:
        s.discard(t)


def _apply_live_bindings(mode: str):
    # 1. Глобальная тема DPG
    try:
        if mode == MODE_DARK:
            dpg.bind_theme("ui_global_dark")
        elif mode == MODE_LIGHT:
            dpg.bind_theme("ui_global_light")
        else:
            dpg.bind_theme(0)
    except Exception:
        pass

    # 2. Окна (шрифт + сброс локальной перезаписи темы окна)
    _prune_set(_BOUND_WINDOWS)
    target_font = _FONT if (_FONT and mode != MODE_DEFAULT) else 0
    for tag in list(_BOUND_WINDOWS):
        try:
            dpg.bind_item_theme(tag, 0)
            dpg.bind_item_font(tag, target_font)
        except Exception:
            pass

    # 3. Жирные заголовки
    _prune_set(_BOUND_BOLDS)
    bold_font = _FONT_BOLD if (_FONT_BOLD and mode != MODE_DEFAULT) else 0
    for tag in list(_BOUND_BOLDS):
        try:
            dpg.bind_item_font(tag, bold_font)
        except Exception:
            pass

    # 4. Специализированные виджеты
    rebind_pairs = (
        (_BOUND_PRIMARY, _mode_theme_tag("btn_primary", mode)),
        (_BOUND_USE, _mode_theme_tag("btn_use", mode)),
        (_BOUND_NOT_USE, _mode_theme_tag("btn_done", mode)),
        (_BOUND_DANGER, _mode_theme_tag("btn_danger", mode)),
        (_BOUND_PROGRESS, _mode_theme_tag("progress", mode)),
        (_BOUND_DISPLAY, _mode_theme_tag("display", mode)),
    )
    for item_set, theme_tag in rebind_pairs:
        _prune_set(item_set)
        for tag in list(item_set):
            try:
                dpg.bind_item_theme(tag, theme_tag)
            except Exception:
                pass

    # 5. RT-кнопки
    for tag in list(_BOUND_RT_BTNS):
        if not dpg.does_item_exist(tag):
            _BOUND_RT_BTNS.pop(tag, None)
            continue
        variant = _BOUND_RT_BTNS[tag]
        try:
            dpg.bind_item_theme(tag, _mode_theme_tag(f"rt_{variant}", mode))
        except Exception:
            pass

    # 6. Тексты с семантическими ролями
    for tag in list(_BOUND_TEXTS):
        if not dpg.does_item_exist(tag):
            _BOUND_TEXTS.pop(tag, None)
            continue
        role = _BOUND_TEXTS[tag]
        try:
            dpg.configure_item(tag, color=color_for(role))
        except Exception:
            pass


def apply_theme(mode: str, save: bool = False):
    """Переключить тему ('default' | 'dark' | 'light') на лету."""
    global _CURRENT_MODE
    if mode not in VALID_MODES:
        mode = MODE_DEFAULT
    _CURRENT_MODE = mode
    _sync_module_globals(mode)
    ensure()
    _sync_legacy_themes(mode)
    _apply_live_bindings(mode)

    if save:
        try:
            from Options import set_ui_theme
            set_ui_theme(mode)
        except Exception:
            pass

    for cb in list(_THEME_CALLBACKS):
        try:
            cb(mode)
        except Exception:
            pass


def register_theme_callback(cb):
    if callable(cb) and cb not in _THEME_CALLBACKS:
        _THEME_CALLBACKS.append(cb)


# =============================================================================
# Хелперы привязки и построения UI (единый стиль модулей)
# =============================================================================
def bind(tag):
    """Привязать к окну текущую тему и шрифт."""
    if not tag or not dpg.does_item_exist(tag):
        return
    ensure()
    _BOUND_WINDOWS.add(tag)
    try:
        dpg.bind_item_theme(tag, 0)
    except Exception:
        pass
    target_font = _FONT if (_FONT and _CURRENT_MODE != MODE_DEFAULT) else 0
    try:
        dpg.bind_item_font(tag, target_font)
    except Exception:
        pass


def bind_font_bold(tag):
    if not tag or not dpg.does_item_exist(tag):
        return
    ensure()
    _BOUND_BOLDS.add(tag)
    if _FONT_BOLD and _CURRENT_MODE != MODE_DEFAULT:
        try:
            dpg.bind_item_font(tag, _FONT_BOLD)
        except Exception:
            pass


def bind_primary(tag):
    if not tag or not dpg.does_item_exist(tag):
        return
    ensure()
    _BOUND_PRIMARY.add(tag)
    try:
        dpg.bind_item_theme(tag, _mode_theme_tag("btn_primary", _CURRENT_MODE))
    except Exception:
        pass


def bind_use(tag):
    if not tag or not dpg.does_item_exist(tag):
        return
    ensure()
    _BOUND_NOT_USE.discard(tag)
    _BOUND_USE.add(tag)
    try:
        dpg.bind_item_theme(tag, _mode_theme_tag("btn_use", _CURRENT_MODE))
    except Exception:
        pass


def bind_not_use(tag):
    if not tag or not dpg.does_item_exist(tag):
        return
    ensure()
    _BOUND_USE.discard(tag)
    _BOUND_NOT_USE.add(tag)
    try:
        dpg.bind_item_theme(tag, _mode_theme_tag("btn_done", _CURRENT_MODE))
    except Exception:
        pass


def bind_danger(tag):
    if not tag or not dpg.does_item_exist(tag):
        return
    ensure()
    _BOUND_DANGER.add(tag)
    try:
        dpg.bind_item_theme(tag, _mode_theme_tag("btn_danger", _CURRENT_MODE))
    except Exception:
        pass


def bind_progress(tag):
    if not tag or not dpg.does_item_exist(tag):
        return
    ensure()
    _BOUND_PROGRESS.add(tag)
    try:
        dpg.bind_item_theme(tag, _mode_theme_tag("progress", _CURRENT_MODE))
    except Exception:
        pass


def bind_display(tag):
    if not tag or not dpg.does_item_exist(tag):
        return
    ensure()
    _BOUND_DISPLAY.add(tag)
    try:
        dpg.bind_item_theme(tag, _mode_theme_tag("display", _CURRENT_MODE))
    except Exception:
        pass


def bind_rt_button(tag, variant: str = "info"):
    if not tag or not dpg.does_item_exist(tag):
        return
    ensure()
    _BOUND_RT_BTNS[tag] = variant
    try:
        dpg.bind_item_theme(tag, _mode_theme_tag(f"rt_{variant}", _CURRENT_MODE))
    except Exception:
        pass


def register_text(tag, role: str = "text"):
    if tag and dpg.does_item_exist(tag):
        _BOUND_TEXTS[tag] = role
    return tag


def text(content: str, role: str = "text", **kwargs):
    """Добавить текст с семантической ролью, обновляющейся при смене темы."""
    kwargs.setdefault("color", color_for(role))
    item = dpg.add_text(content, **kwargs)
    _BOUND_TEXTS[item] = role
    return item


def section(title: str, parent=None):
    """Заголовок блока: акцент + жирный шрифт + разделитель."""
    ensure()
    sp_kw = {"height": 2}
    tx_kw = {"color": ACCENT_RGB}
    sep_kw = {}
    if parent is not None:
        sp_kw["parent"] = parent
        tx_kw["parent"] = parent
        sep_kw["parent"] = parent
    dpg.add_spacer(**sp_kw)
    text_id = dpg.add_text(title, **tx_kw)
    _BOUND_TEXTS[text_id] = "accent"
    bind_font_bold(text_id)
    dpg.add_separator(**sep_kw)
    return text_id


def hint(text_str: str, wrap: int = 0, parent=None, tag=None):
    """Приглушённая подсказка."""
    kw = {"color": MUTED_RGB, "wrap": wrap}
    if parent is not None:
        kw["parent"] = parent
    if tag is not None:
        kw["tag"] = tag
    item = dpg.add_text(text_str, **kw)
    _BOUND_TEXTS[item] = "muted"
    return item


def field(caption: str, tag: str, width: int, **kwargs):
    """Подпись над полем. Тег поля не меняется."""
    with dpg.group():
        cap_id = dpg.add_text(caption, color=MUTED_RGB)
        _BOUND_TEXTS[cap_id] = "muted"
        dpg.add_input_text(tag=tag, width=width, **kwargs)
