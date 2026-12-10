"""Графический интерфейс DearPyGui модуля Комплектация Спектр.

Реализует адаптивную полноэкранную компоновку и все формы MeasureJ2 (Opr.Spektr):
  - Главное окно: слева таблица МСК с контекстным меню ПКМ, справа индикатор и
    вкладки комплекта БР-1..БР-4, внизу компактный структурированный журнал.
  - Просмотр/редактирование данных ПСИ МСК (ViewDataFrame)
  - Список частот фильтра (FreqViewFrame)
  - Добавление МСК из замеров (addMskFrame)
  - Загрузка сохранённого комплекта (LoadSpektrKomplektForm)
  - Архив списанных МСК из MySQL Spektr_MSK_Archive (View_Msk_Archive)
  - Настройки границ отбраковки (SpektrOptionsFrame)
"""

from __future__ import annotations

import sys
import queue
import threading
import time
import traceback
from datetime import datetime, timedelta
from typing import Any

import dearpygui.dearpygui as dpg

from theme_settings import ui_theme
from Spektr_Komplekt.constants import (
    COLOR_PAIR_MISSING,
    COLOR_PAIR_OK,
    COLOR_PAIR_WARN,
    COLOR_SLOT_UNUSED,
    FILTR_FREQ_VISIBLE_THRESHOLD,
    WINDOW_ADD_MSK_TAG,
    WINDOW_ARCHIVE_TAG,
    WINDOW_FREQ_TAG,
    WINDOW_KOMPLEKT_TAG,
    WINDOW_LOAD_TAG,
    WINDOW_MAIN_TAG,
    WINDOW_OPTIONS_TAG,
    WINDOW_VIEW_DATA_TAG,
)


def _sp_col(role: str):
    return ui_theme.color_for(role)
from Spektr_Komplekt.excel_export import (
    export_komplekt_to_excel,
    export_komplekt_to_pdf,
    export_psi_table_csv,
)
from Spektr_Komplekt.komplekt import SpektrKomplekt, resonator_key
from Spektr_Komplekt.models import MskAddLookupResult, PsiNumbers, SpektrBorders
from Spektr_Komplekt.repository import SpektrRepository, _fmt_nominal_value

MENU_OFFSET = 30
MARGIN = 8
BOTTOM_LOG_HEIGHT = 135

_CHAR_REPLACEMENTS = str.maketrans({
    "«": '"',
    "»": '"',
    "—": "-",
    "–": "-",
    "→": "->",
    "•": "*",
    "·": "|",
    "…": "...",
    "Δ": "d",
})


def _clean_text(value: Any) -> str:
    """Убирает спецсимволы, которые шрифт DashBoard_New отображает как '?'."""
    txt = str(value or "")
    txt = txt.replace("№", "No.")
    return txt.translate(_CHAR_REPLACEMENTS)


def _screen_size() -> tuple[int, int]:
    try:
        from Temperature_Measure import _layout
        return _layout.screen_size()
    except Exception:
        pass
    try:
        w = dpg.get_viewport_client_width()
        h = dpg.get_viewport_client_height()
        if w > 200 and h > 200:
            return int(w), int(h)
    except Exception:
        pass
    return 1440, 900


def _dialog_rect(
    fraction_w: float = 0.65,
    fraction_h: float = 0.68,
    min_w: int = 480,
    min_h: int = 360,
    max_w: int = 1400,
    max_h: int = 960,
) -> tuple[tuple[int, int], tuple[int, int]]:
    sw, sh = _screen_size()
    w = max(min_w, min(max_w, int(sw * fraction_w)))
    h = max(min_h, min(max_h, int(sh * fraction_h)))
    w = min(w, max(320, sw - 24))
    h = min(h, max(240, sh - MENU_OFFSET - 24))
    x = max(10, (sw - w) // 2)
    y = max(MENU_OFFSET + 6, (sh - h) // 2)
    return (x, y), (w, h)


def _register_window(tag: str, label: str, factory: Any) -> None:
    try:
        from window_manager import register, rebuild_menu
        register(tag, _clean_text(label), factory)
        rebuild_menu()
    except Exception:
        pass


class SpektrModuleController:
    """Контроллер состояния и адаптивного UI модуля Комплектация Спектр."""

    def __init__(self) -> None:
        self.repo = SpektrRepository()
        self.komplekt: SpektrKomplekt | None = None
        self.msk_items: list[dict[str, Any]] = []
        self.nom_list: list[str] = []
        self.search_matches: list[int] = []
        self.search_idx: int = -1
        self.selected_msk_idx: int = -1

        # Пагинация списка МСК: тысячи строк виджетов DPG замедляют весь интерфейс,
        # поэтому в таблице держим одну страницу, данные — целиком в msk_items
        self._msk_page: int = 0
        self._msk_page_size: int = 300
        self._last_highlight_idx: int = -1

        # Сессионная блокировка уже собранных резонаторов: {(Measure_ID_or_MSK, N)}
        self.reserved_keys: set[tuple[str, str]] = set()
        self._is_matching: bool = False
        self._komplekt_creating: bool = False
        self._resize_hooked: bool = False
        self._main_loop_registered: bool = False
        self._msk_ui_lock = threading.Lock()
        self._msk_render_scheduled: bool = False
        self._ui_queue: queue.Queue = queue.Queue()
        self._ui_pump_hooked: bool = False
        self._main_thread_id: int | None = None

        # Компактный буфер структурированного журнала
        self._log_entries: list[tuple[str, str]] = []  # (level, formatted_line)
        self._log_filter: str = "Все"

        # Состояние окна ViewDataFrame
        self.view_msk: str = ""
        self.view_rows: list[dict[str, Any]] = []
        self.view_show_all: bool = False
        self.view_dirty: bool = False
        self.view_loading: bool = False

        # Состояние окна addMskFrame
        self.add_lookup: MskAddLookupResult | None = None

        # Состояние отображения БР-1..БР-4 (встроенная панель и отдельное окно)
        self.komplekt_view_mode: str = "Cn"  # "Cn" или "MSK"

        # Состояние окна LoadSpektrKomplektForm
        self.saved_komplekts: list[dict[str, Any]] = []
        self.selected_saved_id: str = ""

        # Состояние окна списка частот (FreqViewFrame)
        self._freq_label_map: dict[str, str] = {}

        # Состояние окна View_Msk_Archive
        self.archive_rows: list[dict[str, str]] = []
        self.selected_archive_msk: str = ""

    # ------------------------------------------------------------------
    # Структурированное компактное логирование
    # ------------------------------------------------------------------

    def append_log(self, text: str, level: str = "INFO") -> None:
        lvl = level.upper()
        if lvl not in ("INFO", "OK", "WARN", "ERR"):
            lvl = "INFO"
        ts = datetime.now().strftime("%H:%M:%S")
        clean_msg = _clean_text(text)
        line = f"[{ts}] [{lvl}] {clean_msg}"
        print(f"[Spektr_Komplekt] {line}")

        self._log_entries.append((lvl, line))
        if len(self._log_entries) > 250:
            self._log_entries = self._log_entries[-250:]

        self._render_log_view(latest_line=line, latest_lvl=lvl)

    def _render_log_view(self, latest_line: str | None = None, latest_lvl: str = "INFO") -> None:
        if latest_line is not None and dpg.does_item_exist("sp_log_last"):
            color = _sp_col("header")
            if latest_lvl == "OK":
                color = _sp_col("ok")
            elif latest_lvl == "WARN":
                color = _sp_col("warn")
            elif latest_lvl == "ERR":
                color = _sp_col("bad")
            dpg.set_value("sp_log_last", latest_line)
            dpg.configure_item("sp_log_last", color=color)

        if not dpg.does_item_exist("sp_log_text"):
            return
        if self._log_filter == "Важные":
            visible = [ln for lv, ln in self._log_entries if lv in ("OK", "WARN", "ERR")]
        else:
            visible = [ln for _, ln in self._log_entries]
        dpg.set_value("sp_log_text", "\n".join(visible[-80:]))

    def _on_clear_log(self, sender=None, app_data=None, user_data=None) -> None:
        self._log_entries.clear()
        if dpg.does_item_exist("sp_log_text"):
            dpg.set_value("sp_log_text", "")
        if dpg.does_item_exist("sp_log_last"):
            dpg.set_value("sp_log_last", "Журнал очищен")
            dpg.configure_item("sp_log_last", color=_sp_col("muted"))

    def _on_log_filter_changed(self, sender=None, app_data=None) -> None:
        self._log_filter = str(app_data or "Все")
        self._render_log_view()

    # ------------------------------------------------------------------
    # Адаптивная раскладка окна от размера экрана и resize-событий
    # ------------------------------------------------------------------

    def _compute_layout_dims(self) -> dict[str, Any]:
        sw, sh = _screen_size()
        top = MENU_OFFSET + MARGIN
        win_w = max(920, sw - MARGIN * 2)
        win_h = max(620, sh - top - MARGIN)
        # Верхние 2 панели ~88px + разделители + нижняя полоса лога BOTTOM_LOG_HEIGHT
        body_h = max(320, win_h - 110 - BOTTOM_LOG_HEIGHT)
        left_w = max(360, min(560, int(win_w * 0.36)))
        return {
            "pos": (MARGIN, top),
            "win_w": win_w,
            "win_h": win_h,
            "body_h": body_h,
            "left_w": left_w,
            "log_h": BOTTOM_LOG_HEIGHT,
        }

    def _apply_main_layout(self) -> None:
        # Сливаем отложенные UI-задачи (созданные worker-потоками)
        try:
            self._drain_ui_queue()
        except Exception:
            pass
        if not dpg.does_item_exist(WINDOW_MAIN_TAG):
            return
        ui_theme.ensure()
        dims = self._compute_layout_dims()
        try:
            dpg.configure_item(
                WINDOW_MAIN_TAG,
                pos=list(dims["pos"]),
                width=dims["win_w"],
                height=dims["win_h"],
            )
            if dpg.does_item_exist("sp_msk_panel"):
                dpg.configure_item("sp_msk_panel", width=dims["left_w"], height=dims["body_h"])
            if dpg.does_item_exist("sp_komplekt_panel"):
                dpg.configure_item("sp_komplekt_panel", width=-1, height=dims["body_h"])
            if dpg.does_item_exist("sp_log_panel"):
                dpg.configure_item("sp_log_panel", width=-1, height=dims["log_h"])
        except Exception:
            pass

    def _ensure_resize_hook(self) -> None:
        if self._resize_hooked:
            return
        try:
            main_mod = sys.modules.get("main") or sys.modules.get("__main__")
            prev = getattr(main_mod, "_on_viewport_resize", None) if main_mod else None

            def _combined(sender=None, app_data=None) -> None:
                if callable(prev):
                    try:
                        prev(sender, app_data)
                    except Exception:
                        pass
                self._apply_main_layout()

            dpg.set_viewport_resize_callback(_combined)
            self._resize_hooked = True
        except Exception:
            pass

    def _on_main_window_closed(self, sender=None, app_data=None, user_data=None) -> None:
        """Сбрасывает блокировку собранных резонаторов при закрытии модуля."""
        count = len(self.reserved_keys)
        self.reserved_keys.clear()
        self.komplekt = None
        if count > 0:
            print(f"[Spektr_Komplekt] Модуль закрыт, снята бронь с {count} резонаторов")

    def _cleanup_main_window_items(self) -> None:
        """Удаляет главное окно и связанные теги после сбоя создания UI."""
        tags = [
            WINDOW_MAIN_TAG,
            "sp_msk_context_popup",
            "sp_msk_panel",
            "sp_msk_table_host",
            "sp_komplekt_panel",
            "sp_log_panel",
            "sp_main_br_tabs",
            "sp_type_cmb",
            "sp_komplekt_type_lbl",
            "sp_edt_id",
            "sp_edt_serial",
            "sp_chk_blank",
            "sp_edt_search",
            "sp_btn_search_prev",
            "sp_btn_search_next",
            "sp_cnt_msk",
            "sp_cnt_res",
            "sp_cnt_nom",
            "sp_cnt_reserved",
            "sp_lbl_nom_code",
            "sp_btn_work",
            "sp_btn_work_empty",
            "sp_btn_clear_lock",
            "sp_ind_status",
            "sp_ind_ok",
            "sp_ind_warn",
            "sp_ind_err",
            "sp_ind_unused",
            "sp_kmpl_progress",
            "sp_kmpl_mode_btn",
            "sp_log_filter_cmb",
            "sp_log_last",
            "sp_log_text",
        ]
        for br_idx in range(1, 5):
            tags.append(f"sp_main_br_container_{br_idx}")
        # Сначала дочерние, затем корень
        for tag in reversed(tags):
            if dpg.does_item_exist(tag):
                try:
                    dpg.delete_item(tag)
                except Exception:
                    pass
        # Сброс возможного «залипшего» container stack после SystemError
        for _ in range(16):
            try:
                dpg.pop_container_stack()
            except Exception:
                break

    def _ensure_msk_context_popup(self) -> None:
        """Создаёт контекстное меню МСК вне вложенных child_window (безопасно для container stack)."""
        if dpg.does_item_exist("sp_msk_context_popup"):
            return
        with dpg.window(
            popup=True,
            show=False,
            tag="sp_msk_context_popup",
            autosize=True,
        ):
            dpg.add_menu_item(label="Открыть данные ПСИ", callback=self._on_open_selected_msk)
            dpg.add_menu_item(label="Добавить МСК", callback=self.open_add_msk_window)
            dpg.add_menu_item(label="Удалить выбранную МСК", callback=self._on_delete_selected_msk)
            dpg.add_separator()
            dpg.add_menu_item(
                label="Обновить список МСК",
                callback=lambda: self.refresh_msk_list(test_rq=False),
            )
            dpg.add_menu_item(
                label="Очистить пустые и проверить RQ",
                callback=lambda: self.refresh_msk_list(test_rq=True),
            )
        ui_theme.bind("sp_msk_context_popup")
        # ПКМ по области таблицы МСК
        if dpg.does_item_exist("sp_msk_table_host"):
            if not dpg.does_item_exist("sp_msk_host_handlers"):
                with dpg.item_handler_registry(tag="sp_msk_host_handlers"):
                    dpg.add_item_clicked_handler(
                        button=dpg.mvMouseButton_Right,
                        callback=self._on_msk_host_right_click,
                    )
            try:
                dpg.bind_item_handler_registry("sp_msk_table_host", "sp_msk_host_handlers")
            except Exception:
                pass

    def _on_msk_host_right_click(self, sender=None, app_data=None, user_data=None) -> None:
        """Показывает контекстное меню при ПКМ по области списка МСК."""
        if dpg.does_item_exist("sp_msk_context_popup"):
            try:
                dpg.configure_item("sp_msk_context_popup", show=True)
            except Exception:
                pass

    # ------------------------------------------------------------------
    # Главное адаптивное окно (SelectMSKForm + встроенный KomplektFrame)
    # ------------------------------------------------------------------

    def open_main_window(self) -> None:
        # Сброс залипшего состояния кнопок подбора
        self._main_thread_id = threading.get_ident()
        self._is_matching = False
        self._register_with_main_loop()
        self._ensure_ui_pump()
        if dpg.does_item_exist(WINDOW_MAIN_TAG):
            dpg.configure_item(WINDOW_MAIN_TAG, show=True)
            self._apply_main_layout()
            for btn_tag in ("sp_btn_work", "sp_btn_work_empty"):
                if dpg.does_item_exist(btn_tag):
                    try:
                        dpg.configure_item(btn_tag, enabled=True)
                    except Exception:
                        pass
            try:
                dpg.focus_item(WINDOW_MAIN_TAG)
            except Exception:
                pass
            _register_window(WINDOW_MAIN_TAG, "Комплектация Спектр", create_spektr_komplekt_window)
            return

        dims = self._compute_layout_dims()

        # На случай предыдущего частично созданного UI (теги без главного окна)
        if (not dpg.does_item_exist(WINDOW_MAIN_TAG)) and dpg.does_item_exist("sp_type_cmb"):
            self._cleanup_main_window_items()

        # Общий реестр обработчиков для строк таблицы МСК (правый клик + двойной клик)
        if not dpg.does_item_exist("sp_msk_row_handlers"):
            with dpg.item_handler_registry(tag="sp_msk_row_handlers"):
                dpg.add_item_clicked_handler(
                    button=dpg.mvMouseButton_Right,
                    callback=self._on_msk_row_right_click,
                )
                dpg.add_item_double_clicked_handler(
                    button=dpg.mvMouseButton_Left,
                    callback=self._on_msk_row_double_click,
                )

        try:
            with dpg.window(
                label="Комплектация фильтров Спектр",
                tag=WINDOW_MAIN_TAG,
                width=dims["win_w"],
                height=dims["win_h"],
                pos=list(dims["pos"]),
                no_collapse=True,
                on_close=self._on_main_window_closed,
            ):
                # Строка 1: параметры комплекта (достаточные ширины, без обрезания)
                with dpg.group(horizontal=True):
                    dpg.add_text("Тип фильтра:")
                    dpg.add_combo(
                        items=["Все"],
                        default_value="Все",
                        tag="sp_type_cmb",
                        width=95,
                        callback=self._on_type_changed,
                    )
                    dpg.add_button(label="Новый / Сброс", width=130, callback=lambda s, a, u=None: self._on_new_komplekt())
                    dpg.add_spacer(width=8)
                    dpg.add_text("Тип:")
                    ui_theme.text("--", role="header", tag="sp_komplekt_type_lbl")
                    dpg.add_spacer(width=8)
                    dpg.add_text("ID:")
                    dpg.add_input_text(tag="sp_edt_id", width=75, readonly=True)
                    dpg.add_spacer(width=8)
                    dpg.add_text("Серийный No.:")
                    dpg.add_input_text(
                        tag="sp_edt_serial",
                        width=145,
                        callback=self._on_serial_changed,
                    )
                    dpg.add_spacer(width=8)
                    dpg.add_checkbox(
                        label="Пустые МСК",
                        tag="sp_chk_blank",
                        default_value=False,
                        callback=lambda: self.refresh_msk_list(test_rq=False),
                    )

                # Строка 2: поиск и сводные счётчики
                with dpg.group(horizontal=True):
                    dpg.add_text("Поиск МСК:")
                    dpg.add_input_text(
                        tag="sp_edt_search",
                        width=200,
                        on_enter=True,
                        callback=self._on_search_msk,
                    )
                    dpg.add_button(label="Найти", width=70, callback=self._on_search_msk)
                    dpg.add_button(label="<", tag="sp_btn_search_prev", width=30, callback=self._on_search_prev, enabled=False)
                    dpg.add_button(label=">", tag="sp_btn_search_next", width=30, callback=self._on_search_next, enabled=False)
                    dpg.add_spacer(width=14)
                    dpg.add_text("МСК: 0", tag="sp_cnt_msk")
                    dpg.add_text("| Рез.: 0", tag="sp_cnt_res")
                    dpg.add_text("| Ном.: 0", tag="sp_cnt_nom")
                    ui_theme.text("| Бронь: 0", role="warn", tag="sp_cnt_reserved")
                    dpg.add_spacer(width=14)
                    ui_theme.text("Код:", role="muted")
                    ui_theme.text("-", role="warn", tag="sp_lbl_nom_code")

                dpg.add_separator()

                # Средняя рабочая зона: слева таблица МСК + ПКМ-меню, справа индикатор и блоки комплекта
                with dpg.group(horizontal=True):
                    with dpg.child_window(
                        tag="sp_msk_panel",
                        width=dims["left_w"],
                        height=dims["body_h"],
                        border=True,
                    ):
                        with dpg.group(horizontal=True):
                            ui_theme.text("Список МСК (ПКМ - действия, 2x клик - ПСИ)", role="header")
                        dpg.add_separator()
                        with dpg.child_window(
                            tag="sp_msk_table_host",
                            width=-1,
                            height=-1,
                            border=False,
                        ):
                            dpg.add_text("Загрузка списка МСК...", color=_sp_col("muted"))


                    with dpg.child_window(
                        tag="sp_komplekt_panel",
                        width=-1,
                        height=dims["body_h"],
                        border=True,
                    ):
                        # Панель действий комплекта (ровные 2 ряда кнопок с читаемыми подписями)
                        with dpg.group(horizontal=True):
                            dpg.add_button(label="Подобрать", tag="sp_btn_work", width=110, callback=lambda s, a, u=None: self._on_work_full())
                            dpg.add_button(label="Доподбор", tag="sp_btn_work_empty", width=105, callback=lambda s, a, u=None: self._on_work_empty())
                            dpg.add_button(label="Сброс брони", tag="sp_btn_clear_lock", width=115, callback=self._on_clear_reservations)
                            dpg.add_button(label="Сохранить", width=100, callback=self._on_save_komplekt)
                            dpg.add_button(label="Загрузить", width=100, callback=lambda s, a, u=None: self.open_load_window())
                            dpg.add_button(label="Удалить", width=90, callback=self._on_delete_komplekt)

                        with dpg.group(horizontal=True):
                            dpg.add_button(label="Печать PDF", width=110, callback=self._on_export_pdf)
                            dpg.add_button(label="Excel", width=80, callback=self._on_export_excel)
                            dpg.add_button(label="Списать RQ", width=105, callback=self._on_write_rq)
                            dpg.add_button(label="Отм. RQ", width=90, callback=self._on_cancel_rq)
                            dpg.add_button(label="Архив МСК", width=105, callback=self.open_archive_window)
                            dpg.add_button(label="Настройки", width=100, callback=self.open_options_window)
                            dpg.add_button(label="Частоты", width=90, callback=self.open_freq_window)

                        dpg.add_separator()

                        # Улучшенный визуальный блок индикации комплекта
                        with dpg.group(horizontal=True):
                            ui_theme.text("Индикация комплекта:", role="header")
                            ui_theme.text("Не создан", role="muted", tag="sp_ind_status")
                            dpg.add_spacer(width=12)
                            ui_theme.text("OK: 0", role="ok", tag="sp_ind_ok")
                            ui_theme.text("| 1/2: 0", role="warn", tag="sp_ind_warn")
                            ui_theme.text("| Пусто: 0", role="bad", tag="sp_ind_err")
                            ui_theme.text("| Не исп.: 0", role="muted", tag="sp_ind_unused")
                        with dpg.group(horizontal=True):
                            dpg.add_progress_bar(
                                tag="sp_kmpl_progress",
                                default_value=0.0,
                                overlay="0 / 0 (0%)",
                                width=-290,
                            )
                            dpg.add_button(
                                label="Вид: Cп / МСК",
                                tag="sp_kmpl_mode_btn",
                                width=135,
                                callback=self._on_toggle_komplekt_mode,
                            )
                            dpg.add_button(
                                label="Отдельное окно",
                                width=140,
                                callback=self.open_komplekt_window,
                            )

                        dpg.add_separator()

                        with dpg.tab_bar(tag="sp_main_br_tabs"):
                            for br_idx in range(1, 5):
                                with dpg.tab(label=f"БР-{br_idx}"):
                                    with dpg.child_window(
                                        tag=f"sp_main_br_container_{br_idx}",
                                        width=-1,
                                        height=-1,
                                        border=False,
                                    ):
                                        dpg.add_text(
                                            "Создайте или загрузите комплект для отображения позиций.",
                                            color=_sp_col("muted"),
                                        )

                # Компактная нижняя панель журнала
                with dpg.child_window(
                    tag="sp_log_panel",
                    width=-1,
                    height=dims["log_h"],
                    border=True,
                ):
                    with dpg.group(horizontal=True):
                        ui_theme.text("Журнал:", role="header")
                        dpg.add_combo(
                            items=["Все", "Важные"],
                            default_value="Все",
                            tag="sp_log_filter_cmb",
                            width=95,
                            callback=self._on_log_filter_changed,
                        )
                        dpg.add_button(label="Очистить", width=85, callback=self._on_clear_log)
                        dpg.add_spacer(width=10)
                        ui_theme.text("Инициализация...", role="muted", tag="sp_log_last")
                    dpg.add_input_text(
                        tag="sp_log_text",
                        multiline=True,
                        readonly=True,
                        width=-1,
                        height=-1,
                    )
        except Exception:
            traceback.print_exc()
            self._cleanup_main_window_items()
            raise

        # Контекстное меню создаём ВНЕ with dpg.window / child_window — иначе SystemError pop_container_stack
        ui_theme.bind(WINDOW_MAIN_TAG)
        ui_theme.bind_primary("sp_btn_work")
        ui_theme.bind_primary("sp_btn_work_empty")
        ui_theme.bind_danger("sp_btn_clear_lock")
        ui_theme.bind_progress("sp_kmpl_progress")
        self._ensure_msk_context_popup()

        _register_window(WINDOW_MAIN_TAG, "Комплектация Спектр", create_spektr_komplekt_window)
        self._ensure_resize_hook()
        self._bootstrap_initial_data()

    def _bootstrap_initial_data(self) -> None:
        def _worker() -> None:
            err = None
            types: list[str] = ["Все"]
            try:
                types = self.repo.get_spektr_list() or ["Все"]
            except Exception as exc:
                err = exc
                traceback.print_exc()

            def _finish() -> None:
                if err is not None:
                    self.append_log(f"Ошибка инициализации БД: {err}", "ERR")
                if dpg.does_item_exist("sp_type_cmb"):
                    try:
                        dpg.configure_item("sp_type_cmb", items=types)
                        dpg.set_value("sp_type_cmb", "Все")
                    except Exception:
                        pass
                # Список МСК после готовности UI
                self.refresh_msk_list(test_rq=False)
                if err is None:
                    self.append_log("Модуль Комплектация Спектр готов к работе", "OK")

            self._run_on_ui(_finish)

        threading.Thread(target=_worker, daemon=True).start()

    # ------------------------------------------------------------------
    # Таблица МСК и подсчёт блокировок
    # ------------------------------------------------------------------

    def _locked_counts_by_source(self) -> dict[str, int]:
        """Подсчитывает, сколько резонаторов каждой Measure_ID/MSK заблокировано в сессии."""
        counts: dict[str, int] = {}
        for src_id, _ in self.reserved_keys:
            counts[src_id] = counts.get(src_id, 0) + 1
        return counts

    def _schedule_msk_table_render(self) -> None:
        """Планирует перерисовку таблицы на следующий кадр через UI-очередь:
        delete/rebuild внутри callback по этой же таблице ломает обработку событий."""
        if self._msk_render_scheduled:
            return
        self._msk_render_scheduled = True

        def _run() -> None:
            self._msk_render_scheduled = False
            self._render_msk_table()

        self._ui_queue.put(_run)
        self._ensure_ui_pump()

    def _render_msk_table(self) -> None:
        host = "sp_msk_table_host"
        if not dpg.does_item_exist(host):
            return
        if not self._msk_ui_lock.acquire(blocking=False):
            self._schedule_msk_table_render()
            return
        try:
            # Явно удаляем таблицу по tag — children_only иногда оставляет «битый» стек
            if dpg.does_item_exist("sp_msk_table"):
                try:
                    dpg.delete_item("sp_msk_table")
                except Exception:
                    pass
            try:
                dpg.delete_item(host, children_only=True)
            except Exception:
                pass

            locked_by_src = self._locked_counts_by_source()
            if dpg.does_item_exist("sp_cnt_reserved"):
                dpg.set_value("sp_cnt_reserved", f"| Бронь: {len(self.reserved_keys)}")

            if not self.msk_items:
                dpg.add_text(
                    "МСК по заданным параметрам не найдены (ПКМ - Добавить/Обновить)",
                    parent=host,
                    color=_sp_col("muted"),
                )
                return

            total = len(self.msk_items)
            page_size = self._msk_page_size
            page_count = max(1, (total + page_size - 1) // page_size)
            if self._msk_page >= page_count:
                self._msk_page = page_count - 1
            if self._msk_page < 0:
                self._msk_page = 0
            start = self._msk_page * page_size
            end = min(total, start + page_size)

            table_id = dpg.add_table(
                parent=host,
                tag="sp_msk_table",
                header_row=True,
                borders_innerH=True,
                borders_outerH=True,
                borders_innerV=True,
                borders_outerV=True,
                row_background=True,
                scrollY=True,
                policy=dpg.mvTable_SizingStretchProp,
            )
            dpg.add_table_column(label="МСК", parent=table_id, init_width_or_weight=0.38)
            dpg.add_table_column(label="Ном., кГц", parent=table_id, init_width_or_weight=0.24)
            dpg.add_table_column(label="Код", parent=table_id, init_width_or_weight=0.16)
            dpg.add_table_column(label="Ост.", parent=table_id, init_width_or_weight=0.22)

            for idx in range(start, end):
                item = self.msk_items[idx]
                msk_str = _clean_text(item.get("msk") or "")
                nom_str = _clean_text(item.get("nominal_str") or "")
                nom_code = _clean_text(item.get("nom_code") or "")
                raw_cnt = int(item.get("count") or 0)
                mid_key = str(item.get("measure_id") or msk_str)
                locked = locked_by_src.get(mid_key, 0)
                if locked == 0 and mid_key != msk_str:
                    locked = locked_by_src.get(msk_str, 0)
                free_cnt = max(0, raw_cnt - locked)
                cnt_label = f"{free_cnt}/{raw_cnt}" if locked > 0 else f"{raw_cnt} шт."
                is_selected = idx == self.selected_msk_idx

                # Явный parent=table_id — не зависим от container stack
                row_id = dpg.add_table_row(parent=table_id)
                sel = dpg.add_selectable(
                    label=msk_str,
                    tag=f"sp_msk_row_{idx}",
                    default_value=is_selected,
                    span_columns=True,
                    user_data=idx,
                    callback=self._on_msk_row_clicked,
                    parent=row_id,
                )
                if dpg.does_item_exist("sp_msk_row_handlers"):
                    try:
                        dpg.bind_item_handler_registry(sel, "sp_msk_row_handlers")
                    except Exception:
                        pass
                dpg.add_text(nom_str, parent=row_id)
                dpg.add_text(nom_code, parent=row_id)
                dpg.add_text(
                    cnt_label,
                    parent=row_id,
                    color=_sp_col("warn") if locked > 0 else _sp_col("ok") if free_cnt > 0 else _sp_col("muted"),
                )
                if locked > 0:
                    try:
                        dpg.highlight_table_row(table_id, idx, COLOR_PAIR_WARN)
                    except Exception:
                        pass

            if page_count > 1:
                with dpg.group(horizontal=True, parent=host):
                    dpg.add_button(
                        label="◄",
                        enabled=self._msk_page > 0,
                        callback=self._on_msk_prev_page,
                    )
                    dpg.add_text(
                        f"Стр. {self._msk_page + 1} из {page_count} (показано {end - start} из {total})"
                    )
                    dpg.add_button(
                        label="►",
                        enabled=self._msk_page + 1 < page_count,
                        callback=self._on_msk_next_page,
                    )
            self._last_highlight_idx = self.selected_msk_idx
        except Exception:
            traceback.print_exc()
            # После сбоя стека — пытаемся очистить host
            try:
                if dpg.does_item_exist("sp_msk_table"):
                    dpg.delete_item("sp_msk_table")
                if dpg.does_item_exist(host):
                    dpg.delete_item(host, children_only=True)
            except Exception:
                pass
        finally:
            self._msk_ui_lock.release()

    def refresh_msk_list(self, filter_type: str | None = None, freq: str | None = None, test_rq: bool = False) -> None:
        selected_type = filter_type
        if selected_type is None and dpg.does_item_exist("sp_type_cmb"):
            val = dpg.get_value("sp_type_cmb")
            selected_type = None if not val or val == "Все" else str(val)
        show_blank = bool(dpg.get_value("sp_chk_blank")) if dpg.does_item_exist("sp_chk_blank") else False

        def _worker() -> None:
            try:
                res = self.repo.load_msk_list(
                    filter_type=selected_type,
                    freq=freq,
                    show_blank=show_blank,
                    test_rq=test_rq,
                )
                self.msk_items = res["items"]
                self.nom_list = res["nom_list"]
                if self.selected_msk_idx >= len(self.msk_items):
                    self.selected_msk_idx = -1
                counts = res.get("counts") or {}
                self._pending_msk_counts = counts
                elapsed_ms = res.get("elapsed_ms")
                # Фоновая перестройка справочника Spektr_MSK_Ref — ускоряет следующие загрузки
                self.repo.schedule_msk_ref_refresh()

                def _apply_ui() -> None:
                    try:
                        if dpg.does_item_exist("sp_cnt_msk"):
                            dpg.set_value("sp_cnt_msk", f"МСК: {counts.get('MSK', 0)}")
                            dpg.set_value("sp_cnt_res", f"| Рез.: {counts.get('Resonator', 0)}")
                            dpg.set_value("sp_cnt_nom", f"| Ном.: {counts.get('Nominal', 0)}")
                    except Exception:
                        pass
                    self._msk_page = 0
                    self._last_highlight_idx = -1
                    self._render_msk_table()
                    if elapsed_ms is not None:
                        self.append_log(
                            f"Список МСК: {counts.get('MSK', 0)} поз. за {elapsed_ms} ms",
                            "INFO",
                        )

                self._run_on_ui(_apply_ui)
            except Exception as exc:
                msg = f"Ошибка загрузки списка МСК: {exc}"
                traceback.print_exc()

                def _log_err() -> None:
                    self.append_log(msg, "ERR")

                self._run_on_ui(_log_err)

        threading.Thread(target=_worker, daemon=True).start()

    def _on_type_changed(self, sender=None, app_data=None) -> None:
        self.refresh_msk_list(test_rq=False)

    def _on_serial_changed(self, sender=None, app_data=None) -> None:
        if self.komplekt is not None:
            self.komplekt.add_serial(str(app_data or ""))

    def _select_msk_index(self, idx: int) -> None:
        if not (0 <= idx < len(self.msk_items)):
            return
        self.selected_msk_idx = idx
        self._ensure_msk_row_visible(idx)
        item = self.msk_items[idx]
        if "*" in str(item.get("nom_code") or ""):
            def _load_code(msk_name: str = item["msk"]) -> None:
                code = self.repo.rq.get_nominal_code(msk_name)

                def _apply() -> None:
                    if dpg.does_item_exist("sp_lbl_nom_code"):
                        dpg.set_value("sp_lbl_nom_code", _clean_text(code) or "-")

                self._run_on_ui(_apply)

            threading.Thread(target=_load_code, daemon=True).start()
        else:
            if dpg.does_item_exist("sp_lbl_nom_code"):
                dpg.set_value("sp_lbl_nom_code", _clean_text(item.get("nom_code")) or "-")

    def _update_selection_highlight(self) -> None:
        """Обновляет подсветку выбранной строки без пересоздания таблицы:
        delete/rebuild внутри click-callback ломал контекстное меню и двойной щелчок.
        Меняется состояние только прежней и новой строки — O(1) вместо прохода по всем."""
        new_idx = self.selected_msk_idx
        old_idx = self._last_highlight_idx
        if old_idx == new_idx:
            return
        for idx in (old_idx, new_idx):
            if not (0 <= idx < len(self.msk_items)):
                continue
            tag = f"sp_msk_row_{idx}"
            if dpg.does_item_exist(tag):
                try:
                    dpg.set_value(tag, idx == new_idx)
                except Exception:
                    pass
        self._last_highlight_idx = new_idx

    def _ensure_msk_row_visible(self, idx: int) -> None:
        """Переключает страницу списка так, чтобы строка idx стала видимой."""
        if not (0 <= idx < len(self.msk_items)):
            return
        page = idx // self._msk_page_size
        if page != self._msk_page:
            self._msk_page = page
            self._render_msk_table()

    def _on_msk_prev_page(self, sender=None, app_data=None, user_data=None) -> None:
        if self._msk_page > 0:
            self._msk_page -= 1
            self._schedule_msk_table_render()

    def _on_msk_next_page(self, sender=None, app_data=None, user_data=None) -> None:
        page_count = max(1, (len(self.msk_items) + self._msk_page_size - 1) // self._msk_page_size)
        if self._msk_page + 1 < page_count:
            self._msk_page += 1
            self._schedule_msk_table_render()

    def _on_msk_row_clicked(self, sender=None, app_data=None, user_data=None) -> None:
        if user_data is None:
            return
        self._select_msk_index(int(user_data))
        self._update_selection_highlight()

    def _on_msk_row_right_click(self, sender=None, app_data=None) -> None:
        item_id = app_data[1] if isinstance(app_data, (list, tuple)) and len(app_data) > 1 else app_data
        idx = dpg.get_item_user_data(item_id) if item_id else None
        if idx is not None:
            self._select_msk_index(int(idx))
            self._update_selection_highlight()
        if dpg.does_item_exist("sp_msk_context_popup"):
            try:
                dpg.configure_item("sp_msk_context_popup", show=True)
            except Exception:
                pass

    def _on_msk_row_double_click(self, sender=None, app_data=None) -> None:
        item_id = app_data[1] if isinstance(app_data, (list, tuple)) and len(app_data) > 1 else app_data
        idx = dpg.get_item_user_data(item_id) if item_id else None
        if idx is not None:
            self._select_msk_index(int(idx))
            self._update_selection_highlight()
        self._on_open_selected_msk()

    def _on_search_msk(self, sender=None, app_data=None) -> None:
        query = (dpg.get_value("sp_edt_search") or "").strip().lower()
        if not query:
            return
        self.search_matches = [
            idx for idx, item in enumerate(self.msk_items)
            if query in item["label"].lower() or query in item["msk"].lower()
        ]
        if not self.search_matches:
            self.append_log(f"МСК по запросу '{query}' не найдены", "WARN")
            dpg.configure_item("sp_btn_search_prev", enabled=False)
            dpg.configure_item("sp_btn_search_next", enabled=False)
            return
        self.search_idx = 0
        self._select_search_match()

    def _on_search_prev(self, sender=None, app_data=None, user_data=None) -> None:
        if self.search_idx > 0:
            self.search_idx -= 1
            self._select_search_match()

    def _on_search_next(self, sender=None, app_data=None, user_data=None) -> None:
        if self.search_idx + 1 < len(self.search_matches):
            self.search_idx += 1
            self._select_search_match()

    def _select_search_match(self) -> None:
        idx = self.search_matches[self.search_idx]
        self._select_msk_index(idx)
        self._update_selection_highlight()
        dpg.configure_item("sp_btn_search_prev", enabled=self.search_idx > 0)
        dpg.configure_item("sp_btn_search_next", enabled=self.search_idx + 1 < len(self.search_matches))

    # ------------------------------------------------------------------
    # Создание, подбор, блокировка резонаторов и сохранение комплекта
    # ------------------------------------------------------------------

    def _sync_reserved_from_active_komplekt(self) -> None:
        if self.komplekt is None:
            return
        self.reserved_keys.update(self.komplekt.get_used_resonator_keys())

    def _on_clear_reservations(self, sender=None, app_data=None, user_data=None) -> None:
        cnt = len(self.reserved_keys)
        self.reserved_keys.clear()
        if self.komplekt is not None:
            # Если комплект ещё открыт, но пользователь явно сбросил бронь, очистим только бронь
            # или оставим текущие? Пользователь просил: до сброса комплекта, значит при сбросе брони
            # сбрасываем и несохранённый подбор, либо даём чистый старт.
            pass
        self._render_msk_table()
        self._refresh_komplekt_views()
        self.append_log(f"Сброшена сессионная бронь ({cnt} резонаторов)", "INFO")

    def _on_new_komplekt(self, sender=None, app_data=None, user_data=None) -> None:
        print("[Spektr_Komplekt] _on_new_komplekt", dpg.get_value("sp_type_cmb") if dpg.does_item_exist("sp_type_cmb") else None)
        sel = str(dpg.get_value("sp_type_cmb") or "Все") if dpg.does_item_exist("sp_type_cmb") else "Все"
        self.reserved_keys.clear()
        if sel == "Все":
            self.komplekt = None
            if dpg.does_item_exist("sp_komplekt_type_lbl"):
                dpg.set_value("sp_komplekt_type_lbl", "--")
            if dpg.does_item_exist("sp_edt_id"):
                dpg.set_value("sp_edt_id", "")
            if dpg.does_item_exist("sp_edt_serial"):
                dpg.set_value("sp_edt_serial", "")
            self._refresh_komplekt_views()
            self.refresh_msk_list(test_rq=False)
            self.append_log("Бронь сброшена. Выберите тип фильтра (1-15) для создания комплекта", "INFO")
            return

        # Создание комплекта может упираться в медленный SQL — выполняем в worker,
        # чтобы не блокировать UI-поток на 5-10 секунд.
        try:
            ftype = int(sel)
        except ValueError:
            return
        if self._komplekt_creating:
            self.append_log("Создание комплекта уже выполняется, подождите...", "WARN")
            return
        self._komplekt_creating = True
        self.komplekt = None
        if dpg.does_item_exist("sp_komplekt_type_lbl"):
            dpg.set_value("sp_komplekt_type_lbl", str(ftype))
        if dpg.does_item_exist("sp_edt_id"):
            dpg.set_value("sp_edt_id", "")
        if dpg.does_item_exist("sp_edt_serial"):
            dpg.set_value("sp_edt_serial", "")
        self._refresh_komplekt_views()
        self.append_log(f"Создание комплекта (Тип {ftype})...", "INFO")

        def _worker() -> None:
            err = None
            komplekt = None
            try:
                komplekt = SpektrKomplekt(filter_type=ftype, repo=self.repo)
            except Exception as exc:
                err = exc
                traceback.print_exc()

            def _finish() -> None:
                self._komplekt_creating = False
                if err is not None:
                    self.append_log(f"Ошибка создания комплекта: {err}", "ERR")
                    return
                self.komplekt = komplekt
                self.append_log(f"Создан новый комплект (Тип {ftype}), блокировка сброшена", "OK")
                self._refresh_komplekt_views()
                self.refresh_msk_list(filter_type=str(ftype), test_rq=False)

            self._run_on_ui(_finish)

        threading.Thread(target=_worker, daemon=True).start()

    def _set_matching_busy(self, busy: bool) -> None:
        self._is_matching = bool(busy)
        # Не блокируем кнопки насовсем: при сбое worker они залипали disabled.
        # Индикацию занятости даём только через флаг и журнал.
        for btn_tag in ("sp_btn_work", "sp_btn_work_empty"):
            if dpg.does_item_exist(btn_tag):
                try:
                    dpg.configure_item(btn_tag, enabled=True)
                except Exception:
                    pass

    def process_queue(self) -> None:
        """Точка интеграции с главным циклом main.py: слив UI-очереди каждый кадр."""
        self._drain_ui_queue()

    def _register_with_main_loop(self) -> None:
        """Регистрирует контроллер в главном цикле main.py (process_queue каждый кадр)."""
        if self._main_loop_registered:
            return
        register = None
        try:
            import builtins
            register = getattr(builtins, "register_controller", None)
        except Exception:
            register = None
        if register is None:
            main_mod = sys.modules.get("main") or sys.modules.get("__main__")
            register = getattr(main_mod, "register_controller", None) if main_mod else None
        if callable(register):
            try:
                register(self)
                self._main_loop_registered = True
            except Exception:
                pass

    def _ensure_ui_pump(self) -> None:
        """Резервный слив очереди через frame callback. Вызывается ТОЛЬКО из UI-потока:
        вызовы dpg.* из worker-потоков не потокобезопасны и приводили к отложенным
        многократным срабатываниям."""
        if getattr(self, "_main_thread_id", None) is not None:
            if threading.get_ident() != self._main_thread_id:
                return
        if self._main_loop_registered:
            return

        def _pump() -> None:
            self._drain_ui_queue()
            try:
                pending = not self._ui_queue.empty()
            except Exception:
                pending = False
            if pending:
                try:
                    dpg.set_frame_callback(dpg.get_frame_count() + 1, _pump)
                    self._ui_pump_hooked = True
                    return
                except Exception:
                    self._ui_pump_hooked = False
            self._ui_pump_hooked = False

        try:
            dpg.set_frame_callback(dpg.get_frame_count() + 1, _pump)
            self._ui_pump_hooked = True
        except Exception:
            self._ui_pump_hooked = False

    def _drain_ui_queue(self) -> None:
        while True:
            try:
                fn = self._ui_queue.get_nowait()
            except queue.Empty:
                break
            try:
                fn()
            except Exception:
                traceback.print_exc()

    def _run_on_ui(self, fn) -> None:
        """Выполнить fn на UI-потоке. Из worker — только постановка в очередь,
        без каких-либо прямых вызовов dpg.* (они не потокобезопасны)."""
        main_id = getattr(self, "_main_thread_id", None)
        if main_id is not None and threading.get_ident() == main_id:
            try:
                fn()
            except Exception:
                traceback.print_exc()
            try:
                self._drain_ui_queue()
            except Exception:
                pass
            return
        self._ui_queue.put(fn)


    @staticmethod
    def _format_profile_lines(profile: list[tuple[str, float]], total_ms: float) -> list[str]:
        """Форматирует разбивку времени подбора для журнала."""
        lines: list[str] = []
        accounted = 0.0
        for name, ms in profile:
            if ms <= 0.05 and name.startswith("сводка"):
                lines.append(f"  • {name}")
                continue
            accounted += ms
            # доля от общего
            pct = (ms / total_ms * 100.0) if total_ms > 0 else 0.0
            if ms >= 1000:
                lines.append(f"  • {name}: {ms/1000.0:.2f} с ({pct:.0f}%)")
            else:
                lines.append(f"  • {name}: {ms:.0f} мс ({pct:.0f}%)")
        other = max(0.0, total_ms - accounted)
        if other >= 1.0:
            pct = other / total_ms * 100.0 if total_ms > 0 else 0.0
            lines.append(f"  • прочее/накладные: {other:.0f} мс ({pct:.0f}%)")
        if total_ms >= 1000:
            lines.append(f"  Σ всего: {total_ms/1000.0:.2f} с")
        else:
            lines.append(f"  Σ всего: {total_ms:.0f} мс")
        return lines

    def _on_work_full(self, sender=None, app_data=None, user_data=None) -> None:
        print("[Spektr_Komplekt] _on_work_full click")
        if self._is_matching:
            self.append_log("Подбор уже выполняется, подождите...", "WARN")
            return
        if self._komplekt_creating:
            self.append_log("Идет создание комплекта, подождите...", "WARN")
            return

        # Если комплект ещё не создан — пробуем создать по выбранному типу
        if self.komplekt is None:
            sel = str(dpg.get_value("sp_type_cmb") or "Все") if dpg.does_item_exist("sp_type_cmb") else "Все"
            if sel == "Все":
                self.append_log("Сначала выберите тип фильтра (1-15) и нажмите «Новый / Сброс»", "WARN")
                return
            try:
                ftype = int(sel)
                self.reserved_keys.clear()
                self.komplekt = SpektrKomplekt(filter_type=ftype, repo=self.repo)
                if dpg.does_item_exist("sp_komplekt_type_lbl"):
                    dpg.set_value("sp_komplekt_type_lbl", str(ftype))
                if dpg.does_item_exist("sp_edt_id"):
                    dpg.set_value("sp_edt_id", "")
                self.append_log(f"Автосоздание комплекта (Тип {ftype}) перед подбором", "INFO")
            except Exception as exc:
                self.append_log(f"Не удалось создать комплект: {exc}", "ERR")
                traceback.print_exc()
                return

        if not self.komplekt.freq_list:
            self.append_log("У комплекта пустой список частот — проверьте тип фильтра в БД", "ERR")
            return

        self._set_matching_busy(True)
        self.append_log("Подбор комплекта запущен...", "INFO")

        def _worker() -> None:
            t0 = time.perf_counter()
            t_prev = t0
            profile: list[tuple[str, float]] = []
            log_lines: list[str] = []
            log_lvl = "OK"
            matched_pairs = 0
            slots_count = 0

            def _mark(name: str) -> None:
                nonlocal t_prev
                now = time.perf_counter()
                profile.append((name, (now - t_prev) * 1000.0))
                t_prev = now

            try:
                assert self.komplekt is not None
                old_keys = self.komplekt.get_used_resonator_keys()
                self.reserved_keys.difference_update(old_keys)
                self.komplekt.create_blocks()
                _mark("сброс слотов / create_blocks")

                missing = self.repo.test_nominals(self.komplekt.freq_list, self.nom_list)
                slots = [
                    {"Position": str(row["Position"]), "Freq": str(row["Freq"])}
                    for row in self.komplekt.freq_list
                ]
                slots_count = len(slots)
                _mark(f"проверка номиналов (позиций {slots_count}, нет в списке МСК: {len(missing)})")

                match_profile: list[tuple[str, float]] = []
                results = self.repo.match_nominals_batch(
                    str(self.komplekt.type),
                    slots,
                    self.reserved_keys,
                    profile=match_profile,
                )
                for step_name, step_ms in match_profile:
                    profile.append((step_name, step_ms))
                t_prev = time.perf_counter()  # не дублировать время match в следующем _mark

                for item in results:
                    pair = item["pair"]
                    if len(pair) == 2:
                        self.komplekt.add_block_data(
                            pair,
                            item["freq"],
                            position=item["position"],
                            reserved_keys=self.reserved_keys,
                        )
                        matched_pairs += 1
                _mark(f"запись пар в комплект ({matched_pairs})")

                elapsed_ms = (time.perf_counter() - t0) * 1000.0
                head = (
                    f"Комплектовка: {matched_pairs}/{slots_count} пар, "
                    f"бронь {len(self.reserved_keys)} рез."
                )
                if missing:
                    head += f" | нет номиналов ({len(missing)}): {', '.join(missing[:8])}"
                if slots_count == 0:
                    head += " | нет позиций/частот"
                elif matched_pairs == 0:
                    head += " | пары не найдены (МСК/номиналы/границы)"
                log_lvl = "OK" if matched_pairs == slots_count and slots_count > 0 else "WARN"
                log_lines = [head, "Тайминги:"] + self._format_profile_lines(profile, elapsed_ms)
            except Exception as exc:
                elapsed_ms = (time.perf_counter() - t0) * 1000.0
                log_lvl = "ERR"
                log_lines = [f"Ошибка подбора комплекта: {exc}", "Тайминги до сбоя:"] + self._format_profile_lines(
                    profile, elapsed_ms
                )
                traceback.print_exc()

            def _finish() -> None:
                print("[Spektr_Komplekt] work_full done:\n" + "\n".join(log_lines))
                for i, line in enumerate(log_lines):
                    lvl = log_lvl if i == 0 else "INFO"
                    self.append_log(line, lvl)
                self._schedule_msk_table_render()
                self._refresh_komplekt_views()
                self._set_matching_busy(False)

            self._run_on_ui(_finish)

        threading.Thread(target=_worker, daemon=True).start()

    def _on_work_empty(self, sender=None, app_data=None, user_data=None) -> None:
        print("[Spektr_Komplekt] _on_work_empty click")
        if self._is_matching:
            self.append_log("Подбор уже выполняется, подождите...", "WARN")
            return
        if self._komplekt_creating:
            self.append_log("Идет создание комплекта, подождите...", "WARN")
            return
        if self.komplekt is None:
            self.append_log("Сначала создайте или загрузите комплект", "WARN")
            return

        self._set_matching_busy(True)
        self.append_log("Доподбор запущен...", "INFO")

        def _worker() -> None:
            t0 = time.perf_counter()
            t_prev = t0
            profile: list[tuple[str, float]] = []
            log_lines: list[str] = []
            log_lvl = "OK"

            def _mark(name: str) -> None:
                nonlocal t_prev
                now = time.perf_counter()
                profile.append((name, (now - t_prev) * 1000.0))
                t_prev = now

            try:
                assert self.komplekt is not None
                self._sync_reserved_from_active_komplekt()
                empty_positions = self.komplekt.get_empty_positions()
                _mark(f"поиск пустых позиций ({len(empty_positions)})")
                if not empty_positions:
                    log_lvl = "INFO"
                    log_lines = ["Все позиции комплекта уже заполнены"]
                else:
                    match_profile: list[tuple[str, float]] = []
                    results = self.repo.match_nominals_batch(
                        str(self.komplekt.type),
                        empty_positions,
                        self.reserved_keys,
                        profile=match_profile,
                    )
                    for step_name, step_ms in match_profile:
                        profile.append((step_name, step_ms))
                    t_prev = time.perf_counter()

                    filled = 0
                    for item in results:
                        pair = item["pair"]
                        if len(pair) == 2:
                            self.komplekt.add_block_data(
                                pair,
                                item["freq"],
                                position=item["position"],
                                reserved_keys=self.reserved_keys,
                            )
                            filled += 1
                    _mark(f"запись пар в комплект ({filled})")

                    elapsed_ms = (time.perf_counter() - t0) * 1000.0
                    head = (
                        f"Доподбор: закрыто {filled}/{len(empty_positions)} позиций, "
                        f"бронь {len(self.reserved_keys)} рез."
                    )
                    if filled == 0:
                        head += " | пары не найдены"
                    log_lvl = "OK" if filled > 0 else "WARN"
                    log_lines = [head, "Тайминги:"] + self._format_profile_lines(profile, elapsed_ms)
            except Exception as exc:
                elapsed_ms = (time.perf_counter() - t0) * 1000.0
                log_lvl = "ERR"
                log_lines = [f"Ошибка доподбора: {exc}", "Тайминги до сбоя:"] + self._format_profile_lines(
                    profile, elapsed_ms
                )
                traceback.print_exc()

            def _finish() -> None:
                print("[Spektr_Komplekt] work_empty done:\n" + "\n".join(log_lines))
                for i, line in enumerate(log_lines):
                    lvl = log_lvl if i == 0 else "INFO"
                    self.append_log(line, lvl)
                self._schedule_msk_table_render()
                self._refresh_komplekt_views()
                self._set_matching_busy(False)

            self._run_on_ui(_finish)

        threading.Thread(target=_worker, daemon=True).start()

    def _on_save_komplekt(self, sender=None, app_data=None, user_data=None) -> None:
        if self.komplekt is None:
            self.append_log("Нет активного комплекта для сохранения", "WARN")
            return
        serial = str(dpg.get_value("sp_edt_serial") or "").strip()

        def _worker() -> None:
            assert self.komplekt is not None
            try:
                self.komplekt.add_serial(serial)
                if self.komplekt.save():
                    kid = self.komplekt.get_id()
                    dpg.set_value("sp_edt_id", kid)
                    self.append_log(f"Комплект тип {self.komplekt.type} ID {kid} сохранён", "OK")
                    self.refresh_msk_list(filter_type=str(self.komplekt.type), test_rq=False)
                    self._write_msk_rq_internal()
                    self._refresh_komplekt_views()
            except Exception as exc:
                self.append_log(f"Ошибка сохранения комплекта: {exc}", "ERR")

        threading.Thread(target=_worker, daemon=True).start()

    def _write_msk_rq_internal(self) -> None:
        if self.komplekt is None or self.komplekt.get_id() == "0":
            return
        msk_list = self.komplekt.get_msk_list()
        written = self.komplekt.blocks_to_rq()
        if written:
            details = ", ".join(f"{v['MSK']} ({v['Count']})" for v in written.values())
            self.append_log(f"Списание RQ выполнено: {details}", "OK")
        closed_map = self.repo.rq.test_msk_rq(msk_list)
        closed_names = [m for m, is_closed in closed_map.items() if is_closed]
        if closed_names:
            self.append_log(f"МСК списаны в архив (остаток 0): {', '.join(closed_names)}", "INFO")

    def _on_write_rq(self, sender=None, app_data=None, user_data=None) -> None:
        if self.komplekt is None or self.komplekt.get_id() == "0":
            self.append_log("Сначала сохраните комплект в БД", "WARN")
            return
        threading.Thread(target=self._write_msk_rq_internal, daemon=True).start()

    def _cancel_write_rq_internal(self, msk_list: dict[str, dict[str, Any]], kid: str) -> None:
        self.append_log(f"Отмена списания блоков комплект No. {kid}", "INFO")
        if self.komplekt is not None and self.komplekt.get_id() == kid:
            self.komplekt.blocks_to_rq_cancel()
        else:
            self.repo.rq.cancel_blocks_write(msk_list, kid)
        reopened = self.repo.rq.cancel_close_msk_rq(msk_list)
        restored = [m for m, ok in reopened.items() if ok]
        if restored:
            self.append_log(f"МСК восстановлены из архива: {', '.join(restored)}", "OK")
        self.append_log("Отмена списания RQ завершена", "OK")

    def _on_cancel_rq(self, sender=None, app_data=None, user_data=None) -> None:
        if self.komplekt is None or self.komplekt.get_id() == "0":
            self.append_log("Нет сохранённого комплекта для отмены RQ", "WARN")
            return
        msk_list = self.komplekt.get_msk_list()
        kid = self.komplekt.get_id()
        threading.Thread(
            target=lambda: self._cancel_write_rq_internal(msk_list, kid),
            daemon=True,
        ).start()

    def _on_delete_komplekt(self, sender=None, app_data=None, user_data=None) -> None:
        if self.komplekt is None:
            self.reserved_keys.clear()
            self._render_msk_table()
            return

        def _worker() -> None:
            assert self.komplekt is not None
            kid = self.komplekt.get_id()
            used_keys = self.komplekt.get_used_resonator_keys()
            self.komplekt.delete()
            self.reserved_keys.difference_update(used_keys)
            if kid != "0":
                self.append_log(f"Удалены данные комплекта ID {kid}, бронь снята", "OK")
            else:
                self.append_log("Очищены данные несохранённого комплекта, бронь снята", "INFO")
            dpg.set_value("sp_edt_id", "")
            dpg.set_value("sp_komplekt_type_lbl", "--")
            dpg.set_value("sp_edt_serial", "")
            self.refresh_msk_list(test_rq=False)
            self._refresh_komplekt_views()

        threading.Thread(target=_worker, daemon=True).start()

    def _on_open_selected_msk(self, sender=None, app_data=None, user_data=None) -> None:
        if not (0 <= self.selected_msk_idx < len(self.msk_items)):
            self.append_log("Выберите МСК из списка", "WARN")
            return
        msk = self.msk_items[self.selected_msk_idx]["msk"]
        self.open_view_data_window(msk)

    def _on_delete_selected_msk(self, sender=None, app_data=None, user_data=None) -> None:
        if not (0 <= self.selected_msk_idx < len(self.msk_items)):
            self.append_log("Выберите МСК для удаления", "WARN")
            return
        msk = self.msk_items[self.selected_msk_idx]["msk"]

        def _worker() -> None:
            self.repo.delete_msk(msk)
            self.append_log(f"МСК {msk} удалена", "OK")
            self.selected_msk_idx = -1
            self.refresh_msk_list(test_rq=False)

        threading.Thread(target=_worker, daemon=True).start()

    # ------------------------------------------------------------------
    # Индикация комплекта, встроенные таблицы БР-1..БР-4 и печать PDF/Excel
    # ------------------------------------------------------------------

    def _refresh_komplekt_views(self) -> None:
        self._update_komplekt_indicator()
        self._populate_br_containers("sp_main_br_container_")
        if dpg.does_item_exist(WINDOW_KOMPLEKT_TAG):
            self._populate_br_containers("sp_br_container_")

    def _update_komplekt_indicator(self) -> None:
        if self.komplekt is None:
            if dpg.does_item_exist("sp_ind_status"):
                dpg.set_value("sp_ind_status", "Комплект не создан")
                dpg.configure_item("sp_ind_status", color=_sp_col("muted"))
            if dpg.does_item_exist("sp_ind_ok"):
                dpg.set_value("sp_ind_ok", "OK: 0")
                dpg.set_value("sp_ind_warn", "| 1/2: 0")
                dpg.set_value("sp_ind_err", "| Пусто: 0")
                dpg.set_value("sp_ind_unused", "| Не исп.: 0")
            if dpg.does_item_exist("sp_kmpl_progress"):
                dpg.set_value("sp_kmpl_progress", 0.0)
                dpg.configure_item("sp_kmpl_progress", overlay="0 / 0 (0%)")
            return

        stats = self.komplekt.get_summary_stats()
        total = max(1, stats["total"])
        ratio = stats["ok"] / total
        pct = int(round(ratio * 100))

        if dpg.does_item_exist("sp_ind_status"):
            if stats["ok"] == stats["total"] and stats["total"] > 0:
                st_txt = f"Тип {self.komplekt.type} - Готов ({stats['resonators']} шт.)"
                st_col = _sp_col("ok")
            elif stats["ok"] > 0 or stats["partial"] > 0:
                st_txt = f"Тип {self.komplekt.type} - Частично ({stats['resonators']} шт.)"
                st_col = _sp_col("warn")
            else:
                st_txt = f"Тип {self.komplekt.type} - Ожидает подбора"
                st_col = _sp_col("header")
            dpg.set_value("sp_ind_status", st_txt)
            dpg.configure_item("sp_ind_status", color=st_col)

        if dpg.does_item_exist("sp_ind_ok"):
            dpg.set_value("sp_ind_ok", f"OK: {stats['ok']}")
            dpg.set_value("sp_ind_warn", f"| 1/2: {stats['partial']}")
            dpg.set_value("sp_ind_err", f"| Пусто: {stats['empty']}")
            dpg.set_value("sp_ind_unused", f"| Не исп.: {stats['unused']}")

        if dpg.does_item_exist("sp_kmpl_progress"):
            dpg.set_value("sp_kmpl_progress", ratio)
            dpg.configure_item(
                "sp_kmpl_progress",
                overlay=f"Укомплектовано {stats['ok']} / {stats['total']} поз. ({pct}%)",
            )

    def _populate_br_containers(self, prefix: str) -> None:
        for br_idx in range(1, 5):
            container = f"{prefix}{br_idx}"
            if not dpg.does_item_exist(container):
                continue
            dpg.delete_item(container, children_only=True)

            if self.komplekt is None:
                placeholder = (
                    "Создание комплекта..."
                    if self._komplekt_creating
                    else "Создайте новый комплект или загрузите сохранённый для работы с позициями."
                )
                dpg.add_text(
                    placeholder,
                    parent=container,
                    color=_sp_col("muted"),
                )
                continue

            rows = self.komplekt.get_br(br_idx)
            with dpg.table(
                parent=container,
                header_row=True,
                borders_innerH=True,
                borders_outerH=True,
                borders_innerV=True,
                borders_outerV=True,
                row_background=True,
                scrollY=True,
                policy=dpg.mvTable_SizingStretchProp,
            ):
                if self.komplekt_view_mode == "Cn":
                    cols = (
                        ("Поз.", 0.08),
                        ("f, кГц", 0.11),
                        ("Статус", 0.09),
                        ("Рез. 1", 0.14),
                        ("Cп1, пФ", 0.11),
                        ("Гр.1", 0.10),
                        ("Рез. 2", 0.14),
                        ("Cп2, пФ", 0.11),
                        ("Гр.2", 0.12),
                    )
                else:
                    cols = (
                        ("Поз.", 0.08),
                        ("f, кГц", 0.10),
                        ("Статус", 0.09),
                        ("Рез. 1", 0.12),
                        ("МСК 1", 0.13),
                        ("Прим. 1", 0.13),
                        ("Рез. 2", 0.12),
                        ("МСК 2", 0.13),
                        ("Прим. 2", 0.10),
                    )
                for col_label, col_weight in cols:
                    dpg.add_table_column(label=col_label, init_width_or_weight=col_weight)

                for slot in rows:
                    pos = str(slot.get("Position") or "")
                    exists = bool(slot.get("Exist"))
                    b1 = slot.get("Blok1")
                    b2 = slot.get("Blok2")

                    if not exists:
                        status_txt, status_col, row_bg = "-", _sp_col("muted"), COLOR_SLOT_UNUSED
                    elif b1 and b2:
                        status_txt, status_col, row_bg = "OK", _sp_col("ok"), COLOR_PAIR_OK
                    elif b1 or b2:
                        status_txt, status_col, row_bg = "1/2", _sp_col("warn"), COLOR_PAIR_WARN
                    else:
                        status_txt, status_col, row_bg = "Пусто", _sp_col("bad"), COLOR_PAIR_MISSING

                    with dpg.table_row() as row_id:
                        dpg.add_text(pos if exists else f"{pos} (-)")
                        dpg.add_text(str(slot.get("Freq") or ""))
                        dpg.add_text(status_txt, color=status_col)

                        if self.komplekt_view_mode == "Cn":
                            dpg.add_input_text(
                                default_value=str(b1.get("N") or "") if b1 else "",
                                width=-1,
                                on_enter=True,
                                enabled=exists,
                                user_data=(pos, "Blok1"),
                                callback=self._on_edit_slot_n,
                            )
                            dpg.add_input_text(
                                default_value=str(b1.get("Cn") or "") if b1 else "",
                                width=-1,
                                on_enter=True,
                                enabled=exists and b1 is not None,
                                user_data=(pos, "Blok1"),
                                callback=self._on_edit_slot_cn,
                            )
                            dpg.add_text(
                                f"{b1.get('GroupF', '')}/{b1.get('GroupTCH', '')}" if b1 else ""
                            )
                            dpg.add_input_text(
                                default_value=str(b2.get("N") or "") if b2 else "",
                                width=-1,
                                on_enter=True,
                                enabled=exists,
                                user_data=(pos, "Blok2"),
                                callback=self._on_edit_slot_n,
                            )
                            dpg.add_input_text(
                                default_value=str(b2.get("Cn") or "") if b2 else "",
                                width=-1,
                                on_enter=True,
                                enabled=exists and b2 is not None,
                                user_data=(pos, "Blok2"),
                                callback=self._on_edit_slot_cn,
                            )
                            dpg.add_text(
                                f"{b2.get('GroupF', '')}/{b2.get('GroupTCH', '')}" if b2 else ""
                            )
                        else:
                            dpg.add_text(str(b1.get("N") or "") if b1 else "")
                            dpg.add_text(_clean_text(b1.get("MSK") or "") if b1 else "")
                            dpg.add_text(_clean_text(b1.get("Note") or "") if b1 else "")
                            dpg.add_text(str(b2.get("N") or "") if b2 else "")
                            dpg.add_text(_clean_text(b2.get("MSK") or "") if b2 else "")
                            dpg.add_text(_clean_text(b2.get("Note") or "") if b2 else "")

                        try:
                            tbl = dpg.get_item_parent(row_id)
                            row_children = dpg.get_item_children(tbl, 1) or []
                            row_idx = row_children.index(row_id)
                            dpg.highlight_table_row(tbl, row_idx, row_bg)
                        except Exception:
                            pass

    def open_komplekt_window(self, sender=None, app_data=None, user_data=None) -> None:
        if self.komplekt is None or not self.komplekt.blocks:
            self.append_log("Комплект не сформирован или пуст", "WARN")
            return

        if dpg.does_item_exist(WINDOW_KOMPLEKT_TAG):
            dpg.configure_item(WINDOW_KOMPLEKT_TAG, show=True)
            dpg.focus_item(WINDOW_KOMPLEKT_TAG)
            self._refresh_komplekt_views()
            return

        pos, size = _dialog_rect(0.84, 0.80, min_w=860, min_h=540, max_w=1600, max_h=1000)
        with dpg.window(
            label=f"Комплект Спектр (тип {self.komplekt.type})",
            tag=WINDOW_KOMPLEKT_TAG,
            width=size[0],
            height=size[1],
            pos=list(pos),
        ):
            with dpg.group(horizontal=True):
                dpg.add_button(
                    label="Режим: Cп / МСК",
                    width=140,
                    callback=self._on_toggle_komplekt_mode,
                )
                dpg.add_button(label="Сохранить", width=110, callback=self._on_save_komplekt)
                dpg.add_button(label="Печать PDF", width=120, callback=self._on_export_pdf)
                dpg.add_button(label="Экспорт в Excel", width=140, callback=self._on_export_excel)
                ui_theme.text("Режим: Номера и Cп", role="muted", tag="sp_kmpl_mode_lbl")

            dpg.add_separator()
            with dpg.tab_bar(tag="sp_br_tabs"):
                for br_idx in range(1, 5):
                    with dpg.tab(label=f"БР-{br_idx}"):
                        dpg.add_group(tag=f"sp_br_container_{br_idx}")

        ui_theme.bind(WINDOW_KOMPLEKT_TAG)
        _register_window(WINDOW_KOMPLEKT_TAG, "Комплект Спектр (БР1-БР4)", self.open_komplekt_window)
        self._refresh_komplekt_views()

    def _on_toggle_komplekt_mode(self, sender=None, app_data=None, user_data=None) -> None:
        self.komplekt_view_mode = "MSK" if self.komplekt_view_mode == "Cn" else "Cn"
        lbl = "Режим: МСК и примечания" if self.komplekt_view_mode == "MSK" else "Режим: Номера и Cп"
        if dpg.does_item_exist("sp_kmpl_mode_lbl"):
            dpg.set_value("sp_kmpl_mode_lbl", lbl)
        self._refresh_komplekt_views()

    def _on_export_excel(self, sender=None, app_data=None, user_data=None) -> None:
        if self.komplekt is None:
            self.append_log("Нет комплекта для экспорта в Excel", "WARN")
            return
        try:
            out_path = export_komplekt_to_excel(self.komplekt)
            self.append_log(f"Ведомость выгружена в Excel: {out_path}", "OK")
        except Exception as exc:
            self.append_log(f"Ошибка экспорта Excel: {exc}", "ERR")

    def _on_export_pdf(self, sender=None, app_data=None, user_data=None) -> None:
        if self.komplekt is None:
            self.append_log("Нет комплекта для печати в PDF", "WARN")
            return
        try:
            out_path = export_komplekt_to_pdf(self.komplekt, open_after=True)
            self.append_log(f"Сформирован цветной PDF: {out_path}", "OK")
        except Exception as exc:
            self.append_log(f"Ошибка печати PDF: {exc}", "ERR")

    def _on_edit_slot_n(self, sender, app_data, user_data) -> None:
        if self.komplekt is None:
            return
        pos, block_key = user_data
        new_n = str(app_data or "").strip()
        if not new_n:
            return
        ok = self.komplekt.change_resonator(
            new_n,
            pos,
            block_key,
            reserved_keys=self.reserved_keys,
        )
        if ok:
            self.append_log(f"Заменён резонатор на поз. {pos} ({block_key}) -> No. {new_n}", "OK")
        else:
            msg = self.komplekt.last_error or f"Резонатор No. {new_n} не найден в таблице Спектр"
            self.append_log(msg, "WARN")
        self._render_msk_table()
        self._refresh_komplekt_views()

    def _on_edit_slot_cn(self, sender, app_data, user_data) -> None:
        if self.komplekt is None:
            return
        pos, block_key = user_data
        slot = self.komplekt.blocks.get(str(pos))
        if slot and slot.get(block_key):
            slot[block_key]["Cn"] = str(app_data or "").strip()
            self.append_log(f"Изменена емкость Cn поз. {pos} ({block_key}) -> {slot[block_key]['Cn']} пФ", "INFO")

    # ------------------------------------------------------------------
    # Окно данных ПСИ для МСК (ViewDataFrame) - адаптивный размер
    # ------------------------------------------------------------------

    def open_view_data_window(self, msk: str) -> None:
        self.view_msk = msk
        self.view_dirty = False
        self.view_rows = []
        self.view_loading = True

        pos, size = _dialog_rect(0.72, 0.75, min_w=720, min_h=460, max_w=1400, max_h=920)
        if not dpg.does_item_exist(WINDOW_VIEW_DATA_TAG):
            with dpg.window(
                label=_clean_text(f"Данные МСК: {msk}"),
                tag=WINDOW_VIEW_DATA_TAG,
                width=size[0],
                height=size[1],
                pos=list(pos),
            ):
                with dpg.group(horizontal=True):
                    dpg.add_button(
                        label="Сохранить изменения",
                        tag="sp_vd_save_btn",
                        width=165,
                        callback=self._on_view_data_save,
                        enabled=False,
                    )
                    ui_theme.bind_primary("sp_vd_save_btn")
                    dpg.add_button(label="Удалить выбранную строку", width=200, callback=self._on_view_data_delete_row)
                    dpg.add_button(label="Экспорт CSV", width=120, callback=self._on_view_data_export)
                    dpg.add_checkbox(
                        label="Показывать все резонаторы",
                        tag="sp_vd_chk_all",
                        default_value=self.view_show_all,
                        callback=self._on_view_data_toggle_all,
                    )
                dpg.add_separator()
                ui_theme.text("", role="muted", tag="sp_vd_status_lbl")
                dpg.add_child_window(tag="sp_vd_table_host", width=-1, height=-1, border=False)
        else:
            dpg.configure_item(
                WINDOW_VIEW_DATA_TAG,
                label=_clean_text(f"Данные МСК: {msk}"),
                width=size[0],
                height=size[1],
                pos=list(pos),
                show=True,
            )
            dpg.focus_item(WINDOW_VIEW_DATA_TAG)

        ui_theme.bind(WINDOW_VIEW_DATA_TAG)
        _register_window(WINDOW_VIEW_DATA_TAG, "Данные МСК (Спектр)", lambda: self.open_view_data_window(self.view_msk))
        self._render_view_data_table()
        self._load_view_data_async()

    def _load_view_data_async(self) -> None:
        """Загружает данные ПСИ в worker-потоке: SQL по psidata может занимать секунды."""
        msk = self.view_msk
        is_exist = not self.view_show_all

        def _worker() -> None:
            err = None
            rows: list[dict[str, Any]] = []
            try:
                rows = self.repo.load_number_data(msk, n=None, is_exist=is_exist)
            except Exception as exc:
                err = exc
                traceback.print_exc()

            def _apply() -> None:
                if self.view_msk != msk:
                    return
                self.view_loading = False
                if err is not None:
                    self.append_log(f"Ошибка загрузки данных МСК {msk}: {err}", "ERR")
                self.view_rows = rows
                self._render_view_data_table()

            self._run_on_ui(_apply)

        threading.Thread(target=_worker, daemon=True).start()

    def _render_view_data_table(self) -> None:
        host = "sp_vd_table_host"
        if not dpg.does_item_exist(host):
            return
        dpg.delete_item(host, children_only=True)
        if dpg.does_item_exist("sp_vd_save_btn"):
            dpg.configure_item("sp_vd_save_btn", enabled=self.view_dirty)
        if dpg.does_item_exist("sp_vd_status_lbl"):
            status = f"МСК: {_clean_text(self.view_msk)} | Строк: {len(self.view_rows)}"
            if self.view_loading and not self.view_rows:
                status = f"МСК: {_clean_text(self.view_msk)} | Загрузка данных..."
            dpg.set_value("sp_vd_status_lbl", status)

        if self.view_loading and not self.view_rows:
            dpg.add_text("Загрузка данных ПСИ...", parent=host, color=_sp_col("muted"))
            return

        with dpg.table(
            parent=host,
            tag="sp_vd_table",
            header_row=True,
            borders_innerH=True,
            borders_outerH=True,
            borders_innerV=True,
            borders_outerV=True,
            row_background=True,
            scrollY=True,
            policy=dpg.mvTable_SizingStretchProp,
        ):
            headers = ("Выбр.", "N", "F-Fном, Гц", "R, Ohm", "dR, Ohm", "Fmax, ppm", "Fmin, ppm", "Гр. F", "Гр. ТЧХ")
            for h in headers:
                dpg.add_table_column(label=h)

            for idx, r in enumerate(self.view_rows):
                gf, gt = self.repo.classify_block_group(r)
                r["GroupF"] = gf
                r["GroupTCH"] = gt

                ff_raw = r.get("Filtr_Freq")
                ff_display = ""
                if ff_raw is not None and str(ff_raw).strip() != "":
                    try:
                        val = float(ff_raw)
                        if abs(val) < FILTR_FREQ_VISIBLE_THRESHOLD:
                            ff_display = str(round(val))
                    except (TypeError, ValueError):
                        pass

                with dpg.table_row():
                    dpg.add_checkbox(tag=f"sp_vd_sel_{idx}", default_value=False)
                    dpg.add_text(str(r.get("N") or ""))
                    dpg.add_input_text(
                        default_value=ff_display,
                        width=-1,
                        on_enter=True,
                        user_data=idx,
                        callback=self._on_view_data_edit_ff,
                    )
                    dpg.add_text(str(round(float(r["R"]))) if r.get("R") is not None else "")
                    dpg.add_text(f"{float(r['RR1']):.2f}" if r.get("RR1") is not None else "")
                    dpg.add_text(f"{float(r['Fmax']):.2f}" if r.get("Fmax") is not None else "")
                    dpg.add_text(f"{float(r['Fmin']):.2f}" if r.get("Fmin") is not None else "")
                    dpg.add_text(gf, tag=f"sp_vd_gf_{idx}")
                    dpg.add_text(gt, tag=f"sp_vd_gt_{idx}")

    def _on_view_data_edit_ff(self, sender, app_data, user_data) -> None:
        idx = int(user_data)
        if 0 <= idx < len(self.view_rows):
            self.view_rows[idx]["Filtr_Freq"] = str(app_data or "").strip()
            gf, gt = self.repo.classify_block_group(self.view_rows[idx])
            self.view_rows[idx]["GroupF"] = gf
            self.view_rows[idx]["GroupTCH"] = gt
            if dpg.does_item_exist(f"sp_vd_gf_{idx}"):
                dpg.set_value(f"sp_vd_gf_{idx}", gf)
                dpg.set_value(f"sp_vd_gt_{idx}", gt)
            self.view_dirty = True
            self._persist_view_data()

    def _on_view_data_delete_row(self, sender=None, app_data=None, user_data=None) -> None:
        remaining = []
        for idx, r in enumerate(self.view_rows):
            tag = f"sp_vd_sel_{idx}"
            if dpg.does_item_exist(tag) and dpg.get_value(tag):
                continue
            remaining.append(r)
        if len(remaining) != len(self.view_rows):
            self.view_rows = remaining
            self.view_dirty = True
            self._persist_view_data()
            self._render_view_data_table()

    def _persist_view_data(self) -> None:
        self.repo.update_psi_filtr_freq(self.view_rows)
        nums = PsiNumbers([str(r.get("N") or "") for r in self.view_rows])
        self.repo.update_msk_numbers(self.view_msk, nums)
        self.view_dirty = False
        if dpg.does_item_exist("sp_vd_save_btn"):
            dpg.configure_item("sp_vd_save_btn", enabled=False)
        self.refresh_msk_list(test_rq=False)

    def _on_view_data_save(self, sender=None, app_data=None, user_data=None) -> None:
        self._persist_view_data()
        self.append_log(f"Сохранены изменения данных ПСИ для МСК {self.view_msk}", "OK")

    def _on_view_data_toggle_all(self, sender, app_data) -> None:
        self.view_show_all = bool(app_data)
        self.view_rows = []
        self.view_loading = True
        self._render_view_data_table()
        self._load_view_data_async()

    def _on_view_data_export(self, sender=None, app_data=None, user_data=None) -> None:
        path = export_psi_table_csv(self.view_msk, self.view_rows)
        self.append_log(f"Таблица МСК {self.view_msk} выгружена: {path}", "OK")

    # ------------------------------------------------------------------
    # Окно списка частот фильтра (FreqViewFrame)
    # ------------------------------------------------------------------

    def open_freq_window(self, sender=None, app_data=None, user_data=None) -> None:
        ftype = str(dpg.get_value("sp_type_cmb") or "Все") if dpg.does_item_exist("sp_type_cmb") else "Все"

        pos, size = _dialog_rect(0.32, 0.65, min_w=360, min_h=400, max_w=500, max_h=760)
        if not dpg.does_item_exist(WINDOW_FREQ_TAG):
            with dpg.window(
                label="Список частот",
                tag=WINDOW_FREQ_TAG,
                width=size[0],
                height=size[1],
                pos=list(pos),
            ):
                dpg.add_text(f"Тип фильтра: {ftype}", tag="sp_freq_type_lbl")
                dpg.add_listbox(
                    items=["Загрузка..."],
                    tag="sp_freq_listbox",
                    width=-1,
                    num_items=max(12, (size[1] - 80) // 22),
                    callback=self._on_freq_selected,
                )
        else:
            dpg.set_value("sp_freq_type_lbl", f"Тип фильтра: {ftype}")
            dpg.configure_item("sp_freq_listbox", items=["Загрузка..."])
            dpg.configure_item(WINDOW_FREQ_TAG, width=size[0], height=size[1], pos=list(pos), show=True)
            dpg.focus_item(WINDOW_FREQ_TAG)

        if not dpg.does_item_exist("sp_freq_win_handlers"):
            with dpg.item_handler_registry(tag="sp_freq_win_handlers"):
                dpg.add_item_resize_handler(callback=self._on_freq_window_resized)
        try:
            dpg.bind_item_handler_registry(WINDOW_FREQ_TAG, "sp_freq_win_handlers")
        except Exception:
            pass

        ui_theme.bind(WINDOW_FREQ_TAG)
        _register_window(WINDOW_FREQ_TAG, "Список частот (Спектр)", self.open_freq_window)
        self._schedule_freq_listbox_fit()
        self._load_freq_list_async(ftype)

    def _schedule_freq_listbox_fit(self) -> None:
        """Подгонка listbox по фактической геометрии — через 2 кадра, когда окно
        уже отрисовано и DPG возвращает реальные размеры."""
        try:
            dpg.set_frame_callback(dpg.get_frame_count() + 2, self._fit_freq_listbox)
        except Exception:
            self._run_on_ui(self._fit_freq_listbox)

    def _fit_freq_listbox(self) -> None:
        """Заполняет listbox частот по всей высоте окна: число видимых строк
        вычисляется из фактической высоты строки, а не из примерной оценки."""
        if not (dpg.does_item_exist(WINDOW_FREQ_TAG) and dpg.does_item_exist("sp_freq_listbox")):
            return
        try:
            cur_items = max(1, int(dpg.get_configuration("sp_freq_listbox").get("num_items") or 12))
            lb_height = dpg.get_item_height("sp_freq_listbox")
            if lb_height <= 0:
                return
            item_h = lb_height / cur_items
            win_h = dpg.get_item_height(WINDOW_FREQ_TAG)
            win_y = dpg.get_item_pos(WINDOW_FREQ_TAG)[1]
            top_gap = dpg.get_item_rect_min("sp_freq_listbox")[1] - win_y
            new_items = max(1, int((win_h - top_gap - 10) // item_h))
            if new_items != cur_items:
                dpg.configure_item("sp_freq_listbox", num_items=new_items)
        except Exception:
            pass

    def _on_freq_window_resized(self, *args, **kwargs) -> None:
        self._fit_freq_listbox()

    def _load_freq_list_async(self, ftype: str) -> None:
        def _worker() -> None:
            err = None
            labels: list[str] = []
            label_map: dict[str, str] = {}
            try:
                freq_rows = self.repo.get_freq_list(ftype)
                counts = self.repo.get_freq_available_counts()
                for r in freq_rows:
                    freq_val = str(r.get("Freq") or "")
                    try:
                        cnt = counts.get(_fmt_nominal_value(freq_val), 0)
                    except (TypeError, ValueError):
                        cnt = 0
                    label = f"{r['Position']} : {freq_val} кГц ({cnt})"
                    labels.append(label)
                    label_map[label] = freq_val
            except Exception as exc:
                err = exc
                traceback.print_exc()

            def _apply() -> None:
                if err is not None:
                    self.append_log(f"Ошибка загрузки списка частот: {err}", "ERR")
                if not dpg.does_item_exist("sp_freq_listbox"):
                    return
                self._freq_label_map = label_map
                dpg.configure_item("sp_freq_listbox", items=labels or ["Нет частот"])

            self._run_on_ui(_apply)

        threading.Thread(target=_worker, daemon=True).start()

    def _on_freq_selected(self, sender, app_data) -> None:
        label = str(app_data or "")
        freq_val = self._freq_label_map.get(label)
        if freq_val is None:
            return
        ftype = str(dpg.get_value("sp_type_cmb") or "Все")
        self.refresh_msk_list(filter_type=ftype, freq=freq_val, test_rq=False)

    # ------------------------------------------------------------------
    # Окно добавления МСК (addMskFrame)
    # ------------------------------------------------------------------

    def open_add_msk_window(self, sender=None, app_data=None, user_data=None) -> None:
        pos, size = _dialog_rect(0.50, 0.62, min_w=540, min_h=420, max_w=920, max_h=740)
        if not dpg.does_item_exist(WINDOW_ADD_MSK_TAG):
            with dpg.window(
                label="Добавление МСК в Спектр",
                tag=WINDOW_ADD_MSK_TAG,
                width=size[0],
                height=size[1],
                pos=list(pos),
            ):
                with dpg.group(horizontal=True):
                    dpg.add_text("Номер МСК:")
                    dpg.add_input_text(tag="sp_add_msk_name", width=190, on_enter=True, callback=self._on_add_msk_lookup)
                    dpg.add_button(label="Найти", width=90, callback=self._on_add_msk_lookup)
                with dpg.group(horizontal=True):
                    dpg.add_text("ID замера:")
                    dpg.add_combo(items=[], tag="sp_add_mid_cmb", width=165, callback=self._on_add_mid_selected)
                    dpg.add_input_text(tag="sp_add_mid_edt", width=120, on_enter=True, callback=self._on_add_mid_manual)
                dpg.add_separator()
                dpg.add_input_text(tag="sp_add_msk_info", multiline=True, readonly=True, width=-1, height=-42)
                with dpg.group(horizontal=True):
                    dpg.add_button(
                        label="Сохранить МСК",
                        tag="sp_add_save_btn",
                        width=140,
                        enabled=False,
                        callback=self._on_add_msk_save,
                    )
                    ui_theme.bind_primary("sp_add_save_btn")
                    dpg.add_button(
                        label="Закрыть",
                        width=100,
                        callback=lambda: dpg.configure_item(WINDOW_ADD_MSK_TAG, show=False),
                    )
        else:
            dpg.configure_item(WINDOW_ADD_MSK_TAG, width=size[0], height=size[1], pos=list(pos), show=True)
            dpg.focus_item(WINDOW_ADD_MSK_TAG)

        ui_theme.bind(WINDOW_ADD_MSK_TAG)
        _register_window(WINDOW_ADD_MSK_TAG, "Добавление МСК (Спектр)", self.open_add_msk_window)

    def _on_add_msk_lookup(self, sender=None, app_data=None, user_data=None) -> None:
        msk_name = str(dpg.get_value("sp_add_msk_name") or "").strip()
        if not msk_name:
            return
        self._load_add_msk_info(msk_name, None)

    def _on_add_mid_selected(self, sender, app_data) -> None:
        msk_name = str(dpg.get_value("sp_add_msk_name") or "").strip()
        self._load_add_msk_info(msk_name, str(app_data or "").strip())

    def _on_add_mid_manual(self, sender, app_data) -> None:
        msk_name = str(dpg.get_value("sp_add_msk_name") or "").strip()
        self._load_add_msk_info(msk_name, str(app_data or "").strip())

    def _load_add_msk_info(self, msk_name: str, measure_id: str | None) -> None:
        def _worker() -> None:
            try:
                lookup = self.repo.lookup_msk_for_add(msk_name, measure_id)
                self.add_lookup = lookup
                self._render_add_msk_lookup(lookup)
            except Exception as exc:
                if dpg.does_item_exist("sp_add_msk_info"):
                    dpg.set_value("sp_add_msk_info", f"Ошибка поиска МСК: {exc}")

        threading.Thread(target=_worker, daemon=True).start()

    def _render_add_msk_lookup(self, lookup: MskAddLookupResult) -> None:
        if dpg.does_item_exist("sp_add_mid_cmb"):
            dpg.configure_item("sp_add_mid_cmb", items=lookup.measure_ids)
            if lookup.selected_measure_id:
                dpg.set_value("sp_add_mid_cmb", lookup.selected_measure_id)
        if dpg.does_item_exist("sp_add_mid_edt"):
            dpg.set_value("sp_add_mid_edt", lookup.selected_measure_id)

        lines = [
            f"МСК: {lookup.msk_name} (код {lookup.msk_code or '-'})",
            f"Номенклатура: {lookup.nom_name} [{lookup.nom_code}] | Номинал: {lookup.nominal} кГц",
            f"Маркировка: {lookup.marker_begin} .. {lookup.marker_end}",
            f"Доступные замеры ПСИ: {', '.join(lookup.measure_ids) or 'не найдены'}",
            f"Выбранный замер ID: {lookup.selected_measure_id or '-'}",
            f"Спецификация: {lookup.spc_name} (ID {lookup.spc_code or '-'})",
            f"Годные номера ({len(lookup.good_numbers)} шт.): {' '.join(lookup.good_numbers)}",
            f"Остаток в накопителе RQ (код 100): {lookup.count_100} шт.",
        ]
        if lookup.already_in_spektr:
            lines.append("ВНИМАНИЕ: МСК уже присутствует в Spektr_MSK.")
        if lookup.count_100 <= 0:
            lines.append("ВНИМАНИЕ: Резонаторы отсутствуют в накопителе RQ.")
        if dpg.does_item_exist("sp_add_msk_info"):
            dpg.set_value("sp_add_msk_info", _clean_text("\n".join(lines)))
        if dpg.does_item_exist("sp_add_save_btn"):
            can_save = bool(lookup.selected_measure_id and lookup.count_100 > 0 and not lookup.already_in_spektr)
            dpg.configure_item("sp_add_save_btn", enabled=can_save)

    def _on_add_msk_save(self, sender=None, app_data=None, user_data=None) -> None:
        if self.add_lookup is None:
            return
        lookup = self.add_lookup
        msg = self.repo.save_msk_to_spektr(lookup)
        self.append_log(f"{msg}: {lookup.msk_name}", "OK" if msg == "МСК добавлена" else "WARN")
        if dpg.does_item_exist("sp_add_msk_info"):
            cur = dpg.get_value("sp_add_msk_info") or ""
            dpg.set_value("sp_add_msk_info", f"{cur}\n\n{msg}")
        dpg.configure_item("sp_add_save_btn", enabled=False)
        self.refresh_msk_list(test_rq=False)
        if msg == "МСК добавлена":
            self.open_view_data_window(lookup.msk_name)

    # ------------------------------------------------------------------
    # Окно загрузки комплекта (LoadSpektrKomplektForm)
    # ------------------------------------------------------------------

    def open_load_window(self, sender=None, app_data=None, user_data=None) -> None:
        if self._main_thread_id is None:
            self._main_thread_id = threading.get_ident()
        self._ensure_ui_pump()
        pos, size = _dialog_rect(0.55, 0.58, min_w=580, min_h=380, max_w=1040, max_h=720)
        if not dpg.does_item_exist(WINDOW_LOAD_TAG):
            with dpg.window(
                label="Загрузка сохранённого комплекта",
                tag=WINDOW_LOAD_TAG,
                width=size[0],
                height=size[1],
                pos=list(pos),
            ):
                with dpg.group(horizontal=True):
                    dpg.add_button(label="Загрузить выбранный", width=165, callback=lambda s, a, u=None: self._on_load_selected_komplekt())
                    dpg.add_button(label="Удалить выбранный", width=160, callback=lambda s, a, u=None: self._on_delete_selected_saved())
                    dpg.add_button(label="Обновить", width=105, callback=lambda s, a, u=None: self._refresh_saved_komplekts_table())
                dpg.add_separator()
                dpg.add_child_window(tag="sp_load_table_host", width=-1, height=-1, border=False)
        else:
            dpg.configure_item(WINDOW_LOAD_TAG, width=size[0], height=size[1], pos=list(pos), show=True)
            dpg.focus_item(WINDOW_LOAD_TAG)

        ui_theme.bind(WINDOW_LOAD_TAG)
        _register_window(WINDOW_LOAD_TAG, "Загрузка комплекта (Спектр)", self.open_load_window)
        self._refresh_saved_komplekts_table()

    def _refresh_saved_komplekts_table(self, sender=None, app_data=None, user_data=None) -> None:
        try:
            self.saved_komplekts = self.repo.get_spektr_id_list()
        except Exception as exc:
            self.append_log(f"Ошибка списка комплектов: {exc}", "ERR")
            traceback.print_exc()
            self.saved_komplekts = []
        host = "sp_load_table_host"
        if not dpg.does_item_exist(host):
            return
        try:
            dpg.delete_item(host, children_only=True)
        except Exception:
            pass
        if not self.saved_komplekts:
            dpg.add_text("Сохранённых комплектов нет", parent=host, color=_sp_col("muted"))
            return
        table_id = dpg.add_table(
            parent=host,
            header_row=True,
            borders_innerH=True,
            borders_outerH=True,
            borders_innerV=True,
            borders_outerV=True,
            row_background=True,
            scrollY=True,
            policy=dpg.mvTable_SizingStretchProp,
        )
        for col in ("Выбор", "ID", "Тип комплекта", "Дата", "Серийный номер"):
            dpg.add_table_column(label=col, parent=table_id)
        for r in self.saved_komplekts:
            kid = str(r.get("ID") or "")
            row_id = dpg.add_table_row(parent=table_id)
            dpg.add_selectable(
                label=f"Выбрать {kid}",
                parent=row_id,
                default_value=(kid == self.selected_saved_id),
                span_columns=False,
                user_data=kid,
                callback=lambda s, a, u: setattr(self, "selected_saved_id", str(u or "")),
            )
            dpg.add_text(kid, parent=row_id)
            dpg.add_text(str(r.get("Type") or ""), parent=row_id)
            dpg.add_text(str(r.get("DateTime") or ""), parent=row_id)
            dpg.add_text(_clean_text(r.get("Serial_N") or ""), parent=row_id)

    def _on_load_selected_komplekt(self, sender=None, app_data=None, user_data=None) -> None:
        print("[Spektr_Komplekt] _on_load_selected_komplekt", self.selected_saved_id)
        if not self.selected_saved_id:
            self.append_log("Выберите комплект в таблице загрузки", "WARN")
            return
        kid = self.selected_saved_id
        self.append_log(f"Загрузка комплекта ID {kid}...", "INFO")

        def _worker() -> None:
            err = None
            komplekt = None
            try:
                komplekt = SpektrKomplekt(komplekt_id=kid, repo=self.repo)
            except Exception as exc:
                err = exc
                traceback.print_exc()

            def _finish() -> None:
                if err is not None:
                    self.append_log(f"Ошибка загрузки комплекта: {err}", "ERR")
                    return
                self.komplekt = komplekt
                self._sync_reserved_from_active_komplekt()
                if dpg.does_item_exist("sp_edt_id"):
                    dpg.set_value("sp_edt_id", self.komplekt.get_id())
                if dpg.does_item_exist("sp_komplekt_type_lbl"):
                    dpg.set_value("sp_komplekt_type_lbl", str(self.komplekt.type))
                if dpg.does_item_exist("sp_edt_serial"):
                    dpg.set_value("sp_edt_serial", self.komplekt.serial_n)
                self.append_log(f"Загружен комплект ID {kid} (тип {self.komplekt.type})", "OK")
                if dpg.does_item_exist(WINDOW_LOAD_TAG):
                    dpg.configure_item(WINDOW_LOAD_TAG, show=False)
                self._schedule_msk_table_render()
                self._refresh_komplekt_views()

            self._run_on_ui(_finish)

        threading.Thread(target=_worker, daemon=True).start()

    def _on_delete_selected_saved(self, sender=None, app_data=None, user_data=None) -> None:
        if not self.selected_saved_id:
            return
        kid = self.selected_saved_id

        def _worker() -> None:
            temp_k = SpektrKomplekt(komplekt_id=kid, repo=self.repo)
            used_keys = temp_k.get_used_resonator_keys()
            msk_list = temp_k.delete()
            self.reserved_keys.difference_update(used_keys)
            self.append_log(f"Удалены данные комплекта {kid}, списание МСК отменено", "OK")
            self._cancel_write_rq_internal(msk_list, kid)
            self.selected_saved_id = ""
            self._refresh_saved_komplekts_table()
            self.refresh_msk_list(test_rq=False)

        threading.Thread(target=_worker, daemon=True).start()

    # ------------------------------------------------------------------
    # Окно архива списанных МСК (View_Msk_Archive - MySQL Spektr_MSK_Archive)
    # ------------------------------------------------------------------

    def open_archive_window(self, sender=None, app_data=None, user_data=None) -> None:
        today = datetime.now().strftime("%Y-%m-%d")
        month_ago = (datetime.now() - timedelta(days=30)).strftime("%Y-%m-%d")

        pos, size = _dialog_rect(0.48, 0.60, min_w=540, min_h=400, max_w=920, max_h=720)
        if not dpg.does_item_exist(WINDOW_ARCHIVE_TAG):
            with dpg.window(
                label="Архив списанных МСК",
                tag=WINDOW_ARCHIVE_TAG,
                width=size[0],
                height=size[1],
                pos=list(pos),
            ):
                with dpg.group(horizontal=True):
                    dpg.add_text("С:")
                    dpg.add_input_text(tag="sp_arch_begin", default_value=month_ago, width=115)
                    dpg.add_text("По:")
                    dpg.add_input_text(tag="sp_arch_end", default_value=today, width=115)
                    dpg.add_button(label="Показать", width=95, callback=self._on_archive_refresh)
                    dpg.add_button(label="Восстановить МСК", width=155, callback=self._on_archive_restore)
                dpg.add_separator()
                ui_theme.text("", role="muted", tag="sp_arch_status")
                dpg.add_child_window(tag="sp_arch_table_host", width=-1, height=-1, border=False)
        else:
            dpg.configure_item(WINDOW_ARCHIVE_TAG, width=size[0], height=size[1], pos=list(pos), show=True)
            dpg.focus_item(WINDOW_ARCHIVE_TAG)

        ui_theme.bind(WINDOW_ARCHIVE_TAG)
        _register_window(WINDOW_ARCHIVE_TAG, "Архив МСК (Спектр)", self.open_archive_window)
        self._on_archive_refresh()

    def _on_archive_refresh(self, sender=None, app_data=None, user_data=None) -> None:
        b = str(dpg.get_value("sp_arch_begin") or "").strip()
        e_raw = str(dpg.get_value("sp_arch_end") or "").strip()
        try:
            e_dt = (datetime.strptime(e_raw, "%Y-%m-%d") + timedelta(days=1)).strftime("%Y-%m-%d")
        except Exception:
            e_dt = e_raw

        rows = self.repo.rq.get_close_msk_by_date(b, e_dt)
        self.archive_rows = rows
        self.selected_archive_msk = ""

        if dpg.does_item_exist("sp_arch_status"):
            if self.repo.rq.last_error:
                err_txt = _clean_text(self.repo.rq.last_error)
                dpg.set_value("sp_arch_status", f"Ошибка БД: {err_txt}")
                dpg.configure_item("sp_arch_status", color=_sp_col("bad"))
                self.append_log(f"Ошибка архива МСК: {err_txt}", "ERR")
            else:
                dpg.set_value("sp_arch_status", f"Найдено закрытых МСК: {len(rows)}")
                dpg.configure_item("sp_arch_status", color=_sp_col("header"))

        host = "sp_arch_table_host"
        if not dpg.does_item_exist(host):
            return
        dpg.delete_item(host, children_only=True)

        if not rows:
            dpg.add_text("За выбранный период закрытые МСК отсутствуют.", parent=host, color=_sp_col("muted"))
            return

        with dpg.table(
            parent=host,
            header_row=True,
            borders_innerH=True,
            borders_outerH=True,
            borders_innerV=True,
            borders_outerV=True,
            row_background=True,
            scrollY=True,
            policy=dpg.mvTable_SizingStretchProp,
        ):
            dpg.add_table_column(label="МСК", init_width_or_weight=0.35)
            dpg.add_table_column(label="Дата закрытия", init_width_or_weight=0.40)
            dpg.add_table_column(label="Оператор", init_width_or_weight=0.25)

            for r in rows:
                msk_name = _clean_text(r.get("MSK") or "")
                with dpg.table_row():
                    dpg.add_selectable(
                        label=msk_name,
                        span_columns=True,
                        user_data=msk_name,
                        callback=lambda s, a, u: setattr(self, "selected_archive_msk", str(u)),
                    )
                    dpg.add_text(_clean_text(r.get("Close") or ""))
                    dpg.add_text(_clean_text(r.get("Operator") or ""))

    def _on_archive_restore(self, sender=None, app_data=None, user_data=None) -> None:
        if not self.selected_archive_msk:
            self.append_log("Выберите МСК в таблице архива для восстановления", "WARN")
            return
        msk = self.selected_archive_msk
        reopened = self.repo.rq.cancel_close_msk_rq({msk: {"MSK": msk}})
        if reopened.get(msk):
            self.append_log(f"МСК {msk} восстановлена из архива", "OK")
            self._on_archive_refresh()
            self.refresh_msk_list(test_rq=False)
        else:
            self.append_log(f"Не удалось восстановить МСК {msk}", "WARN")

    # ------------------------------------------------------------------
    # Окно настроек границ (SpektrOptionsFrame)
    # ------------------------------------------------------------------

    def open_options_window(self, sender=None, app_data=None, user_data=None) -> None:
        b = self.repo.load_borders()
        pos, size = _dialog_rect(0.42, 0.52, min_w=520, min_h=400, max_w=760, max_h=620)
        if not dpg.does_item_exist(WINDOW_OPTIONS_TAG):
            with dpg.window(
                label="Настройки границ отбраковки (Спектр)",
                tag=WINDOW_OPTIONS_TAG,
                width=size[0],
                height=size[1],
                pos=list(pos),
            ):
                ui_theme.section("Границы групп частоты настройки (F-Fном, Гц)")
                self._add_border_row("Группа I:", "sp_opt_g1_min", "sp_opt_g1_max", b.group_f_1_min, b.group_f_1_max, link_to="sp_opt_g2_min")
                self._add_border_row("Группа II:", "sp_opt_g2_min", "sp_opt_g2_max", b.group_f_2_min, b.group_f_2_max, link_to="sp_opt_g3_min")
                self._add_border_row("Группа III:", "sp_opt_g3_min", "sp_opt_g3_max", b.group_f_3_min, b.group_f_3_max, link_to="sp_opt_g4_min")
                self._add_border_row("Группа IV:", "sp_opt_g4_min", "sp_opt_g4_max", b.group_f_4_min, b.group_f_4_max)

                dpg.add_separator()
                ui_theme.section("Границы групп ТЧХ (ppm)")
                self._add_border_row("Группа А Fmin:", "sp_opt_ga_fmin_min", "sp_opt_ga_fmin_max", b.group_a_fmin_min, b.group_a_fmin_max, link_to="sp_opt_gb_fmin_min")
                self._add_border_row("Группа А Fmax:", "sp_opt_ga_fmax_min", "sp_opt_ga_fmax_max", b.group_a_fmax_min, b.group_a_fmax_max, link_max_to="sp_opt_gb_fmax_max")
                self._add_border_row("Группа Б (Fmin_min / Fmax_max):", "sp_opt_gb_fmin_min", "sp_opt_gb_fmax_max", b.group_b_fmin_min, b.group_b_fmax_max)

                dpg.add_separator()
                with dpg.group(horizontal=True):
                    dpg.add_button(label="Сохранить", width=115, callback=self._on_save_options)
                    dpg.add_button(
                        label="Сохранить и закрыть",
                        width=165,
                        callback=lambda: (self._on_save_options(), dpg.configure_item(WINDOW_OPTIONS_TAG, show=False)),
                    )
        else:
            dpg.configure_item(WINDOW_OPTIONS_TAG, width=size[0], height=size[1], pos=list(pos), show=True)
            dpg.focus_item(WINDOW_OPTIONS_TAG)

        ui_theme.bind(WINDOW_OPTIONS_TAG)
        _register_window(WINDOW_OPTIONS_TAG, "Настройки Спектр", self.open_options_window)

    @staticmethod
    def _add_border_row(
        title: str,
        tag_min: str,
        tag_max: str,
        val_min: float,
        val_max: float,
        link_to: str | None = None,
        link_max_to: str | None = None,
    ) -> None:
        with dpg.group(horizontal=True):
            # add_text не поддерживает width — выравниваем подпись пробелами
            dpg.add_text(f"{title:<32}")
            dpg.add_input_float(
                tag=tag_min,
                default_value=float(val_min),
                width=120,
                step=0,
                callback=(lambda s, a: dpg.set_value(link_max_to, a)) if link_max_to else None,
            )
            dpg.add_input_float(
                tag=tag_max,
                default_value=float(val_max),
                width=120,
                step=0,
                callback=(lambda s, a: dpg.set_value(link_to, a)) if link_to else None,
            )

    def _on_save_options(self, sender=None, app_data=None, user_data=None) -> None:
        ga_fmin_min = float(dpg.get_value("sp_opt_ga_fmin_min"))
        ga_fmax_max = float(dpg.get_value("sp_opt_ga_fmax_max"))
        borders = SpektrBorders(
            group_f_1_min=float(dpg.get_value("sp_opt_g1_min")),
            group_f_1_max=float(dpg.get_value("sp_opt_g1_max")),
            group_f_2_min=float(dpg.get_value("sp_opt_g2_min")),
            group_f_2_max=float(dpg.get_value("sp_opt_g2_max")),
            group_f_3_min=float(dpg.get_value("sp_opt_g3_min")),
            group_f_3_max=float(dpg.get_value("sp_opt_g3_max")),
            group_f_4_min=float(dpg.get_value("sp_opt_g4_min")),
            group_f_4_max=float(dpg.get_value("sp_opt_g4_max")),
            group_a_fmin_min=ga_fmin_min,
            group_a_fmin_max=float(dpg.get_value("sp_opt_ga_fmin_max")),
            group_a_fmax_min=float(dpg.get_value("sp_opt_ga_fmax_min")),
            group_a_fmax_max=ga_fmax_max,
            group_b_fmin_min=float(dpg.get_value("sp_opt_gb_fmin_min")),
            group_b_fmin_max=ga_fmin_min,
            group_b_fmax_min=ga_fmax_max,
            group_b_fmax_max=float(dpg.get_value("sp_opt_gb_fmax_max")),
        )
        self.repo.save_borders(borders)
        self.append_log("Границы отбраковки сохранены", "OK")


_controller: SpektrModuleController | None = None


def create_spektr_komplekt_window(dpg_ctx: Any = None) -> None:
    """Точка входа модуля Комплектация Спектр для Main_Menu.py и window_manager.py."""
    global _controller
    if _controller is None:
        _controller = SpektrModuleController()
    _controller.open_main_window()
