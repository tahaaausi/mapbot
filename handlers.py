# -*- coding: utf-8 -*-
"""
هندلرهای اصلی ربات:
  - /start و /help  -> نمایش منوی اصلی با دکمه‌های شیشه‌ای (Inline Keyboard)
  - کاربر باید ابتدا از منو روی قابلیت موردنظر کلیک کند تا آن قابلیت «فعال» شود
  - فقط پس از فعال‌سازی، فایل ارسالی کاربر پردازش می‌شود
  - پیش از شروع پردازش، تخمین زمان تحویل فایل نمایش داده می‌شود
  - پیش‌نمایش داده + دکمه تایید/لغو قبل از ساخت فایل نهایی
  - مدیریت کامل خطا برای جلوگیری از کرش ربات
"""

import os
import time
import logging

from aiogram import Router, F, Bot
from aiogram.types import (
    Message,
    CallbackQuery,
    InlineKeyboardMarkup,
    InlineKeyboardButton,
    FSInputFile,
)
from aiogram.filters import Command, CommandStart

from config import (
    MAX_FILE_SIZE_BYTES,
    MAX_FILE_SIZE_MB,
    SUPPORTED_IMAGE_EXT,
    SUPPORTED_TEXT_EXT,
    PDF_EXT,
    MIN_SECONDS_BETWEEN_REQUESTS,
    FEATURE_MAP_TO_EXCEL,
    ACTIVE_FEATURES,
    COMING_SOON_FEATURES,
)
from utils.file_utils import create_user_session_dir, cleanup_session_dir, get_file_extension
from utils.ocr_processor import process_pdf, process_image, estimate_processing_seconds
from utils.excel_generator import generate_excel

logger = logging.getLogger(__name__)
router = Router()

# ---------------------------------------------------------------------------
# حافظه موقت درون‌برنامه‌ای (In-memory state)
# ---------------------------------------------------------------------------
# برای پروژه‌های تک-پردازه (single instance) کافی است. برای مقیاس بزرگ‌تر یا
# اجرای چند نمونه از ربات، این بخش باید با Redis یا دیتابیس جایگزین شود.
_pending_sessions: dict = {}     # user_id -> {"session_dir", "extraction_result", "source_filename"}
_last_request_time: dict = {}    # user_id -> timestamp
_active_feature: dict = {}       # user_id -> کلید قابلیت فعال‌شده (مثلاً "map_to_excel") یا None


# ===========================================================================
# ساخت کیبوردهای شیشه‌ای (Inline Keyboards)
# ===========================================================================

def _build_main_menu_keyboard() -> InlineKeyboardMarkup:
    """
    منوی اصلی ربات: هر قابلیت یک دکمه جدا دارد.
    قابلیت‌های «به‌زودی» هم نمایش داده می‌شوند تا کاربر بداند چه چیزهایی در راه است،
    اما با کلیک روی آن‌ها فقط یک پیام اطلاع‌رسانی نشان داده می‌شود.
    """
    rows = []
    for key, label in ACTIVE_FEATURES.items():
        rows.append([InlineKeyboardButton(text=label, callback_data=f"feature:{key}")])
    for key, label in COMING_SOON_FEATURES.items():
        rows.append([InlineKeyboardButton(text=f"{label} (به‌زودی)", callback_data="feature:coming_soon")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def _build_confirm_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(text="✅ ساخت فایل اکسل", callback_data="confirm_excel"),
            InlineKeyboardButton(text="❌ لغو", callback_data="cancel_excel"),
        ],
    ])


def _build_back_to_menu_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🏠 بازگشت به منوی اصلی", callback_data="menu:show")],
    ])


# ===========================================================================
# متن‌های ثابت
# ===========================================================================

WELCOME_MESSAGE = (
    "🗺️ <b>به ربات پردازش نقشه خوش آمدید!</b>\n\n"
    "این ربات قرار است قابلیت‌های متعددی داشته باشد. برای شروع، یکی از گزینه‌های "
    "زیر را انتخاب کنید تا همان قابلیت برای شما فعال شود:\n\n"
    "👇 یک گزینه را انتخاب کنید"
)

HELP_MESSAGE = (
    "📖 <b>راهنمای استفاده</b>\n\n"
    "1️⃣ از منو، قابلیت موردنظر را انتخاب کنید (مثلاً «تبدیل نقشه به اکسل»)\n"
    "2️⃣ بعد از فعال شدن، فایل خود را ارسال کنید\n"
    "3️⃣ زمان تقریبی تحویل نمایش داده می‌شود و سپس پردازش انجام می‌شود\n"
    "4️⃣ پیش‌نمایش داده را بررسی و «ساخت فایل اکسل» را تایید کنید\n\n"
    "<b>فرمت‌های پشتیبانی‌شده (برای تبدیل نقشه به اکسل):</b>\n"
    "• تصویر: JPG, PNG, BMP, TIFF, WEBP\n"
    "• سند: PDF (متنی یا اسکن‌شده)\n"
    "• متنی: TXT, CSV\n\n"
    f"⚠️ حداکثر حجم فایل: {MAX_FILE_SIZE_MB} مگابایت\n\n"
    "دستورات:\n"
    "/menu — نمایش منوی اصلی\n"
    "/cancel — لغو عملیات جاری\n\n"
    "<b>نکته درباره دقت:</b> OCR فناوری تشخیص خودکار است و در اسکن‌های کم‌کیفیت "
    "یا دست‌نویس ممکن است خطای جزئی داشته باشد. خروجی همیشه شامل شیت «متن خام "
    "OCR» است تا بتوانید داده‌ها را با نقشه اصلی تطبیق دهید."
)

FEATURE_ACTIVATED_MESSAGE = (
    "✅ <b>قابلیت «تبدیل نقشه به اکسل» فعال شد.</b>\n\n"
    "حالا فایل نقشه خود را ارسال کنید (عکس، PDF یا TXT/CSV).\n"
    f"⚠️ حداکثر حجم فایل: {MAX_FILE_SIZE_MB} مگابایت\n\n"
    "برای بازگشت به منو: /menu"
)

COMING_SOON_ALERT = "🚧 این قابلیت هنوز آماده نیست و به‌زودی اضافه می‌شود."


# ===========================================================================
# توابع کمکی
# ===========================================================================

def _check_rate_limit(user_id: int) -> bool:
    """بررسی می‌کند آیا کاربر باید صبر کند یا می‌تواند درخواست جدید بدهد."""
    now = time.time()
    last = _last_request_time.get(user_id, 0)
    if now - last < MIN_SECONDS_BETWEEN_REQUESTS:
        return False
    _last_request_time[user_id] = now
    return True


def _format_eta(seconds: int) -> str:
    """ثانیه را به شکل خوانا برای انسان تبدیل می‌کند (مثلاً «حدود ۴۵ ثانیه»)."""
    if seconds < 60:
        return f"حدود {seconds} ثانیه"
    minutes = seconds // 60
    rem_seconds = seconds % 60
    if rem_seconds == 0:
        return f"حدود {minutes} دقیقه"
    return f"حدود {minutes} دقیقه و {rem_seconds} ثانیه"


def _make_preview_text(extraction_result: dict) -> str:
    """یک متن پیش‌نمایش کوتاه (حداکثر ۱۵ خط) از داده‌های استخراج‌شده می‌سازد."""
    lines_collected = []
    for page_text in extraction_result.get("raw_text_pages", []):
        if not page_text:
            continue
        for line in page_text.splitlines():
            if line.strip():
                lines_collected.append(line.strip())
            if len(lines_collected) >= 15:
                break
        if len(lines_collected) >= 15:
            break

    if not lines_collected:
        return "⚠️ متنی از فایل استخراج نشد. ممکن است کیفیت تصویر پایین باشد یا فایل خالی باشد."

    preview = "\n".join(lines_collected)
    tables_count = len(extraction_result.get("tables") or [])
    header = "👁️ <b>پیش‌نمایش داده استخراج‌شده</b> (۱۵ خط اول)\n"
    if tables_count:
        header += f"📊 {tables_count} جدول ساختاریافته شناسایی شد\n"
    header += "\n<code>" + preview[:3000] + "</code>\n\n"
    header += "برای دریافت فایل کامل Excel، تایید کنید:"
    return header


async def _download_incoming_file(bot: Bot, message: Message, session_dir: str):
    """
    فایل ورودی (سند، عکس یا متن) را دانلود می‌کند.
    خروجی: (مسیر فایل ذخیره‌شده، نام اصلی فایل) یا (None, None) در صورت عدم پشتیبانی.
    """
    file_id = None
    original_name = None
    file_size = 0

    if message.document:
        file_id = message.document.file_id
        original_name = message.document.file_name or "file"
        file_size = message.document.file_size or 0
    elif message.photo:
        photo = message.photo[-1]  # بزرگ‌ترین سایز عکس ارسالی
        file_id = photo.file_id
        original_name = f"photo_{photo.file_unique_id}.jpg"
        file_size = photo.file_size or 0
    else:
        return None, None

    if file_size and file_size > MAX_FILE_SIZE_BYTES:
        raise ValueError(f"حجم فایل بیش از حد مجاز ({MAX_FILE_SIZE_MB} مگابایت) است.")

    file_info = await bot.get_file(file_id)
    ext = get_file_extension(original_name)
    if not ext and file_info.file_path:
        ext = get_file_extension(file_info.file_path)

    local_path = os.path.join(session_dir, f"input{ext}")
    await bot.download_file(file_info.file_path, destination=local_path)
    return local_path, original_name


# ===========================================================================
# هندلرهای دستورات و منو
# ===========================================================================

@router.message(CommandStart())
async def handle_start(message: Message):
    _active_feature.pop(message.from_user.id, None)
    await message.answer(WELCOME_MESSAGE, parse_mode="HTML", reply_markup=_build_main_menu_keyboard())


@router.message(Command("menu"))
async def handle_menu(message: Message):
    await message.answer("📋 <b>منوی اصلی</b>\nیک گزینه را انتخاب کنید:",
                          parse_mode="HTML", reply_markup=_build_main_menu_keyboard())


@router.message(Command("help"))
async def handle_help(message: Message):
    await message.answer(HELP_MESSAGE, parse_mode="HTML")


@router.message(Command("cancel"))
async def handle_cancel(message: Message):
    user_id = message.from_user.id
    session = _pending_sessions.pop(user_id, None)
    _active_feature.pop(user_id, None)
    if session:
        cleanup_session_dir(session["session_dir"])
    await message.answer("عملیات لغو شد. برای شروع دوباره: /menu")


@router.callback_query(F.data == "menu:show")
async def handle_menu_show(callback: CallbackQuery):
    """بازگشت به منوی اصلی از طریق دکمه شیشه‌ای."""
    user_id = callback.from_user.id
    session = _pending_sessions.pop(user_id, None)
    if session:
        cleanup_session_dir(session["session_dir"])
    _active_feature.pop(user_id, None)
    await callback.answer()
    await callback.message.edit_text("📋 <b>منوی اصلی</b>\nیک گزینه را انتخاب کنید:",
                                      parse_mode="HTML", reply_markup=_build_main_menu_keyboard())


@router.callback_query(F.data.startswith("feature:"))
async def handle_feature_select(callback: CallbackQuery):
    """
    وقتی کاربر روی یکی از دکمه‌های قابلیت در منو کلیک می‌کند.
    فقط بعد از این کلیک، همان قابلیت برای کاربر «فعال» می‌شود.
    """
    user_id = callback.from_user.id
    feature_key = callback.data.split(":", 1)[1]

    if feature_key == "coming_soon" or feature_key not in ACTIVE_FEATURES:
        await callback.answer(COMING_SOON_ALERT, show_alert=True)
        return

    if feature_key == FEATURE_MAP_TO_EXCEL:
        _active_feature[user_id] = FEATURE_MAP_TO_EXCEL
        await callback.answer("قابلیت فعال شد ✅")
        await callback.message.edit_text(FEATURE_ACTIVATED_MESSAGE, parse_mode="HTML")


# ===========================================================================
# دریافت و پردازش فایل (فقط وقتی قابلیت فعال باشد)
# ===========================================================================

@router.message(F.document | F.photo)
async def handle_file(message: Message, bot: Bot):
    """هندلر اصلی دریافت و پردازش فایل - فقط زمانی کار می‌کند که قابلیت مربوطه فعال شده باشد."""
    user_id = message.from_user.id

    # --- بررسی اینکه آیا کاربر اصلاً قابلیتی را از منو فعال کرده یا نه ---
    if _active_feature.get(user_id) != FEATURE_MAP_TO_EXCEL:
        await message.answer(
            "⚠️ ابتدا باید قابلیت موردنظر را از منو انتخاب کنید.\n"
            "برای مثال روی «🗺️ تبدیل نقشه به اکسل» کلیک کنید تا فعال شود.",
            reply_markup=_build_main_menu_keyboard(),
        )
        return

    if not _check_rate_limit(user_id):
        await message.answer(
            f"⏳ لطفاً {MIN_SECONDS_BETWEEN_REQUESTS} ثانیه صبر کنید و دوباره تلاش کنید."
        )
        return

    # اگر جلسه قبلی این کاربر هنوز باز است، پاکش می‌کنیم تا تداخل نشود
    old_session = _pending_sessions.pop(user_id, None)
    if old_session:
        cleanup_session_dir(old_session["session_dir"])

    session_dir = create_user_session_dir(user_id)
    status_msg = await message.answer("⏳ در حال دریافت فایل...")

    try:
        local_path, original_name = await _download_incoming_file(bot, message, session_dir)
        if local_path is None:
            await status_msg.edit_text(
                "❌ نوع فایل ارسالی پشتیبانی نمی‌شود. لطفاً عکس، PDF یا فایل متنی ارسال کنید."
            )
            cleanup_session_dir(session_dir)
            return

        ext = get_file_extension(local_path)
        if ext not in SUPPORTED_IMAGE_EXT and ext != PDF_EXT and ext not in SUPPORTED_TEXT_EXT:
            await status_msg.edit_text(
                f"❌ فرمت «{ext}» پشتیبانی نمی‌شود.\n"
                "فرمت‌های مجاز: JPG, PNG, BMP, TIFF, WEBP, PDF, TXT, CSV"
            )
            cleanup_session_dir(session_dir)
            return

        # --- تخمین و نمایش زمان تقریبی پردازش قبل از شروع کار واقعی ---
        eta_seconds = estimate_processing_seconds(local_path, ext)
        eta_text = _format_eta(eta_seconds)
        await status_msg.edit_text(
            f"🔍 در حال تحلیل و استخراج داده (OCR)...\n"
            f"⏱️ زمان تقریبی تحویل فایل: <b>{eta_text}</b>",
            parse_mode="HTML",
        )

        if ext == PDF_EXT:
            extraction_result = process_pdf(local_path)
        elif ext in SUPPORTED_IMAGE_EXT:
            extraction_result = process_image(local_path)
        else:  # SUPPORTED_TEXT_EXT
            with open(local_path, "r", encoding="utf-8", errors="ignore") as f:
                content = f.read()
            extraction_result = {"tables": [], "raw_text_pages": [content], "method": "direct_text"}

        has_content = any(extraction_result.get("raw_text_pages") or []) or extraction_result.get("tables")
        if not has_content:
            await status_msg.edit_text(
                "⚠️ متأسفانه هیچ متن یا داده‌ای از این فایل استخراج نشد.\n"
                "ممکن است کیفیت تصویر پایین باشد یا فایل خالی/غیرقابل خواندن باشد.",
                reply_markup=_build_back_to_menu_keyboard(),
            )
            cleanup_session_dir(session_dir)
            return

        _pending_sessions[user_id] = {
            "session_dir": session_dir,
            "extraction_result": extraction_result,
            "source_filename": original_name,
        }

        preview_text = _make_preview_text(extraction_result)
        await status_msg.edit_text(preview_text, parse_mode="HTML", reply_markup=_build_confirm_keyboard())

    except ValueError as ve:
        await status_msg.edit_text(f"❌ {ve}")
        cleanup_session_dir(session_dir)
    except Exception as exc:
        logger.exception("خطای غیرمنتظره در پردازش فایل: %s", exc)
        await status_msg.edit_text(
            "❌ متأسفانه در پردازش فایل خطایی رخ داد. لطفاً دوباره تلاش کنید یا فایل دیگری ارسال کنید.",
            reply_markup=_build_back_to_menu_keyboard(),
        )
        cleanup_session_dir(session_dir)


@router.callback_query(F.data == "confirm_excel")
async def handle_confirm_excel(callback: CallbackQuery, bot: Bot):
    user_id = callback.from_user.id
    session = _pending_sessions.get(user_id)

    if not session:
        await callback.answer("این درخواست منقضی شده است. لطفاً فایل را دوباره ارسال کنید.", show_alert=True)
        return

    await callback.answer("در حال ساخت فایل اکسل...")
    await callback.message.edit_text("📊 در حال ساخت فایل Excel نهایی...")

    try:
        session_dir = session["session_dir"]
        output_path = os.path.join(session_dir, "output.xlsx")
        generate_excel(
            extraction_result=session["extraction_result"],
            output_path=output_path,
            source_filename=session["source_filename"],
        )

        base_name = os.path.splitext(session["source_filename"])[0]
        excel_filename = f"{base_name}_converted.xlsx"

        input_file = FSInputFile(output_path, filename=excel_filename)
        await callback.message.answer_document(
            input_file,
            caption="✅ فایل Excel با موفقیت ساخته شد.\n"
                    "لطفاً پیش از استفاده رسمی، اعداد کلیدی را با نقشه اصلی مقایسه کنید."
        )
        await callback.message.edit_text(
            "✅ پردازش با موفقیت انجام شد. فایل ارسال شد.\n"
            "می‌توانید فایل جدید دیگری هم ارسال کنید یا به منو برگردید.",
            reply_markup=_build_back_to_menu_keyboard(),
        )

    except Exception as exc:
        logger.exception("خطا در ساخت فایل اکسل: %s", exc)
        await callback.message.edit_text(
            "❌ خطایی در ساخت فایل اکسل رخ داد. لطفاً دوباره تلاش کنید.",
            reply_markup=_build_back_to_menu_keyboard(),
        )
    finally:
        cleanup_session_dir(session["session_dir"])
        _pending_sessions.pop(user_id, None)


@router.callback_query(F.data == "cancel_excel")
async def handle_cancel_excel(callback: CallbackQuery):
    user_id = callback.from_user.id
    session = _pending_sessions.pop(user_id, None)
    if session:
        cleanup_session_dir(session["session_dir"])
    await callback.answer("لغو شد.")
    await callback.message.edit_text(
        "❌ عملیات لغو شد. می‌توانید فایل جدیدی ارسال کنید یا به منو برگردید.",
        reply_markup=_build_back_to_menu_keyboard(),
    )


@router.message(F.text & ~F.text.startswith("/"))
async def handle_plain_text(message: Message):
    """اگر کاربر به‌جای فایل، پیام متنی عادی بفرستد."""
    user_id = message.from_user.id
    if _active_feature.get(user_id) == FEATURE_MAP_TO_EXCEL:
        await message.answer("لطفاً یک فایل (عکس، PDF یا TXT/CSV) از نقشه ارسال کنید.")
    else:
        await message.answer(
            "برای شروع، ابتدا یک قابلیت را از منو انتخاب کنید:",
            reply_markup=_build_main_menu_keyboard(),
        )
