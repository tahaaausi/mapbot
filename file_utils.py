# -*- coding: utf-8 -*-
"""
ابزارهای کمکی برای مدیریت فایل‌های موقت:
ساخت پوشه اختصاصی هر کاربر، تشخیص نوع فایل، و پاک‌سازی خودکار.
"""

import os
import shutil
import uuid
import time
from config import TEMP_DIR, AUTO_DELETE_TEMP_FILES


def create_user_session_dir(user_id: int) -> str:
    """
    برای هر درخواست کاربر یک پوشه یکتا (بر اساس user_id + شناسه تصادفی) می‌سازد
    تا فایل‌های کاربران مختلف با هم تداخل نکنند.
    """
    session_id = f"{user_id}_{uuid.uuid4().hex[:8]}"
    session_dir = os.path.join(TEMP_DIR, session_id)
    os.makedirs(session_dir, exist_ok=True)
    return session_dir


def cleanup_session_dir(session_dir: str) -> None:
    """پوشه موقت مربوط به یک درخواست را حذف می‌کند (در صورت فعال بودن این قابلیت)."""
    if not AUTO_DELETE_TEMP_FILES:
        return
    try:
        if os.path.exists(session_dir):
            shutil.rmtree(session_dir, ignore_errors=True)
    except Exception:
        # حذف فایل موقت هرگز نباید باعث کرش ربات شود
        pass


def get_file_extension(filename: str) -> str:
    """پسوند فایل را با حروف کوچک برمی‌گرداند، مثلاً '.pdf' یا '.jpg'."""
    return os.path.splitext(filename)[1].lower()


def cleanup_old_sessions(max_age_seconds: int = 3600) -> None:
    """
    پوشه‌های موقت قدیمی‌تر از max_age_seconds را پاک می‌کند.
    این تابع می‌تواند به‌صورت دوره‌ای (مثلاً هر ساعت) در پس‌زمینه اجرا شود
    تا فضای دیسک سرور پر نشود، حتی اگر پاک‌سازی لحظه‌ای به هر دلیلی انجام نشده باشد.
    """
    if not os.path.exists(TEMP_DIR):
        return
    now = time.time()
    for name in os.listdir(TEMP_DIR):
        path = os.path.join(TEMP_DIR, name)
        try:
            if os.path.isdir(path) and (now - os.path.getmtime(path)) > max_age_seconds:
                shutil.rmtree(path, ignore_errors=True)
        except Exception:
            continue
