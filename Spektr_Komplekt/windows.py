"""Графический интерфейс DearPyGui модуля «Комплектация Спектр».

Реализует все окна MeasureJ2 (Opr.Spektr.Forms):
  - Главное окно подбора и управления МСК (SelectMSKForm)
  - Окно комплекта и блоков БР-1..БР-4 (KomplektFrame)
  - Окно просмотра и редактирования данных МСК (ViewDataFrame)
  - Окно списка частот фильтра (FreqViewFrame)
  - Окно добавления МСК из замеров (addMskFrame)
  - Окно загрузки сохранённого комплекта (LoadSpektrKomplektForm)
  - Окно архива списанных МСК (View_Msk_Archive)
  - Окно настройки границ отбраковки (SpektrOptionsFrame)
"""

from __future__ import annotations

import threading
import traceback
from datetime import datetime, timedelta
from typing import Any

import dearpygui.dearpygui as dpg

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
from Spektr_Komplekt.excel_export import export_komplekt_to_excel, export_psi_table_csv
from Spektr_Komplekt.komplekt import SpektrKomplekt
from Spektr_Komplekt.models import MskAddLookupResult, PsiNumbers, SpektrBorders
from Spektr_Komplekt.repository import SpektrRepository


def _screen_size() -> tuple[int, int]:
    try:
        from Temperature_Measure import _layout
        return _layout.screen_size()
    except Exception:
        return 1440, 900


def _register_window(tag: str, label: str, factory: Any) -> None:
    try:
        from window_manager import register, rebuild_menu
        register(tag, label, factory)
        rebuild_menu()
    except Exception:
        pass


class SpektrModuleController:
    """Контроллер состояния всех окон модуля «Комплектация Спектр»."""

    def __init__(self) -> None:
        self.repo = SpektrRepository()
        self.komplekt: SpektrKomplekt | None = None
        self.msk_items: list[dict[str, Any]] = []
        self.nom_list: list[str] = []
        self.search_matches: list[int] = []
        self.search_idx: int = -1
        self.selected_msk_idx: int = -1

        # Состояние дочернего окна ViewDataFrame
        self.view_msk: str = ""
        self.view_rows: list[dict[str, Any]] = []
        self.view_show_all: bool = False
        self.view_dirty: bool = False

        # Состояние окна addMskFrame
        self.add_lookup: MskAddLookupResult | None = None

        # Состояние окна KomplektFrame
        self.komplekt_view_mode: str = "Cn"  # "Cn" или "MSK"

        # Состояние окна LoadSpektrKomplektForm
        self.saved_komplekts: list[dict[str, Any]] = []
        self.selected_saved_id: str = ""

    # ------------------------------------------------------------------
    # Логирование
    # ------------------------------------------------------------------

    def append_log(self, text: str) -> None:
        ts = datetime.now().strftime("%H:%M:%S")
        line = f"[{ts}] {text}"
        print(f"[Spektr_Komplekt] {line}")
        if dpg.does_item_exist("sp_log_text"):
            current = dpg.get_value("sp_log_text") or ""
            updated = f"{current}\n{line}".strip()
            dpg.set_value("sp_log_text", updated)

    # ------------------------------------------------------------------
    # Главное окно (SelectMSKForm)
    # ------------------------------------------------------------------

    def open_main_window(self) -> None:
        if dpg.does_item_exist(WINDOW_MAIN_TAG):
            dpg.configure_item(WINDOW_MAIN_TAG, show=True)
            try:
                dpg.focus_item(WINDOW_MAIN_TAG)
            except Exception:
                pass
            _register_window(WINDOW_MAIN_TAG, "Комплектация Спектр", create_spektr_komplekt_window)
            return

        sw, sh = _screen_size()
        w = max(1120, min(1480, sw - 40))
        h = max(720, min(920, sh - 60))

        with dpg.window(
            label="Комплектация фильтров Спектр",
            tag=WINDOW_MAIN_TAG,
            width=w,
            height=h,
            pos=(20, 30),
            no_collapse=True,
        ):
            # Верхняя панель параметров комплекта
            with dpg.group(horizontal=True):
                dpg.add_text("Тип фильтра:")
                dpg.add_combo(
                    items=["Все"],
                    default_value="Все",
                    tag="sp_type_cmb",
                    width=110,
                    callback=self._on_type_changed,
                )
                dpg.add_button(label="Новый комплект", callback=self._on_new_komplekt)
                dpg.add_spacer(width=12)
                dpg.add_text("Тип:")
                dpg.add_text("--", tag="sp_komplekt_type_lbl", color=(125, 211, 252))
                dpg.add_spacer(width=12)
                dpg.add_text("ID:")
                dpg.add_input_text(tag="sp_edt_id", width=90, readonly=True)
                dpg.add_spacer(width=12)
                dpg.add_text("Серийный №:")
                dpg.add_input_text(
                    tag="sp_edt_serial",
                    width=160,
                    callback=self._on_serial_changed,
                )
                dpg.add_spacer(width=12)
                dpg.add_checkbox(
                    label="Показывать пустые МСК",
                    tag="sp_chk_blank",
                    default_value=False,
                    callback=lambda: self.refresh_msk_list(test_rq=False),
                )

            dpg.add_separator()

            # Панель поиска и счётчиков
            with dpg.group(horizontal=True):
                dpg.add_text("Поиск МСК:")
                dpg.add_input_text(
                    tag="sp_edt_search",
                    width=220,
                    on_enter=True,
                    callback=self._on_search_msk,
                )
                dpg.add_button(label="Найти", callback=self._on_search_msk)
                dpg.add_button(label="<", tag="sp_btn_search_prev", callback=self._on_search_prev, enabled=False)
                dpg.add_button(label=">", tag="sp_btn_search_next", callback=self._on_search_next, enabled=False)
                dpg.add_spacer(width=20)
                dpg.add_text("МСК: 0", tag="sp_cnt_msk")
                dpg.add_text(" | Резонаторов: 0", tag="sp_cnt_res")
                dpg.add_text(" | Номиналов: 0", tag="sp_cnt_nom")
                dpg.add_spacer(width=20)
                dpg.add_text("Номинал/код:", color=(148, 163, 184))
                dpg.add_text("—", tag="sp_lbl_nom_code", color=(253, 224, 71))

            dpg.add_separator()

            # Основная 2-колоночная область: список МСК слева + действия/журнал справа
            with dpg.group(horizontal=True):
                with dpg.child_window(width=520, height=-10, border=True):
                    dpg.add_text("Доступные МСК (двойной клик или кнопка открывает таблицу ПСИ)")
                    with dpg.group(horizontal=True):
                        dpg.add_button(label="Открыть МСК", callback=self._on_open_selected_msk)
                        dpg.add_button(label="Добавить МСК", callback=self.open_add_msk_window)
                        dpg.add_button(label="Удалить МСК", callback=self._on_delete_selected_msk)
                        dpg.add_button(label="Обновить", callback=lambda: self.refresh_msk_list(test_rq=False))
                        dpg.add_button(label="Очистить и проверить RQ", callback=lambda: self.refresh_msk_list(test_rq=True))
                    dpg.add_separator()
                    dpg.add_listbox(
                        items=[],
                        tag="sp_msk_listbox",
                        width=-1,
                        num_items=26,
                        callback=self._on_msk_selected,
                    )

                with dpg.child_window(width=-1, height=-10, border=True):
                    dpg.add_text("Операции с комплектом и учёт RQ", color=(186, 230, 253))
                    with dpg.group(horizontal=True):
                        dpg.add_button(label="Подобрать комплект", tag="sp_btn_work", callback=self._on_work_full)
                        dpg.add_button(label="Доподбор пустых", tag="sp_btn_work_empty", callback=self._on_work_empty)
                        dpg.add_button(label="Просмотр комплекта", callback=self.open_komplekt_window)
                        dpg.add_button(label="Список частот", callback=self.open_freq_window)
                    with dpg.group(horizontal=True):
                        dpg.add_button(label="Сохранить комплект", callback=self._on_save_komplekt)
                        dpg.add_button(label="Загрузить комплект", callback=self.open_load_window)
                        dpg.add_button(label="Удалить комплект", callback=self._on_delete_komplekt)
                    with dpg.group(horizontal=True):
                        dpg.add_button(label="Списать в RQ", callback=self._on_write_rq)
                        dpg.add_button(label="Отменить списание RQ", callback=self._on_cancel_rq)
                        dpg.add_button(label="Архив МСК", callback=self.open_archive_window)
                        dpg.add_button(label="Настройки границ", callback=self.open_options_window)

                    dpg.add_separator()
                    dpg.add_text("Журнал операций")
                    dpg.add_input_text(
                        tag="sp_log_text",
                        multiline=True,
                        readonly=True,
                        width=-1,
                        height=-1,
                    )

        _register_window(WINDOW_MAIN_TAG, "Комплектация Спектр", create_spektr_komplekt_window)
        self._bootstrap_initial_data()

    def _bootstrap_initial_data(self) -> None:
        def _worker() -> None:
            try:
                types = self.repo.get_spektr_list()
                if dpg.does_item_exist("sp_type_cmb"):
                    dpg.configure_item("sp_type_cmb", items=types)
                    dpg.set_value("sp_type_cmb", "Все")
                self.refresh_msk_list(test_rq=False)
                self.append_log("Модуль «Комплектация Спектр» готов к работе")
            except Exception as exc:
                self.append_log(f"Ошибка инициализации БД: {exc}")
                traceback.print_exc()

        threading.Thread(target=_worker, daemon=True).start()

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
                labels = [item["label"] for item in self.msk_items]
                if dpg.does_item_exist("sp_msk_listbox"):
                    dpg.configure_item("sp_msk_listbox", items=labels)
                counts = res["counts"]
                if dpg.does_item_exist("sp_cnt_msk"):
                    dpg.set_value("sp_cnt_msk", f"МСК: {counts['MSK']}")
                    dpg.set_value("sp_cnt_res", f" | Резонаторов: {counts['Resonator']}")
                    dpg.set_value("sp_cnt_nom", f" | Номиналов: {counts['Nominal']}")
            except Exception as exc:
                self.append_log(f"Ошибка загрузки списка МСК: {exc}")
                traceback.print_exc()

        threading.Thread(target=_worker, daemon=True).start()

    def _on_type_changed(self, sender=None, app_data=None) -> None:
        self.refresh_msk_list(test_rq=False)

    def _on_serial_changed(self, sender=None, app_data=None) -> None:
        if self.komplekt is not None:
            self.komplekt.add_serial(str(app_data or ""))

    def _on_msk_selected(self, sender=None, app_data=None) -> None:
        label = str(app_data or "")
        for idx, item in enumerate(self.msk_items):
            if item["label"] == label:
                self.selected_msk_idx = idx
                if "*" in label:
                    def _load_code(msk_name: str = item["msk"]) -> None:
                        code = self.repo.rq.get_nominal_code(msk_name)
                        if dpg.does_item_exist("sp_lbl_nom_code"):
                            dpg.set_value("sp_lbl_nom_code", code or "—")
                    threading.Thread(target=_load_code, daemon=True).start()
                else:
                    if dpg.does_item_exist("sp_lbl_nom_code"):
                        dpg.set_value("sp_lbl_nom_code", item.get("nom_code") or "—")
                break

    def _on_search_msk(self, sender=None, app_data=None) -> None:
        query = (dpg.get_value("sp_edt_search") or "").strip().lower()
        if not query:
            return
        self.search_matches = [
            idx for idx, item in enumerate(self.msk_items)
            if query in item["label"].lower()
        ]
        if not self.search_matches:
            self.append_log(f"МСК по запросу '{query}' не найдены")
            dpg.configure_item("sp_btn_search_prev", enabled=False)
            dpg.configure_item("sp_btn_search_next", enabled=False)
            return
        self.search_idx = 0
        self._select_search_match()

    def _on_search_prev(self) -> None:
        if self.search_idx > 0:
            self.search_idx -= 1
            self._select_search_match()

    def _on_search_next(self) -> None:
        if self.search_idx + 1 < len(self.search_matches):
            self.search_idx += 1
            self._select_search_match()

    def _select_search_match(self) -> None:
        idx = self.search_matches[self.search_idx]
        item = self.msk_items[idx]
        self.selected_msk_idx = idx
        if dpg.does_item_exist("sp_msk_listbox"):
            dpg.set_value("sp_msk_listbox", item["label"])
        dpg.configure_item("sp_btn_search_prev", enabled=self.search_idx > 0)
        dpg.configure_item("sp_btn_search_next", enabled=self.search_idx + 1 < len(self.search_matches))

    def _on_new_komplekt(self) -> None:
        sel = str(dpg.get_value("sp_type_cmb") or "Все")
        if sel == "Все":
            self.refresh_msk_list(test_rq=False)
            dpg.set_value("sp_komplekt_type_lbl", "--")
            self.append_log("Выберите конкретный тип фильтра (1–15) для создания комплекта")
            return

        def _worker() -> None:
            try:
                ftype = int(sel)
                self.komplekt = SpektrKomplekt(filter_type=ftype, repo=self.repo)
                dpg.set_value("sp_komplekt_type_lbl", str(ftype))
                dpg.set_value("sp_edt_id", "")
                dpg.set_value("sp_edt_serial", "")
                dpg.set_value("sp_log_text", "")
                self.append_log("Создан новый комплект")
                self.append_log(f"Тип комплекта — {ftype}")
                self.refresh_msk_list(filter_type=str(ftype), test_rq=False)
            except Exception as exc:
                self.append_log(f"Ошибка создания комплекта: {exc}")

        threading.Thread(target=_worker, daemon=True).start()

    def _make_block_for_nominal(self, komplekt_type: str, nominal: str) -> None:
        assert self.komplekt is not None
        pair = self.repo.get_join_blocks(komplekt_type, nominal)
        self.append_log(f"Номера блоков {nominal}")
        if len(pair) > 1:
            for idx_r, res in enumerate(pair[:2], start=1):
                if res:
                    self.append_log(f"  {idx_r}: {res.get('N')}  МСК {res.get('MSK')}")
                else:
                    self.append_log(f"  {idx_r}: -------  МСК --------")
            self.komplekt.add_block_data(pair, nominal)
        else:
            self.append_log(f"  Номера для номинала {nominal} не найдены")

    def _on_work_full(self) -> None:
        if self.komplekt is None:
            self.append_log("Сначала создайте или загрузите комплект")
            return

        def _worker() -> None:
            assert self.komplekt is not None
            self.append_log("Запущен подбор блоков для комплекта...")
            missing = self.repo.test_nominals(self.komplekt.freq_list, self.nom_list)
            if missing:
                self.append_log(f"Отсутствует номиналов — {len(missing)}: {', '.join(missing)}")
            for nom in list(self.nom_list):
                self._make_block_for_nominal(str(self.komplekt.type), nom)
            self.append_log("Комплектовка завершена.")
            if dpg.does_item_exist(WINDOW_KOMPLEKT_TAG):
                self._populate_komplekt_tables()

        threading.Thread(target=_worker, daemon=True).start()

    def _on_work_empty(self) -> None:
        if self.komplekt is None:
            self.append_log("Сначала создайте или загрузите комплект")
            return

        def _worker() -> None:
            assert self.komplekt is not None
            self.append_log("Запущен доподбор пустых позиций комплекта...")
            empty_positions = self.komplekt.get_empty_positions()
            for slot in empty_positions:
                self._make_block_for_nominal(str(self.komplekt.type), slot["Freq"])
            self.append_log("Доподбор завершен.")
            if dpg.does_item_exist(WINDOW_KOMPLEKT_TAG):
                self._populate_komplekt_tables()

        threading.Thread(target=_worker, daemon=True).start()

    def _on_save_komplekt(self) -> None:
        if self.komplekt is None:
            self.append_log("Нет активного комплекта для сохранения")
            return
        serial = str(dpg.get_value("sp_edt_serial") or "").strip()

        def _worker() -> None:
            assert self.komplekt is not None
            self.komplekt.add_serial(serial)
            if self.komplekt.save():
                kid = self.komplekt.get_id()
                dpg.set_value("sp_edt_id", kid)
                self.append_log(f"Комплект тип {self.komplekt.type} ID {kid} сохранён")
                self.refresh_msk_list(filter_type=str(self.komplekt.type), test_rq=False)
                self._write_msk_rq_internal()

        threading.Thread(target=_worker, daemon=True).start()

    def _write_msk_rq_internal(self) -> None:
        if self.komplekt is None or self.komplekt.get_id() == "0":
            return
        msk_list = self.komplekt.get_msk_list()
        self.append_log("Список МСК для списания:")
        for info in msk_list.values():
            self.append_log(f"  {info['MSK']} ...... {info['Count']} шт.")
        self.append_log("Списание блоков МСК в RQ...")
        written = self.komplekt.blocks_to_rq()
        for info in written.values():
            self.append_log(f"  Списано: {info['MSK']} ({info['Count']} шт.)")
        closed_map = self.repo.rq.test_msk_rq(msk_list)
        any_closed = False
        for msk_name, is_closed in closed_map.items():
            if is_closed:
                any_closed = True
                self.append_log(f"МСК {msk_name} ...... Списана в архив")
        if not any_closed:
            self.append_log("Законченные МСК отсутствуют")

    def _on_write_rq(self) -> None:
        if self.komplekt is None or self.komplekt.get_id() == "0":
            self.append_log("Сначала сохраните комплект в БД")
            return
        threading.Thread(target=self._write_msk_rq_internal, daemon=True).start()

    def _cancel_write_rq_internal(self, msk_list: dict[str, dict[str, Any]], kid: str) -> None:
        self.append_log(f"Отмена списания блоков комплект № {kid}")
        if self.komplekt is not None:
            self.komplekt.blocks_to_rq_cancel()
        else:
            self.repo.rq.cancel_blocks_write(msk_list, kid)
        reopened = self.repo.rq.cancel_close_msk_rq(msk_list)
        for msk_name, ok in reopened.items():
            if ok:
                self.append_log(f"МСК {msk_name} ...... Восстановлена")
        self.append_log("Отмена списания завершена")

    def _on_cancel_rq(self) -> None:
        if self.komplekt is None or self.komplekt.get_id() == "0":
            self.append_log("Нет сохранённого комплекта для отмены RQ")
            return
        msk_list = self.komplekt.get_msk_list()
        kid = self.komplekt.get_id()
        threading.Thread(
            target=lambda: self._cancel_write_rq_internal(msk_list, kid),
            daemon=True,
        ).start()

    def _on_delete_komplekt(self) -> None:
        if self.komplekt is None:
            return

        def _worker() -> None:
            assert self.komplekt is not None
            kid = self.komplekt.get_id()
            self.komplekt.delete()
            if kid != "0":
                self.append_log(f"Удалены данные комплекта ID {kid}")
            else:
                self.append_log("Очищены данные несохранённого комплекта")
            dpg.set_value("sp_edt_id", "")
            dpg.set_value("sp_komplekt_type_lbl", "--")
            dpg.set_value("sp_edt_serial", "")
            self.refresh_msk_list(test_rq=False)

        threading.Thread(target=_worker, daemon=True).start()

    def _on_open_selected_msk(self) -> None:
        if not (0 <= self.selected_msk_idx < len(self.msk_items)):
            self.append_log("Выберите МСК из списка")
            return
        msk = self.msk_items[self.selected_msk_idx]["msk"]
        self.open_view_data_window(msk)

    def _on_delete_selected_msk(self) -> None:
        if not (0 <= self.selected_msk_idx < len(self.msk_items)):
            self.append_log("Выберите МСК для удаления")
            return
        msk = self.msk_items[self.selected_msk_idx]["msk"]

        def _worker() -> None:
            self.repo.delete_msk(msk)
            self.append_log(f"МСК {msk} удалена")
            self.refresh_msk_list(test_rq=False)

        threading.Thread(target=_worker, daemon=True).start()

    # ------------------------------------------------------------------
    # Окно комплекта и блоков БР-1..БР-4 (KomplektFrame)
    # ------------------------------------------------------------------

    def open_komplekt_window(self) -> None:
        if self.komplekt is None or not self.komplekt.blocks:
            self.append_log("Комплект не сформирован или пуст")
            return

        if dpg.does_item_exist(WINDOW_KOMPLEKT_TAG):
            dpg.configure_item(WINDOW_KOMPLEKT_TAG, show=True)
            dpg.focus_item(WINDOW_KOMPLEKT_TAG)
            self._populate_komplekt_tables()
            return

        with dpg.window(
            label=f"Комплект Спектр (тип {self.komplekt.type})",
            tag=WINDOW_KOMPLEKT_TAG,
            width=1120,
            height=680,
            pos=(80, 60),
        ):
            with dpg.group(horizontal=True):
                dpg.add_button(
                    label="Режим: Cп / МСК",
                    tag="sp_kmpl_mode_btn",
                    callback=self._on_toggle_komplekt_mode,
                )
                dpg.add_button(label="Сохранить", callback=self._on_save_komplekt)
                dpg.add_button(label="Экспорт в Excel", callback=self._on_export_excel)
                dpg.add_text("Режим: Номера и Cп", tag="sp_kmpl_mode_lbl", color=(148, 163, 184))

            dpg.add_separator()
            with dpg.tab_bar(tag="sp_br_tabs"):
                for br_idx in range(1, 5):
                    with dpg.tab(label=f"БР-{br_idx}"):
                        dpg.add_group(tag=f"sp_br_container_{br_idx}")

        _register_window(WINDOW_KOMPLEKT_TAG, "Комплект Спектр (БР1-БР4)", self.open_komplekt_window)
        self._populate_komplekt_tables()

    def _on_toggle_komplekt_mode(self) -> None:
        self.komplekt_view_mode = "MSK" if self.komplekt_view_mode == "Cn" else "Cn"
        lbl = "Режим: МСК и примечания" if self.komplekt_view_mode == "MSK" else "Режим: Номера и Cп"
        if dpg.does_item_exist("sp_kmpl_mode_lbl"):
            dpg.set_value("sp_kmpl_mode_lbl", lbl)
        self._populate_komplekt_tables()

    def _on_export_excel(self) -> None:
        if self.komplekt is None:
            return
        try:
            out_path = export_komplekt_to_excel(self.komplekt)
            self.append_log(f"Ведомость комплекта выгружена в Excel: {out_path}")
        except Exception as exc:
            self.append_log(f"Ошибка экспорта Excel: {exc}")

    def _populate_komplekt_tables(self) -> None:
        if self.komplekt is None:
            return
        for br_idx in range(1, 5):
            container = f"sp_br_container_{br_idx}"
            if not dpg.does_item_exist(container):
                continue
            dpg.delete_item(container, children_only=True)
            rows = self.komplekt.get_br(br_idx)

            with dpg.table(
                parent=container,
                header_row=True,
                borders_innerH=True,
                borders_outerH=True,
                borders_innerV=True,
                borders_outerV=True,
                row_background=True,
            ):
                if self.komplekt_view_mode == "Cn":
                    cols = ("Поз.", "f ном, кГц", "Резонатор 1", "Cп1, пФ", "Гр.1", "Резонатор 2", "Cп2, пФ", "Гр.2")
                else:
                    cols = ("Поз.", "f ном, кГц", "Резонатор 1", "МСК 1", "Прим. 1", "Резонатор 2", "МСК 2", "Прим. 2")
                for c in cols:
                    dpg.add_table_column(label=c)

                for slot in rows:
                    pos = str(slot.get("Position") or "")
                    exists = bool(slot.get("Exist"))
                    b1 = slot.get("Blok1")
                    b2 = slot.get("Blok2")
                    with dpg.table_row() as row_id:
                        if not exists:
                            dpg.highlight_table_row(dpg.get_item_parent(row_id), 0, COLOR_SLOT_UNUSED)
                        dpg.add_text(pos if exists else f"{pos} (-)")
                        dpg.add_text(str(slot.get("Freq") or ""))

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
                            dpg.add_text(str(b1.get("MSK") or "") if b1 else "")
                            dpg.add_text(str(b1.get("Note") or "") if b1 else "")
                            dpg.add_text(str(b2.get("N") or "") if b2 else "")
                            dpg.add_text(str(b2.get("MSK") or "") if b2 else "")
                            dpg.add_text(str(b2.get("Note") or "") if b2 else "")

                        # Цветовой индикатор заполненности пары
                        if exists:
                            if b1 and b2:
                                color = COLOR_PAIR_OK
                            elif b1 or b2:
                                color = COLOR_PAIR_WARN
                            else:
                                color = COLOR_PAIR_MISSING
                            try:
                                tbl = dpg.get_item_parent(row_id)
                                row_children = dpg.get_item_children(tbl, 1) or []
                                row_idx = row_children.index(row_id)
                                dpg.highlight_table_row(tbl, row_idx, color)
                            except Exception:
                                pass

    def _on_edit_slot_n(self, sender, app_data, user_data) -> None:
        if self.komplekt is None:
            return
        pos, block_key = user_data
        new_n = str(app_data or "").strip()
        if not new_n:
            return
        ok = self.komplekt.change_resonator(new_n, pos, block_key)
        if ok:
            self.append_log(f"Заменён резонатор на позиции {pos} ({block_key}) -> № {new_n}")
        else:
            self.append_log(f"Резонатор № {new_n} не найден в таблице Спектр")
        self._populate_komplekt_tables()

    def _on_edit_slot_cn(self, sender, app_data, user_data) -> None:
        if self.komplekt is None:
            return
        pos, block_key = user_data
        slot = self.komplekt.blocks.get(str(pos))
        if slot and slot.get(block_key):
            slot[block_key]["Cn"] = str(app_data or "").strip()
            self.append_log(f"Изменена емкость Cn позиции {pos} ({block_key}) -> {slot[block_key]['Cn']} пФ")

    # ------------------------------------------------------------------
    # Окно данных ПСИ для МСК (ViewDataFrame)
    # ------------------------------------------------------------------

    def open_view_data_window(self, msk: str) -> None:
        self.view_msk = msk
        self.view_dirty = False
        is_exist = not self.view_show_all
        self.view_rows = self.repo.load_number_data(msk, n=None, is_exist=is_exist)

        if not dpg.does_item_exist(WINDOW_VIEW_DATA_TAG):
            with dpg.window(
                label=f"Данные МСК: {msk}",
                tag=WINDOW_VIEW_DATA_TAG,
                width=920,
                height=620,
                pos=(120, 80),
            ):
                with dpg.group(horizontal=True):
                    dpg.add_button(
                        label="Сохранить изменения",
                        tag="sp_vd_save_btn",
                        callback=self._on_view_data_save,
                        enabled=False,
                    )
                    dpg.add_button(label="Удалить выбранную строку", callback=self._on_view_data_delete_row)
                    dpg.add_button(label="Экспорт CSV", callback=self._on_view_data_export)
                    dpg.add_checkbox(
                        label="Показывать все резонаторы",
                        tag="sp_vd_chk_all",
                        default_value=self.view_show_all,
                        callback=self._on_view_data_toggle_all,
                    )
                dpg.add_separator()
                dpg.add_text("", tag="sp_vd_status_lbl", color=(148, 163, 184))
                dpg.add_child_window(tag="sp_vd_table_host", width=-1, height=-1, border=False)
        else:
            dpg.configure_item(WINDOW_VIEW_DATA_TAG, label=f"Данные МСК: {msk}", show=True)
            dpg.focus_item(WINDOW_VIEW_DATA_TAG)

        _register_window(WINDOW_VIEW_DATA_TAG, "Данные МСК (Спектр)", lambda: self.open_view_data_window(self.view_msk))
        self._render_view_data_table()

    def _render_view_data_table(self) -> None:
        host = "sp_vd_table_host"
        if not dpg.does_item_exist(host):
            return
        dpg.delete_item(host, children_only=True)
        if dpg.does_item_exist("sp_vd_save_btn"):
            dpg.configure_item("sp_vd_save_btn", enabled=self.view_dirty)
        if dpg.does_item_exist("sp_vd_status_lbl"):
            dpg.set_value("sp_vd_status_lbl", f"МСК: {self.view_msk} | Строк: {len(self.view_rows)}")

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
        ):
            headers = ("Выбр.", "N", "F-Fном, Гц", "R, Ohm", "dR, Ohm", "Fmax, ppm", "Fmin, ppm", "Группа F", "Группа ТЧХ")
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
                        width=95,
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

    def _on_view_data_delete_row(self) -> None:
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

    def _on_view_data_save(self) -> None:
        self._persist_view_data()
        self.append_log(f"Сохранены изменения данных ПСИ для МСК {self.view_msk}")

    def _on_view_data_toggle_all(self, sender, app_data) -> None:
        self.view_show_all = bool(app_data)
        self.view_rows = self.repo.load_number_data(self.view_msk, n=None, is_exist=not self.view_show_all)
        self._render_view_data_table()

    def _on_view_data_export(self) -> None:
        path = export_psi_table_csv(self.view_msk, self.view_rows)
        self.append_log(f"Таблица МСК {self.view_msk} выгружена: {path}")

    # ------------------------------------------------------------------
    # Окно списка частот фильтра (FreqViewFrame)
    # ------------------------------------------------------------------

    def open_freq_window(self) -> None:
        ftype = str(dpg.get_value("sp_type_cmb") or "Все") if dpg.does_item_exist("sp_type_cmb") else "Все"
        freq_rows = self.repo.get_freq_list(ftype)
        labels = [f"{r['Position']} : {r['Freq']} кГц" for r in freq_rows]

        if not dpg.does_item_exist(WINDOW_FREQ_TAG):
            with dpg.window(
                label="Список частот",
                tag=WINDOW_FREQ_TAG,
                width=320,
                height=560,
                pos=(560, 80),
            ):
                dpg.add_text(f"Тип фильтра: {ftype}", tag="sp_freq_type_lbl")
                dpg.add_listbox(
                    items=labels,
                    tag="sp_freq_listbox",
                    width=-1,
                    num_items=24,
                    callback=self._on_freq_selected,
                )
        else:
            dpg.set_value("sp_freq_type_lbl", f"Тип фильтра: {ftype}")
            dpg.configure_item("sp_freq_listbox", items=labels)
            dpg.configure_item(WINDOW_FREQ_TAG, show=True)
            dpg.focus_item(WINDOW_FREQ_TAG)

        _register_window(WINDOW_FREQ_TAG, "Список частот (Спектр)", self.open_freq_window)

    def _on_freq_selected(self, sender, app_data) -> None:
        text_val = str(app_data or "")
        if ":" not in text_val:
            return
        freq_part = text_val.split(":", 1)[1].replace("кГц", "").strip()
        ftype = str(dpg.get_value("sp_type_cmb") or "Все")
        self.refresh_msk_list(filter_type=ftype, freq=freq_part, test_rq=False)

    # ------------------------------------------------------------------
    # Окно добавления МСК (addMskFrame)
    # ------------------------------------------------------------------

    def open_add_msk_window(self) -> None:
        if not dpg.does_item_exist(WINDOW_ADD_MSK_TAG):
            with dpg.window(
                label="Добавление МСК в Спектр",
                tag=WINDOW_ADD_MSK_TAG,
                width=640,
                height=500,
                pos=(220, 110),
            ):
                with dpg.group(horizontal=True):
                    dpg.add_text("Номер МСК:")
                    dpg.add_input_text(tag="sp_add_msk_name", width=180, on_enter=True, callback=self._on_add_msk_lookup)
                    dpg.add_button(label="Найти", callback=self._on_add_msk_lookup)
                with dpg.group(horizontal=True):
                    dpg.add_text("ID замера:")
                    dpg.add_combo(items=[], tag="sp_add_mid_cmb", width=160, callback=self._on_add_mid_selected)
                    dpg.add_input_text(tag="sp_add_mid_edt", width=120, on_enter=True, callback=self._on_add_mid_manual)
                dpg.add_separator()
                dpg.add_input_text(tag="sp_add_msk_info", multiline=True, readonly=True, width=-1, height=320)
                with dpg.group(horizontal=True):
                    dpg.add_button(
                        label="Сохранить МСК",
                        tag="sp_add_save_btn",
                        enabled=False,
                        callback=self._on_add_msk_save,
                    )
                    dpg.add_button(
                        label="Закрыть",
                        callback=lambda: dpg.configure_item(WINDOW_ADD_MSK_TAG, show=False),
                    )
        else:
            dpg.configure_item(WINDOW_ADD_MSK_TAG, show=True)
            dpg.focus_item(WINDOW_ADD_MSK_TAG)

        _register_window(WINDOW_ADD_MSK_TAG, "Добавление МСК (Спектр)", self.open_add_msk_window)

    def _on_add_msk_lookup(self) -> None:
        msk_name = str(dpg.get_value("sp_add_msk_name") or "").strip()
        if not msk_name:
            return

        def _worker() -> None:
            lookup = self.repo.lookup_msk_for_add(msk_name)
            self.add_lookup = lookup
            if dpg.does_item_exist("sp_add_mid_cmb"):
                dpg.configure_item("sp_add_mid_cmb", items=lookup.measure_ids)
                if lookup.selected_measure_id:
                    dpg.set_value("sp_add_mid_cmb", lookup.selected_measure_id)
                    dpg.set_value("sp_add_mid_edt", lookup.selected_measure_id)
            self._render_add_msk_summary(lookup)

        threading.Thread(target=_worker, daemon=True).start()

    def _on_add_mid_selected(self, sender, app_data) -> None:
        mid = str(app_data or "").strip()
        dpg.set_value("sp_add_mid_edt", mid)
        self._refresh_add_msk_with_mid(mid)

    def _on_add_mid_manual(self, sender, app_data) -> None:
        self._refresh_add_msk_with_mid(str(app_data or "").strip())

    def _refresh_add_msk_with_mid(self, mid: str) -> None:
        msk_name = str(dpg.get_value("sp_add_msk_name") or "").strip()
        if not msk_name or not mid:
            return

        def _worker() -> None:
            lookup = self.repo.lookup_msk_for_add(msk_name, measure_id=mid)
            self.add_lookup = lookup
            self._render_add_msk_summary(lookup)

        threading.Thread(target=_worker, daemon=True).start()

    def _render_add_msk_summary(self, lookup: MskAddLookupResult) -> None:
        lines = [
            f"МСК: {lookup.msk_name}  Код ({lookup.msk_code})",
            f"Номенклатура: {lookup.nom_name}  Код ({lookup.nom_code})  Номинал: {lookup.nominal} кГц",
            f"Номера маркировки: {lookup.marker_begin}...{lookup.marker_end}",
            f"Идентификатор замера #: {lookup.selected_measure_id}",
            f"Спецификация замера: {lookup.spc_name}  Код ({lookup.spc_code})",
            f"Годные номера ({len(lookup.good_numbers)} шт.): {' '.join(lookup.good_numbers)}",
            f"Остаток в накопителе RQ (код 100): {lookup.count_100} шт.",
        ]
        if lookup.already_in_spektr:
            lines.append("ВНИМАНИЕ: МСК уже присутствует в Spektr_MSK.")
        if lookup.count_100 <= 0:
            lines.append("ВНИМАНИЕ: Резонаторы отсутствуют в накопителе RQ.")
        if dpg.does_item_exist("sp_add_msk_info"):
            dpg.set_value("sp_add_msk_info", "\n".join(lines))
        if dpg.does_item_exist("sp_add_save_btn"):
            can_save = bool(lookup.selected_measure_id and lookup.count_100 > 0 and not lookup.already_in_spektr)
            dpg.configure_item("sp_add_save_btn", enabled=can_save)

    def _on_add_msk_save(self) -> None:
        if self.add_lookup is None:
            return
        lookup = self.add_lookup
        msg = self.repo.save_msk_to_spektr(lookup)
        self.append_log(f"{msg}: {lookup.msk_name}")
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

    def open_load_window(self) -> None:
        if not dpg.does_item_exist(WINDOW_LOAD_TAG):
            with dpg.window(
                label="Загрузка сохранённого комплекта",
                tag=WINDOW_LOAD_TAG,
                width=680,
                height=460,
                pos=(240, 120),
            ):
                with dpg.group(horizontal=True):
                    dpg.add_button(label="Загрузить выбранный", callback=self._on_load_selected_komplekt)
                    dpg.add_button(label="Удалить выбранный", callback=self._on_delete_selected_saved)
                    dpg.add_button(label="Обновить", callback=self._refresh_saved_komplekts_table)
                dpg.add_separator()
                dpg.add_child_window(tag="sp_load_table_host", width=-1, height=-1, border=False)
        else:
            dpg.configure_item(WINDOW_LOAD_TAG, show=True)
            dpg.focus_item(WINDOW_LOAD_TAG)

        _register_window(WINDOW_LOAD_TAG, "Загрузка комплекта (Спектр)", self.open_load_window)
        self._refresh_saved_komplekts_table()

    def _refresh_saved_komplekts_table(self) -> None:
        self.saved_komplekts = self.repo.get_spektr_id_list()
        host = "sp_load_table_host"
        if not dpg.does_item_exist(host):
            return
        dpg.delete_item(host, children_only=True)
        with dpg.table(
            parent=host,
            header_row=True,
            borders_innerH=True,
            borders_outerH=True,
            borders_innerV=True,
            borders_outerV=True,
            row_background=True,
            scrollY=True,
        ):
            for col in ("Выбор", "ID", "Номер комплекта", "Дата", "Серийный номер"):
                dpg.add_table_column(label=col)
            for r in self.saved_komplekts:
                kid = str(r.get("ID") or "")
                with dpg.table_row():
                    dpg.add_selectable(
                        label=f"Выбрать {kid}",
                        span_columns=False,
                        user_data=kid,
                        callback=lambda s, a, u: setattr(self, "selected_saved_id", str(u)),
                    )
                    dpg.add_text(kid)
                    dpg.add_text(str(r.get("Type") or ""))
                    dpg.add_text(str(r.get("DateTime") or ""))
                    dpg.add_text(str(r.get("Serial_N") or ""))

    def _on_load_selected_komplekt(self) -> None:
        if not self.selected_saved_id:
            self.append_log("Выберите комплект в таблице загрузки")
            return
        kid = self.selected_saved_id

        def _worker() -> None:
            self.komplekt = SpektrKomplekt(komplekt_id=kid, repo=self.repo)
            dpg.set_value("sp_edt_id", self.komplekt.get_id())
            dpg.set_value("sp_komplekt_type_lbl", str(self.komplekt.type))
            dpg.set_value("sp_edt_serial", self.komplekt.serial_n)
            self.append_log(f"Загружен комплект ID {kid} (тип {self.komplekt.type})")
            dpg.configure_item(WINDOW_LOAD_TAG, show=False)

        threading.Thread(target=_worker, daemon=True).start()

    def _on_delete_selected_saved(self) -> None:
        if not self.selected_saved_id:
            return
        kid = self.selected_saved_id

        def _worker() -> None:
            temp_k = SpektrKomplekt(komplekt_id=kid, repo=self.repo)
            msk_list = temp_k.delete()
            self.append_log(f"Удалены данные комплекта {kid}, списание МСК отменено")
            self._cancel_write_rq_internal(msk_list, kid)
            self.selected_saved_id = ""
            self._refresh_saved_komplekts_table()
            self.refresh_msk_list(test_rq=False)

        threading.Thread(target=_worker, daemon=True).start()

    # ------------------------------------------------------------------
    # Окно архива списанных МСК (View_Msk_Archive)
    # ------------------------------------------------------------------

    def open_archive_window(self) -> None:
        today = datetime.now().strftime("%Y-%m-%d")
        month_ago = (datetime.now() - timedelta(days=30)).strftime("%Y-%m-%d")

        if not dpg.does_item_exist(WINDOW_ARCHIVE_TAG):
            with dpg.window(
                label="Архив списанных МСК",
                tag=WINDOW_ARCHIVE_TAG,
                width=520,
                height=480,
                pos=(280, 120),
            ):
                with dpg.group(horizontal=True):
                    dpg.add_text("С:")
                    dpg.add_input_text(tag="sp_arch_begin", default_value=month_ago, width=120)
                    dpg.add_text("По:")
                    dpg.add_input_text(tag="sp_arch_end", default_value=today, width=120)
                    dpg.add_button(label="Показать", callback=self._on_archive_refresh)
                dpg.add_separator()
                dpg.add_listbox(items=[], tag="sp_arch_listbox", width=-1, num_items=20)
        else:
            dpg.configure_item(WINDOW_ARCHIVE_TAG, show=True)
            dpg.focus_item(WINDOW_ARCHIVE_TAG)

        _register_window(WINDOW_ARCHIVE_TAG, "Архив МСК (Спектр)", self.open_archive_window)
        self._on_archive_refresh()

    def _on_archive_refresh(self) -> None:
        b = str(dpg.get_value("sp_arch_begin") or "").strip()
        e_raw = str(dpg.get_value("sp_arch_end") or "").strip()
        try:
            e_dt = (datetime.strptime(e_raw, "%Y-%m-%d") + timedelta(days=1)).strftime("%Y-%m-%d")
        except Exception:
            e_dt = e_raw
        rows = self.repo.rq.get_close_msk_by_date(b, e_dt)
        items = [f"{r['MSK']} ({r['Close']})" for r in rows]
        if dpg.does_item_exist("sp_arch_listbox"):
            dpg.configure_item("sp_arch_listbox", items=items)

    # ------------------------------------------------------------------
    # Окно настроек границ (SpektrOptionsFrame)
    # ------------------------------------------------------------------

    def open_options_window(self) -> None:
        b = self.repo.load_borders()
        if not dpg.does_item_exist(WINDOW_OPTIONS_TAG):
            with dpg.window(
                label="Настройки границ отбраковки (Спектр)",
                tag=WINDOW_OPTIONS_TAG,
                width=540,
                height=440,
                pos=(300, 140),
            ):
                dpg.add_text("Границы групп частоты настройки (F-Fном, Гц)", color=(186, 230, 253))
                self._add_border_row("Группа I:", "sp_opt_g1_min", "sp_opt_g1_max", b.group_f_1_min, b.group_f_1_max, link_to="sp_opt_g2_min")
                self._add_border_row("Группа II:", "sp_opt_g2_min", "sp_opt_g2_max", b.group_f_2_min, b.group_f_2_max, link_to="sp_opt_g3_min")
                self._add_border_row("Группа III:", "sp_opt_g3_min", "sp_opt_g3_max", b.group_f_3_min, b.group_f_3_max, link_to="sp_opt_g4_min")
                self._add_border_row("Группа IV:", "sp_opt_g4_min", "sp_opt_g4_max", b.group_f_4_min, b.group_f_4_max)

                dpg.add_separator()
                dpg.add_text("Границы групп ТЧХ (ppm)", color=(186, 230, 253))
                self._add_border_row("Группа А Fmin:", "sp_opt_ga_fmin_min", "sp_opt_ga_fmin_max", b.group_a_fmin_min, b.group_a_fmin_max, link_to="sp_opt_gb_fmin_min")
                self._add_border_row("Группа А Fmax:", "sp_opt_ga_fmax_min", "sp_opt_ga_fmax_max", b.group_a_fmax_min, b.group_a_fmax_max, link_max_to="sp_opt_gb_fmax_max")
                self._add_border_row("Группа Б (Fmin_min / Fmax_max):", "sp_opt_gb_fmin_min", "sp_opt_gb_fmax_max", b.group_b_fmin_min, b.group_b_fmax_max)

                dpg.add_separator()
                with dpg.group(horizontal=True):
                    dpg.add_button(label="Сохранить", callback=self._on_save_options)
                    dpg.add_button(
                        label="Сохранить и закрыть",
                        callback=lambda: (self._on_save_options(), dpg.configure_item(WINDOW_OPTIONS_TAG, show=False)),
                    )
        else:
            dpg.configure_item(WINDOW_OPTIONS_TAG, show=True)
            dpg.focus_item(WINDOW_OPTIONS_TAG)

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
            dpg.add_text(title, width=220)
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

    def _on_save_options(self) -> None:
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
        self.append_log("Границы отбраковки сохранены")


_controller: SpektrModuleController | None = None


def create_spektr_komplekt_window(dpg_ctx: Any = None) -> None:
    """Точка входа модуля «Комплектация Спектр» для Main_Menu.py и window_manager.py."""
    global _controller
    if _controller is None:
        _controller = SpektrModuleController()
    _controller.open_main_window()
