# -*- coding: utf-8 -*-
"""
ماژول پردازش OCR
مسئول:
  1. پیش‌پردازش تصویر برای افزایش دقت OCR (خاکستری‌سازی، حذف نویز، افزایش کنتراست)
  2. استخراج متن از تصویر با Tesseract
  3. استخراج متن از PDF:
       - اگر PDF دارای لایه متنی واقعی باشد -> استخراج مستقیم (دقت ۱۰۰٪، بدون OCR)
       - اگر PDF اسکن‌شده باشد (بدون لایه متنی) -> رندر هر صفحه به تصویر و OCR
  4. استخراج عدد از متن خام با پشتیبانی از ارقام فارسی/عربی
"""

import os
import re
import logging

import cv2
import numpy as np
import pytesseract
from PIL import Image

import pdfplumber
from pdf2image import convert_from_path

from config import OCR_LANGUAGES, MAX_PDF_PAGES

logger = logging.getLogger(__name__)

# جدول تبدیل ارقام فارسی/عربی به انگلیسی، چون در محاسبات اکسل باید عدد استاندارد باشد
_PERSIAN_ARABIC_DIGITS = str.maketrans(
    "۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩",
    "01234567890123456789",
)

# الگوی regex برای پیدا کردن اعداد (شامل اعشار، منفی، جداکننده هزارگان)
_NUMBER_PATTERN = re.compile(r"-?\d[\d,]*\.?\d*")


def normalize_digits(text: str) -> str:
    """ارقام فارسی/عربی موجود در متن را به ارقام انگلیسی استاندارد تبدیل می‌کند."""
    if not text:
        return text
    return text.translate(_PERSIAN_ARABIC_DIGITS)


def extract_numbers_from_text(text: str):
    """
    تمام اعداد موجود در یک رشته متن را استخراج می‌کند.
    خروجی لیستی از رشته‌های عددی است (به همان شکل اصلی، بدون گرد کردن یا تغییر مقدار)
    تا از تغییر ناخواسته عدد جلوگیری شود.
    """
    normalized = normalize_digits(text)
    return _NUMBER_PATTERN.findall(normalized)


def preprocess_image_for_ocr(image_path: str) -> np.ndarray:
    """
    پیش‌پردازش تصویر برای بهبود دقت OCR:
      - تبدیل به خاکستری
      - افزایش کنتراست تطبیقی (CLAHE)
      - حذف نویز
      - آستانه‌گذاری تطبیقی (Adaptive Threshold) برای تفکیک بهتر متن از پس‌زمینه
    این مراحل به‌ویژه برای عکس‌های نقشه با کیفیت نوری نامناسب کمک‌کننده هستند.
    """
    img = cv2.imread(image_path)
    if img is None:
        # اگر OpenCV نتواند فایل را بخواند (مثلاً فرمت غیرمعمول)، با PIL بازخوانی می‌کنیم
        pil_img = Image.open(image_path).convert("RGB")
        img = cv2.cvtColor(np.array(pil_img), cv2.COLOR_RGB2BGR)

    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)

    clahe = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8))
    contrast = clahe.apply(gray)

    denoised = cv2.fastNlMeansDenoising(contrast, h=10)

    thresh = cv2.adaptiveThreshold(
        denoised, 255,
        cv2.ADAPTIVE_THRESH_GAUSSIAN_C,
        cv2.THRESH_BINARY,
        31, 11
    )
    return thresh


def ocr_image(image_path: str) -> str:
    """
    یک فایل تصویری را OCR می‌کند و متن خروجی را برمی‌گرداند.
    از تنظیمات psm مناسب برای صفحات ساختاریافته (جدول/متن مختلط) استفاده می‌شود.
    """
    try:
        processed = preprocess_image_for_ocr(image_path)
        pil_img = Image.fromarray(processed)
        # psm 6: فرض می‌شود تصویر شامل یک بلوک متن یکنواخت است (مناسب جداول ساده)
        custom_config = r"--oem 3 --psm 6"
        text = pytesseract.image_to_string(
            pil_img, lang=OCR_LANGUAGES, config=custom_config
        )
        return text
    except Exception as exc:
        logger.exception("خطا در OCR تصویر: %s", exc)
        raise


def pdf_has_text_layer(pdf_path: str) -> bool:
    """بررسی می‌کند آیا PDF دارای لایه متنی قابل استخراج مستقیم است یا صرفاً اسکن است."""
    try:
        with pdfplumber.open(pdf_path) as pdf:
            for page in pdf.pages[:3]:  # بررسی چند صفحه اول کافی است
                if page.extract_text() and page.extract_text().strip():
                    return True
        return False
    except Exception:
        return False


def extract_text_from_pdf_directly(pdf_path: str):
    """
    استخراج مستقیم متن از PDF متنی (غیر اسکن) با pdfplumber.
    این روش دقت ۱۰۰٪ دارد چون هیچ OCR ای در کار نیست.
    خروجی: لیستی از متن هر صفحه.
    """
    pages_text = []
    with pdfplumber.open(pdf_path) as pdf:
        for i, page in enumerate(pdf.pages[:MAX_PDF_PAGES]):
            text = page.extract_text() or ""
            pages_text.append(text)
    return pages_text


def extract_tables_from_pdf_directly(pdf_path: str):
    """
    تلاش برای استخراج جدول‌های واقعی از PDF متنی با استفاده از قابلیت
    تشخیص جدول pdfplumber. اگر PDF جدول ساختاریافته داشته باشد
    (خطوط جدول واقعی)، این روش دقیق‌ترین و امن‌ترین حالت است.
    خروجی: لیستی از جدول‌ها؛ هر جدول لیستی از سطرهاست.
    """
    all_tables = []
    with pdfplumber.open(pdf_path) as pdf:
        for page in pdf.pages[:MAX_PDF_PAGES]:
            tables = page.extract_tables()
            for table in tables:
                # پاکسازی سلول‌های None
                cleaned = [[(cell if cell is not None else "") for cell in row] for row in table]
                all_tables.append(cleaned)
    return all_tables


def ocr_scanned_pdf(pdf_path: str, dpi: int = 300):
    """
    برای PDFهای اسکن‌شده (بدون لایه متنی): هر صفحه به تصویر با کیفیت بالا رندر
    و سپس OCR می‌شود.
    خروجی: لیستی از متن هر صفحه.
    """
    images = convert_from_path(pdf_path, dpi=dpi, fmt="png")
    images = images[:MAX_PDF_PAGES]

    pages_text = []
    for idx, pil_img in enumerate(images):
        tmp_path = f"{pdf_path}_page_{idx}.png"
        pil_img.save(tmp_path)
        try:
            text = ocr_image(tmp_path)
        finally:
            if os.path.exists(tmp_path):
                os.remove(tmp_path)
        pages_text.append(text)
    return pages_text


def process_pdf(pdf_path: str):
    """
    نقطه ورود اصلی برای پردازش PDF.
    ابتدا سعی می‌کند جدول واقعی استخراج کند (دقیق‌ترین حالت)،
    در غیر این صورت متن ساده (مستقیم یا از طریق OCR) را برمی‌گرداند.

    خروجی: دیکشنری شامل:
        - 'tables': لیست جدول‌های ساختاریافته (اگر یافت شد)
        - 'raw_text_pages': لیست متن خام هر صفحه
        - 'method': روش استفاده‌شده ('direct_text' یا 'ocr')
    """
    result = {"tables": [], "raw_text_pages": [], "method": None}

    has_text = pdf_has_text_layer(pdf_path)

    if has_text:
        result["method"] = "direct_text"
        result["tables"] = extract_tables_from_pdf_directly(pdf_path)
        result["raw_text_pages"] = extract_text_from_pdf_directly(pdf_path)
    else:
        result["method"] = "ocr"
        result["raw_text_pages"] = ocr_scanned_pdf(pdf_path)

    return result


def process_image(image_path: str):
    """
    نقطه ورود اصلی برای پردازش یک فایل تصویری.
    خروجی: دیکشنری مشابه process_pdf برای یکسان‌سازی رابط با بقیه کد.
    """
    text = ocr_image(image_path)
    return {"tables": [], "raw_text_pages": [text], "method": "ocr"}


def get_pdf_page_count(pdf_path: str) -> int:
    """تعداد صفحات PDF را برمی‌گرداند (سریع، بدون OCR) - برای تخمین زمان استفاده می‌شود."""
    try:
        with pdfplumber.open(pdf_path) as pdf:
            return len(pdf.pages)
    except Exception:
        return 1


def estimate_processing_seconds(file_path: str, ext: str) -> int:
    """
    تخمین زمان تقریبی پردازش (بر حسب ثانیه) پیش از شروع پردازش واقعی،
    تا وضعیت شفافی به کاربر نمایش داده شود («تحویل فایل حدود X ثانیه طول می‌کشد»).
    این یک تخمین تقریبی است، نه زمان دقیق و تضمین‌شده.
    """
    from config import (
        PDF_EXT,
        SUPPORTED_IMAGE_EXT,
        SUPPORTED_TEXT_EXT,
        ESTIMATE_SECONDS_PER_TEXT_FILE,
        ESTIMATE_SECONDS_PER_IMAGE,
        ESTIMATE_SECONDS_PER_PDF_TEXT_PAGE,
        ESTIMATE_SECONDS_PER_PDF_OCR_PAGE,
        ESTIMATE_SECONDS_BASE_OVERHEAD,
    )

    if ext in SUPPORTED_TEXT_EXT:
        estimate = ESTIMATE_SECONDS_PER_TEXT_FILE

    elif ext in SUPPORTED_IMAGE_EXT:
        estimate = ESTIMATE_SECONDS_PER_IMAGE

    elif ext == PDF_EXT:
        page_count = get_pdf_page_count(file_path)
        if pdf_has_text_layer(file_path):
            estimate = page_count * ESTIMATE_SECONDS_PER_PDF_TEXT_PAGE
        else:
            estimate = page_count * ESTIMATE_SECONDS_PER_PDF_OCR_PAGE
    else:
        estimate = ESTIMATE_SECONDS_PER_IMAGE

    return int(estimate + ESTIMATE_SECONDS_BASE_OVERHEAD)
