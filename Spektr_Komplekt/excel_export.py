"""Экспорт и печать комплекта Спектр в Excel (.xlsx), цветной PDF (A4 альбом) и CSV.

Реализует:
  - export_komplekt_to_excel: 4-листовая книга Excel (Блоки, МСК, Частоты, Списание МСК)
  - export_komplekt_to_pdf:   цветная ведомость в альбомном A4 через reportlab
  - export_psi_table_csv:     выгрузка таблицы ПСИ выбранной МСК
  - open_file_in_os:          открытие сформированного отчёта в системном приложении
"""

from __future__ import annotations

import csv
import glob
import os
import subprocess
import sys
from datetime import datetime
from typing import Any

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side

from Spektr_Komplekt.db import get_current_user_context
from Spektr_Komplekt.komplekt import SpektrKomplekt


def _format_msk_with_note(block_res: dict[str, Any], repo: Any) -> str:
    msk = str(block_res.get("MSK") or "")
    note = block_res.get("Note")
    if note is None and repo is not None and msk:
        note = repo.get_msk_note(msk)
    return f"{msk} ({note})" if note else msk


def _protocols_dir() -> str:
    try:
        import Options
        base = Options.get_measure_protokol_path()
        if base:
            os.makedirs(base, exist_ok=True)
            return base
    except Exception:
        pass
    out_dir = os.path.join(os.getcwd(), "Протоколы")
    os.makedirs(out_dir, exist_ok=True)
    return out_dir


def open_file_in_os(filepath: str) -> None:
    """Открывает сформированный PDF/Excel/CSV в системном приложении."""
    if not filepath or not os.path.exists(filepath):
        return
    try:
        if os.name == "nt":
            os.startfile(filepath)  # type: ignore[attr-defined]
        elif sys.platform == "darwin":
            subprocess.Popen(["open", filepath])
        else:
            subprocess.Popen(["xdg-open", filepath])
    except Exception as exc:
        print(f"[Spektr_Komplekt.open_file_in_os] warning: {exc}")


# ----------------------------------------------------------------------
# Excel (.xlsx)
# ----------------------------------------------------------------------


def export_komplekt_to_excel(komplekt: SpektrKomplekt, file_path: str | None = None) -> str:
    """Формирует .xlsx-файл ведомости комплекта Спектр и возвращает путь к файлу."""
    if not file_path:
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        file_path = os.path.join(_protocols_dir(), f"Spektr_Komplekt_{komplekt.type}_{stamp}.xlsx")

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
    sheet_blocks.cell(1, 1, f"Таблица подбора блоков. Тип {komplekt.type}  No. {serial_label}")
    sheet_msk.cell(1, 1, f"Таблица подбора блоков с МСК. Тип {komplekt.type}  No. {serial_label}")
    sheet_freq.cell(1, 1, f"Таблица подбора блоков с частотами. Тип {komplekt.type}  No. {serial_label}")
    sheet_writeoff.cell(1, 1, "Таблица списания МСК")

    sheet_blocks.merge_cells(start_row=1, start_column=1, end_row=1, end_column=28)
    sheet_msk.merge_cells(start_row=1, start_column=1, end_row=1, end_column=20)
    sheet_freq.merge_cells(start_row=1, start_column=1, end_row=1, end_column=12)

    for col_idx, title in enumerate(("No.", "МСК", "Количество, шт.", "Номера"), start=1):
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

    col_headers_blocks = ("No. поз.", "No. блока", "Cп, пФ", "No. блока", "Cп, пФ", "Примечание", "Группа")
    col_headers_msk = ("No. поз.", "No. МСК 1", "No. МСК 2", "Примечание", "Статус")
    col_headers_freq = ("No. поз.", "Номинал, кГц", "Примечание")

    for i in range(4):
        br_title = f"БР-{i + 1}"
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

            c0 = i * 7 + 1
            if exists:
                sheet_blocks.cell(idx, c0, pos_str)
            if b1:
                sheet_blocks.cell(idx, c0 + 1, str(b1.get("N") or ""))
                sheet_blocks.cell(idx, c0 + 2, str(b1.get("Cn") or ""))
            if b2:
                sheet_blocks.cell(idx, c0 + 3, str(b2.get("N") or ""))
                sheet_blocks.cell(idx, c0 + 4, str(b2.get("Cn") or ""))

            m0 = i * 5 + 1
            if exists:
                sheet_msk.cell(idx, m0, pos_str)
            if b1:
                sheet_msk.cell(idx, m0 + 1, _format_msk_with_note(b1, komplekt.repo))
            if b2:
                sheet_msk.cell(idx, m0 + 2, _format_msk_with_note(b2, komplekt.repo))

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


# ----------------------------------------------------------------------
# Цветной PDF (A4 альбомный формат, reportlab)
# ----------------------------------------------------------------------


def _find_cyrillic_font_paths() -> tuple[str | None, str | None]:
    root = os.getcwd()
    candidates = [
        os.path.join(root, "fonts", "ArialRegular.ttf"),
        os.path.join(root, "fonts", "DejaVuSans.ttf"),
        os.path.join(root, "fonts", "Roboto", "Roboto-Regular.ttf"),
        os.path.join(root, "fonts", "courier-normal.ttf"),
        r"C:\Windows\Fonts\arial.ttf",
        r"C:\Windows\Fonts\calibri.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
    ]
    bold_candidates = [
        os.path.join(root, "fonts", "DejaVuSans-Bold.ttf"),
        os.path.join(root, "fonts", "Roboto", "Roboto-Bold.ttf"),
        r"C:\Windows\Fonts\arialbd.ttf",
        r"C:\Windows\Fonts\calibrib.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
    ]
    try:
        import matplotlib
        mpl_dir = os.path.dirname(matplotlib.__file__)
        candidates.extend(glob.glob(os.path.join(mpl_dir, "mpl-data", "fonts", "ttf", "DejaVuSans.ttf")))
        bold_candidates.extend(glob.glob(os.path.join(mpl_dir, "mpl-data", "fonts", "ttf", "DejaVuSans-Bold.ttf")))
    except Exception:
        pass

    primary = next((p for p in candidates if os.path.isfile(p)), None)
    bold = next((p for p in bold_candidates if os.path.isfile(p)), None)
    return primary, bold


def _register_pdf_fonts() -> tuple[str, str]:
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont

    primary_path, bold_path = _find_cyrillic_font_paths()
    reg_name = "Helvetica"
    bold_name = "Helvetica-Bold"

    if primary_path:
        try:
            pdfmetrics.registerFont(TTFont("SpektrCyr", primary_path))
            reg_name = "SpektrCyr"
            bold_name = "SpektrCyr"
        except Exception as exc:
            print(f"[Spektr_Komplekt.pdf] font register failed ({primary_path}): {exc}")

    if bold_path:
        try:
            pdfmetrics.registerFont(TTFont("SpektrCyrBold", bold_path))
            bold_name = "SpektrCyrBold"
        except Exception as exc:
            print(f"[Spektr_Komplekt.pdf] bold font register failed ({bold_path}): {exc}")

    return reg_name, bold_name


def export_komplekt_to_pdf(
    komplekt: SpektrKomplekt,
    file_path: str | None = None,
    open_after: bool = False,
) -> str:
    """Формирует цветной PDF-документ комплекта Спектр в альбомном формате A4."""
    try:
        from reportlab.lib import colors
        from reportlab.lib.pagesizes import A4, landscape
        from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
        from reportlab.platypus import (
            PageBreak,
            Paragraph,
            SimpleDocTemplate,
            Spacer,
            Table,
            TableStyle,
        )
    except ImportError as exc:
        raise RuntimeError(
            "Для печати в PDF требуется библиотека reportlab (pip install reportlab)"
        ) from exc

    if not file_path:
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        file_path = os.path.join(_protocols_dir(), f"Spektr_Komplekt_{komplekt.type}_{stamp}.pdf")

    reg_font, bold_font = _register_pdf_fonts()
    styles = getSampleStyleSheet()
    title_style = ParagraphStyle(
        "SpektrTitle",
        parent=styles["Title"],
        fontName=bold_font,
        fontSize=13,
        leading=15,
        spaceBefore=0,
        spaceAfter=0,
        textColor=colors.HexColor("#0F172A"),
        alignment=0,
    )
    subtitle_style = ParagraphStyle(
        "SpektrSub",
        parent=styles["Normal"],
        fontName=reg_font,
        fontSize=8.5,
        leading=11,
        spaceBefore=0,
        spaceAfter=0,
        textColor=colors.HexColor("#334155"),
    )
    section_style = ParagraphStyle(
        "SpektrSec",
        parent=styles["Heading3"],
        fontName=bold_font,
        fontSize=8.5,
        leading=10,
        spaceBefore=0,
        spaceAfter=0,
        textColor=colors.HexColor("#1E3A8A"),
    )

    user_name = get_current_user_context().get("full_name") or "Оператор"
    stats = komplekt.get_summary_stats()
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M")
    serial_label = komplekt.serial_n or "-"
    kid_label = komplekt.get_id()

    doc = SimpleDocTemplate(
        file_path,
        pagesize=landscape(A4),
        leftMargin=14,
        rightMargin=14,
        topMargin=12,
        bottomMargin=12,
    )

    story: list[Any] = [
        Paragraph(
            f"Ведомость комплектации фильтров Спектр (Тип {komplekt.type})",
            title_style,
        ),
        Spacer(1, 2),
        Paragraph(
            f"ID комплекта: {kid_label}   |   Серийный No.: {serial_label}   |   Оператор: {user_name}   |   Дата: {now_str}",
            subtitle_style,
        ),
        Spacer(1, 4),
    ]

    # Все 4 блока БР-1..БР-4 на одном листе: компактные строки, без f,кГц и Гр.1/Гр.2
    col_widths = [36, 92, 52, 150, 92, 52, 150, 70]
    headers = [
        "Поз.",
        "Рез. 1",
        "Cп1, пФ",
        "МСК 1",
        "Рез. 2",
        "Cп2, пФ",
        "МСК 2",
        "Статус",
    ]

    for br_idx in range(1, 5):
        story.append(Paragraph(f"Блок БР-{br_idx}", section_style))
        story.append(Spacer(1, 0))

        table_rows = [headers]
        row_styles: list[tuple[Any, ...]] = [
            ("FONTNAME", (0, 0), (-1, 0), bold_font),
            ("FONTNAME", (0, 1), (-1, -1), reg_font),
            ("FONTSIZE", (0, 0), (-1, -1), 7),
            ("LEADING", (0, 0), (-1, -1), 8),
            ("ALIGN", (0, 0), (-1, -1), "CENTER"),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1E3A8A")),
            ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
            ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#94A3B8")),
            ("TOPPADDING", (0, 0), (-1, -1), 0.7),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 0.7),
        ]

        br_slots = komplekt.get_br(br_idx)
        for r_idx, slot in enumerate(br_slots, start=1):
            pos = str(slot.get("Position") or "")
            exists = bool(slot.get("Exist"))
            b1 = slot.get("Blok1")
            b2 = slot.get("Blok2")

            if not exists:
                status_text = "-"
                bg = colors.HexColor("#F1F5F9")
                fg = colors.HexColor("#64748B")
            elif b1 and b2:
                status_text = "OK"
                bg = colors.HexColor("#DCFCE7")
                fg = colors.HexColor("#166534")
            elif b1 or b2:
                status_text = "1/2"
                bg = colors.HexColor("#FEF3C7")
                fg = colors.HexColor("#92400E")
            else:
                status_text = "Пусто"
                bg = colors.HexColor("#FEE2E2")
                fg = colors.HexColor("#991B1B")

            row_vals = [
                pos if exists else f"{pos} (-)",
                str(b1.get("N") or "") if b1 else "",
                str(b1.get("Cn") or "") if b1 else "",
                str(b1.get("MSK") or "") if b1 else "",
                str(b2.get("N") or "") if b2 else "",
                str(b2.get("Cn") or "") if b2 else "",
                str(b2.get("MSK") or "") if b2 else "",
                status_text,
            ]
            table_rows.append(row_vals)
            row_styles.append(("BACKGROUND", (0, r_idx), (-1, r_idx), bg))
            row_styles.append(("TEXTCOLOR", (-1, r_idx), (-1, r_idx), fg))
            row_styles.append(("FONTNAME", (-1, r_idx), (-1, r_idx), bold_font))

        br_tbl = Table(table_rows, colWidths=col_widths, repeatRows=1)
        br_tbl.setStyle(TableStyle(row_styles))
        story.append(br_tbl)
        story.append(Spacer(1, 3))

    # Сводка: один лист, несколько колонок, по строке на каждый резонатор
    # (No. / номер резонатора / номер МСК, без колонки "Количество")
    msk_map = komplekt.get_msk_list()
    if msk_map:
        story.append(PageBreak())
        story.append(Paragraph("Сводка задействованных МСК", section_style))
        story.append(Spacer(1, 3))

        summary_data = [
            ["Активных позиций", "Укомплектовано (OK)", "Неполная пара (1/2)", "Пустых", "Не исп.", "Всего резонаторов"],
            [
                str(stats["total"]),
                str(stats["ok"]),
                str(stats["partial"]),
                str(stats["empty"]),
                str(stats["unused"]),
                f"{stats['resonators']} шт.",
            ],
        ]
        summary_tbl = Table(summary_data, colWidths=[125, 145, 145, 95, 95, 130])
        summary_tbl.setStyle(
            TableStyle([
                ("FONTNAME", (0, 0), (-1, 0), bold_font),
                ("FONTNAME", (0, 1), (-1, 1), bold_font),
                ("FONTSIZE", (0, 0), (-1, -1), 8.5),
                ("ALIGN", (0, 0), (-1, -1), "CENTER"),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1E293B")),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                ("BACKGROUND", (0, 1), (0, 1), colors.HexColor("#EFF6FF")),
                ("BACKGROUND", (1, 1), (1, 1), colors.HexColor("#DCFCE7")),
                ("TEXTCOLOR", (1, 1), (1, 1), colors.HexColor("#166534")),
                ("BACKGROUND", (2, 1), (2, 1), colors.HexColor("#FEF3C7")),
                ("TEXTCOLOR", (2, 1), (2, 1), colors.HexColor("#92400E")),
                ("BACKGROUND", (3, 1), (3, 1), colors.HexColor("#FEE2E2")),
                ("TEXTCOLOR", (3, 1), (3, 1), colors.HexColor("#991B1B")),
                ("BACKGROUND", (4, 1), (4, 1), colors.HexColor("#F1F5F9")),
                ("BACKGROUND", (5, 1), (5, 1), colors.HexColor("#DBEAFE")),
                ("TEXTCOLOR", (5, 1), (5, 1), colors.HexColor("#1E40AF")),
                ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#CBD5E1")),
                ("TOPPADDING", (0, 0), (-1, -1), 4),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
            ])
        )
        story.append(summary_tbl)
        story.append(Spacer(1, 10))

        resonators: list[tuple[str, str]] = []
        for info in msk_map.values():
            msk_name = str(info.get("MSK") or "")
            for n_str in str(info.get("Numbers") or "").split(","):
                n_clean = n_str.strip()
                if n_clean:
                    resonators.append((n_clean, msk_name))

        if resonators:
            n_cols = 3
            chunk = (len(resonators) + n_cols - 1) // n_cols
            group_headers = ("No.", "Резонатор", "МСК")
            head_row: list[str] = []
            for _ in range(n_cols):
                head_row.extend(group_headers)
            grid: list[list[str]] = [head_row]
            for r_off in range(chunk):
                row: list[str] = []
                for c in range(n_cols):
                    flat_idx = c * chunk + r_off
                    if flat_idx < len(resonators):
                        n_str, msk_name = resonators[flat_idx]
                        row.extend([str(flat_idx + 1), n_str, msk_name])
                    else:
                        row.extend(["", "", ""])
                grid.append(row)

            group_widths = [32, 95, 135]
            msk_tbl = Table(grid, colWidths=group_widths * n_cols, repeatRows=1)
            msk_style: list[tuple[Any, ...]] = [
                ("FONTNAME", (0, 0), (-1, 0), bold_font),
                ("FONTNAME", (0, 1), (-1, -1), reg_font),
                ("FONTSIZE", (0, 0), (-1, -1), 7.5),
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#334155")),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F8FAFC")]),
                ("ALIGN", (0, 0), (-1, -1), "CENTER"),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#CBD5E1")),
                ("TOPPADDING", (0, 0), (-1, -1), 2),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
            ]
            for c in range(n_cols):
                msk_col = c * 3 + 2
                msk_style.append(("ALIGN", (msk_col, 1), (msk_col, -1), "LEFT"))
            msk_tbl.setStyle(TableStyle(msk_style))
            story.append(msk_tbl)

    doc.build(story)
    if open_after:
        open_file_in_os(file_path)
    return file_path


def export_psi_table_csv(msk: str, rows: list[dict[str, Any]], file_path: str | None = None) -> str:
    """Экспорт таблицы ПСИ резонаторов МСК (аналог печати в ViewDataFrame)."""
    if not file_path:
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        safe_msk = msk.replace("/", "_").replace("\\", "_")
        file_path = os.path.join(_protocols_dir(), f"Spektr_MSK_{safe_msk}_{stamp}.csv")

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
