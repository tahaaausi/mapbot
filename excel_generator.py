# -*- coding: utf-8 -*-
"""
ماژول تولید فایل Excel از داده‌های استخراج‌شده.

استراتژی:
  - اگر جدول واقعی از PDF استخراج شده باشد (extract_tables موفق بوده)، همان
    ساختار دقیق (سطر/ستون) بدون تغییر در اکسل نوشته می‌شود. این دقیق‌ترین حالت است.
  - در غیر این صورت (OCR روی تصویر/اسکن)، هر خط از متن خام را به یک سطر تبدیل و
    تلاش می‌کنیم بر اساس فاصله‌های چندگانه/Tab به ستون‌ها تفکیک کنیم (heuristic).
  - همیشه یک شیت «متن خام OCR» هم اضافه می‌شود تا کاربر بتواند صحت داده‌ها را
    با متن اصلی مقایسه و در صورت نیاز اصلاح دستی کند (شفافیت کامل، بدون ادعای
    دقت کاذب).
"""

import re
import pandas as pd
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill, Alignment
from openpyxl.utils import get_column_letter

from utils.ocr_processor import extract_numbers_from_text, normalize_digits

HEADER_FILL = PatternFill(start_color="1F4E78", end_color="1F4E78", fill_type="solid")
HEADER_FONT = Font(color="FFFFFF", bold=True, size=11)
CENTER_ALIGN = Alignment(horizontal="center", vertical="center", wrap_text=True)


def _split_line_to_columns(line: str):
    """
    یک خط متن OCR را بر اساس دو یا چند فاصله متوالی، یا کاراکتر Tab،
    به ستون‌های احتمالی تفکیک می‌کند. این یک روش heuristic است، نه قطعی،
    چون OCR فاصله‌گذاری دقیق جدول اصلی را همیشه حفظ نمی‌کند.
    """
    line = line.strip()
    if not line:
        return []
    # تفکیک بر اساس Tab یا ۲ فاصله یا بیشتر
    parts = re.split(r"\t+|\s{2,}", line)
    parts = [p.strip() for p in parts if p.strip()]
    return parts


def build_structured_rows_from_text(raw_text_pages):
    """
    از لیست متن خام هر صفحه، سطرهای ساختاریافته (لیست ستون‌ها) می‌سازد.
    همچنین برای هر سطر، شماره صفحه را ثبت می‌کند.
    """
    rows = []
    for page_num, page_text in enumerate(raw_text_pages, start=1):
        if not page_text:
            continue
        for line in page_text.splitlines():
            columns = _split_line_to_columns(line)
            if not columns:
                continue
            rows.append({"page": page_num, "columns": columns, "raw_line": line})
    return rows


def rows_to_dataframe(rows):
    """
    لیست سطرهای ساختاریافته را به DataFrame تبدیل می‌کند.
    نام ستون‌ها به‌صورت خودکار (ستون ۱، ستون ۲، ...) تولید می‌شود چون
    عناوین واقعی جدول در OCR همیشه قابل تشخیص قطعی نیستند.
    """
    if not rows:
        return pd.DataFrame()

    max_cols = max(len(r["columns"]) for r in rows)
    data = []
    for r in rows:
        cols = r["columns"] + [""] * (max_cols - len(r["columns"]))
        data.append([r["page"]] + cols)

    headers = ["صفحه"] + [f"ستون {i+1}" for i in range(max_cols)]
    df = pd.DataFrame(data, columns=headers)
    return df


def build_numbers_summary(raw_text_pages):
    """
    تمام اعداد یافت‌شده در کل متن را به همراه شماره صفحه و خط اصلی جمع‌آوری می‌کند.
    این شیت کمکی برای کاربرانی است که فقط دنبال لیست خام اعداد نقشه هستند
    (مثلاً مساحت قطعات، شماره پلاک، مختصات) بدون نیاز به ساختار جدولی کامل.
    """
    records = []
    for page_num, page_text in enumerate(raw_text_pages, start=1):
        if not page_text:
            continue
        for line in page_text.splitlines():
            if not line.strip():
                continue
            numbers = extract_numbers_from_text(line)
            for num in numbers:
                records.append({
                    "صفحه": page_num,
                    "عدد استخراج‌شده": num,
                    "متن خط اصلی (برای تطبیق)": normalize_digits(line.strip()),
                })
    return pd.DataFrame(records)


def _style_worksheet(ws, df: pd.DataFrame):
    """اعمال استایل حرفه‌ای روی یک worksheet: هدر رنگی، عرض ستون خودکار، فریز پنل."""
    if df.empty:
        return

    for col_idx in range(1, len(df.columns) + 1):
        cell = ws.cell(row=1, column=col_idx)
        cell.fill = HEADER_FILL
        cell.font = HEADER_FONT
        cell.alignment = CENTER_ALIGN

    # عرض خودکار ستون‌ها بر اساس طولانی‌ترین مقدار
    for col_idx, col_name in enumerate(df.columns, start=1):
        max_len = max(
            [len(str(col_name))] + [len(str(v)) for v in df[col_name].astype(str).tolist()]
        )
        ws.column_dimensions[get_column_letter(col_idx)].width = min(max(max_len + 4, 10), 60)

    ws.freeze_panes = "A2"
    ws.row_dimensions[1].height = 24


def generate_excel(extraction_result: dict, output_path: str, source_filename: str) -> str:
    """
    نقطه ورود اصلی: از خروجی OCR/PDF یک فایل Excel چندشیتی می‌سازد.

    شیت‌های تولیدشده:
      1. 'جداول استخراج‌شده'  -> اگر PDF متنی جدول واقعی داشت (دقیق‌ترین حالت)
      2. 'داده ساختاریافته'   -> بازسازی heuristic جدول از متن خام (تصویر/OCR)
      3. 'اعداد استخراج‌شده'   -> لیست تمام اعداد یافت‌شده به همراه خط مرجع
      4. 'متن خام OCR'        -> متن کامل خام هر صفحه، برای شفافیت و تطبیق دستی

    خروجی: مسیر فایل اکسل تولیدشده.
    """
    wb = Workbook()
    # حذف شیت پیش‌فرض خالی
    default_sheet = wb.active
    wb.remove(default_sheet)

    sheets_created = 0

    # --- شیت ۱: جداول واقعی استخراج‌شده از PDF (در صورت وجود) ---
    tables = extraction_result.get("tables") or []
    if tables:
        ws = wb.create_sheet("جداول استخراج‌شده")
        current_row = 1
        for t_idx, table in enumerate(tables, start=1):
            ws.cell(row=current_row, column=1, value=f"جدول {t_idx}").font = Font(bold=True, size=12)
            current_row += 1
            for row in table:
                for c_idx, val in enumerate(row, start=1):
                    ws.cell(row=current_row, column=c_idx, value=normalize_digits(str(val)) if val else "")
                current_row += 1
            current_row += 1  # یک خط فاصله بین جدول‌ها
        sheets_created += 1

    # --- شیت ۲: داده ساختاریافته بازسازی‌شده از متن خام ---
    raw_pages = extraction_result.get("raw_text_pages") or []
    structured_rows = build_structured_rows_from_text(raw_pages)
    df_structured = rows_to_dataframe(structured_rows)
    if not df_structured.empty:
        ws2 = wb.create_sheet("داده ساختاریافته")
        ws2.append(list(df_structured.columns))
        for row in df_structured.itertuples(index=False):
            ws2.append(list(row))
        _style_worksheet(ws2, df_structured)
        sheets_created += 1

    # --- شیت ۳: خلاصه تمام اعداد استخراج‌شده ---
    df_numbers = build_numbers_summary(raw_pages)
    if not df_numbers.empty:
        ws3 = wb.create_sheet("اعداد استخراج‌شده")
        ws3.append(list(df_numbers.columns))
        for row in df_numbers.itertuples(index=False):
            ws3.append(list(row))
        _style_worksheet(ws3, df_numbers)
        sheets_created += 1

    # --- شیت ۴: متن خام کامل (همیشه اضافه می‌شود برای شفافیت) ---
    ws4 = wb.create_sheet("متن خام OCR")
    ws4.append(["صفحه", "متن خام"])
    ws4.cell(row=1, column=1).fill = HEADER_FILL
    ws4.cell(row=1, column=1).font = HEADER_FONT
    ws4.cell(row=1, column=2).fill = HEADER_FILL
    ws4.cell(row=1, column=2).font = HEADER_FONT
    for page_num, text in enumerate(raw_pages, start=1):
        ws4.append([page_num, normalize_digits(text)])
    ws4.column_dimensions["A"].width = 10
    ws4.column_dimensions["B"].width = 100
    for row in ws4.iter_rows(min_row=2):
        for cell in row:
            cell.alignment = Alignment(wrap_text=True, vertical="top")
    sheets_created += 1

    # --- شیت اطلاعات فایل (متادیتا) ---
    ws_info = wb.create_sheet("اطلاعات", 0)
    ws_info.append(["نام فایل اصلی", source_filename])
    ws_info.append(["روش پردازش", extraction_result.get("method", "نامشخص")])
    ws_info.append(["تعداد صفحات", len(raw_pages) if raw_pages else 1])
    ws_info.append([""])
    ws_info.append(["⚠️ توجه", "داده‌های این فایل از طریق OCR/تحلیل خودکار استخراج شده‌اند."])
    ws_info.append(["", "لطفاً پیش از استفاده نهایی، اعداد مهم را با نقشه اصلی مطابقت دهید."])
    ws_info.column_dimensions["A"].width = 22
    ws_info.column_dimensions["B"].width = 70
    for cell in ws_info["A"]:
        cell.font = Font(bold=True)

    wb.save(output_path)
    return output_path
