"""Экспорт комплекта «Спектр» и таблицы ПСИ МСК в Excel (.xlsx) / CSV.

Порт Export.Excel.writeToExcel(Komplekt, fileName):
  - Лист 1: «Спектр Блоки»  (№ поз., № блока, Cп пФ — 4 блока БР-1..БР-4)
  - Лист 2: «Спектр МСК»    (№ поз., № МСК с примечаниями — 4 блока)
  - Лист 3: «Спектр Частоты»(№ поз., Номинал кГц — 4 блока)
  - Лист 4: «Списание МСК»  (№№, МСК, Количество шт., Номера)
"""

from __future__ import annotations

import csv
import os
from datetime import datetime
from typing import Any

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side

from Spektr_Komplekt.komplekt import SpektrKomplekt


def _format_msk_with_note(block_res: dict[str, Any], repo: Any) -> str:
    msk = str(block_res.get("MSK") or "")
    note = block_res.get("Note")
    if note is None and repo is not None and msk:
        note = repo.get_msk_note(msk)
    return f"{msk} ({note})" if note else msk


def export_komplekt_to_excel(komplekt: SpektrKomplekt, file_path: str | None = None) -> str:
    """Формирует .xlsx-файл ведомости комплекта Спектр и возвращает путь к файлу."""
    if not file_path:
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        out_dir = os.path.join(os.getcwd(), "Протоколы")
        os.makedirs(out_dir, exist_ok=True)
        file_path = os.path.join(out_dir, f"Spektr_Komplekt_{komplekt.type}_{stamp}.xlsx")

    wb = Workbook()
    sheet_blocks = wb.active
    sheet_blocks.title = "Спектр Блоки"
    sheet_msk = wb.create_sheet("Спектр МСК")
    sheet_freq = wb.create_sheet("Спектр Частоты")
    sheet_writeoff = wb.create_sheet("Списание МСК")

    thin = Side(style="thin", color="000000")
    thick = Side(style="medium", color="000000")
    border_thin = Border(left=thin, right=thin, top=thin, bottom=thin)
    border_thick = Border(left=thick, right=thick, top=thick, bottom=thick)
    center = Alignment(horizontal="center", vertical="center")

    font_cell = Font(name="Calibri", size=8)
    font_header = Font(name="Calibri", size=11, bold=True, color="FFFFFF")
    font_col = Font(name="Calibri", size=8, bold=True)

    fill_alt = PatternFill("solid", fgColor="E2E8F0")
    fill_header = PatternFill("solid", fgColor="334155")
    fill_col = PatternFill("solid", fgColor="FEF08A")

    serial_label = komplekt.serial_n or "___"
    sheet_blocks.cell(1, 1, f"Таблица подбора блоков. Тип {komplekt.type}  № {serial_label}")
    sheet_msk.cell(1, 1, f"Таблица подбора блоков с МСК. Тип {komplekt.type}  № {serial_label}")
    sheet_freq.cell(1, 1, f"Таблица подбора блоков с частотами. Тип {komplekt.type}  № {serial_label}")
    sheet_writeoff.cell(1, 1, "Таблица списания МСК")

    sheet_blocks.merge_cells(start_row=1, start_column=1, end_row=1, end_column=28)
    sheet_msk.merge_cells(start_row=1, start_column=1, end_row=1, end_column=20)
    sheet_freq.merge_cells(start_row=1, start_column=1, end_row=1, end_column=12)

    # Заголовки листа «Списание МСК»
    for col_idx, title in enumerate(("№№", "МСК", "Количество, шт.", "Номера"), start=1):
        cell = sheet_writeoff.cell(2, col_idx, title)
        cell.font = font_header
        cell.fill = fill_header
        cell.alignment = center
        cell.border = border_thick

    for row_idx, (_, info) in enumerate(komplekt.get_msk_list().items(), start=3):
        sheet_writeoff.cell(row_idx, 1, row_idx - 2).alignment = center
        sheet_writeoff.cell(row_idx, 2, str(info.get("MSK") or "")).alignment = center
        sheet_writeoff.cell(row_idx, 3, int(round(float(info.get("Count") or 0)))).alignment = center
        sheet_writeoff.cell(row_idx, 4, str(info.get("Numbers") or ""))

    sheet_writeoff.column_dimensions["B"].width = 16
    sheet_writeoff.column_dimensions["C"].width = 18
    sheet_writeoff.column_dimensions["D"].width = 80

    # Заполнение 4 блоков БР-1..БР-4
    col_headers_blocks = ("№ поз.", "№ блока", "Cп, пФ", "№ блока", "Cп, пФ", "Примечание", "Группа")
    col_headers_msk = ("№ поз.", "№ МСК 1", "№ МСК 2", "Примечание", "Статус")
    col_headers_freq = ("№ поз.", "Номинал, кГц", "Примечание")

    for i in range(4):
        br_title = f"БР-{i + 1}"
        # Шапка блока
        for sheet_obj, stride, headers in (
            (sheet_blocks, 7, col_headers_blocks),
            (sheet_msk, 5, col_headers_msk),
            (sheet_freq, 3, col_headers_freq),
        ):
            start_col = i * stride + 1
            end_col = start_col + stride - 1
            for c in range(start_col, end_col + 1):
                h_cell = sheet_obj.cell(2, c)
                h_cell.fill = fill_header
                h_cell.border = border_thick
                h_cell.font = font_header
                h_cell.alignment = center
            sheet_obj.cell(2, start_col, br_title)
            sheet_obj.merge_cells(start_row=2, start_column=start_col, end_row=2, end_column=end_col)

            for offset, h_text in enumerate(headers):
                col_cell = sheet_obj.cell(3, start_col + offset, h_text)
                col_cell.font = font_col
                col_cell.fill = fill_col
                col_cell.alignment = center
                col_cell.border = border_thin

        br_rows = komplekt.get_br(i + 1)
        for idx, slot in enumerate(br_rows, start=4):
            pos_str = str(slot.get("Position") or "")
            exists = bool(slot.get("Exist"))
            b1 = slot.get("Blok1")
            b2 = slot.get("Blok2")

            # Лист «Спектр Блоки»
            c0 = i * 7 + 1
            if exists:
                sheet_blocks.cell(idx, c0, pos_str)
            if b1:
                sheet_blocks.cell(idx, c0 + 1, str(b1.get("N") or ""))
                sheet_blocks.cell(idx, c0 + 2, str(b1.get("Cn") or ""))
            if b2:
                sheet_blocks.cell(idx, c0 + 3, str(b2.get("N") or ""))
                sheet_blocks.cell(idx, c0 + 4, str(b2.get("Cn") or ""))

            # Лист «Спектр МСК»
            m0 = i * 5 + 1
            if exists:
                sheet_msk.cell(idx, m0, pos_str)
            if b1:
                sheet_msk.cell(idx, m0 + 1, _format_msk_with_note(b1, komplekt.repo))
            if b2:
                sheet_msk.cell(idx, m0 + 2, _format_msk_with_note(b2, komplekt.repo))

            # Лист «Спектр Частоты»
            f0 = i * 3 + 1
            if exists:
                sheet_freq.cell(idx, f0, pos_str)
                sheet_freq.cell(idx, f0 + 1, str(slot.get("Freq") or ""))

            for sheet_obj, stride in ((sheet_blocks, 7), (sheet_msk, 5), (sheet_freq, 3)):
                start_col = i * stride + 1
                for off in range(stride):
                    cell = sheet_obj.cell(idx, start_col + off)
                    cell.font = font_cell
                    cell.alignment = center
                    cell.border = border_thin
                    if idx % 2 == 1:
                        cell.fill = fill_alt

    wb.save(file_path)
    return file_path


def export_psi_table_csv(msk: str, rows: list[dict[str, Any]], file_path: str | None = None) -> str:
    """Экспорт таблицы ПСИ резонаторов МСК (аналог печати в ViewDataFrame)."""
    if not file_path:
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        out_dir = os.path.join(os.getcwd(), "Протоколы")
        os.makedirs(out_dir, exist_ok=True)
        safe_msk = msk.replace("/", "_").replace("\\", "_")
        file_path = os.path.join(out_dir, f"Spektr_MSK_{safe_msk}_{stamp}.csv")

    headers = ["N", "F-Fном,Гц", "R,Ohm", "dR,Ohm", "Fmax,ppm", "Fmin,ppm", "Группа F", "Группа ТЧХ"]
    with open(file_path, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.writer(f, delimiter=";")
        writer.writerow([f"МСК: {msk}"])
        writer.writerow(headers)
        for r in rows:
            writer.writerow([
                r.get("N", ""),
                r.get("Filtr_Freq", ""),
                r.get("R", ""),
                r.get("RR1", ""),
                r.get("Fmax", ""),
                r.get("Fmin", ""),
                r.get("GroupF", ""),
                r.get("GroupTCH", ""),
            ])
    return file_path
