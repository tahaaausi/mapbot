# -*- coding: utf-8 -*-
"""
نقطه ورود اصلی ربات.
اجرای این فایل، ربات را با aiogram روشن می‌کند.

اجرا (لوکال):
    python bot.py

نکته درباره هاست‌های PaaS (مثل Render):
    این پلتفرم‌ها در پلن رایگان معمولاً فقط از «Web Service» پشتیبانی می‌کنند،
    یعنی برنامه باید یک پورت HTTP باز کند وگرنه هاست فکر می‌کند برنامه کرش کرده.
    به همین دلیل یک وب‌سرور بسیار سبک (health-check) کنار پولینگ ربات اجرا می‌شود.
    این وب‌سرور کاری با تلگرام ندارد و فقط برای زنده نگه‌داشتن سرویس در Render است.
"""

import os
import asyncio
import logging

from aiohttp import web
from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode

from config import BOT_TOKEN
from handlers import router
from utils.file_utils import cleanup_old_sessions

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
)
logger = logging.getLogger(__name__)


async def _periodic_cleanup(interval_seconds: int = 1800):
    """هر نیم‌ساعت پوشه‌های موقت قدیمی را پاک می‌کند تا فضای دیسک پر نشود."""
    while True:
        try:
            cleanup_old_sessions()
        except Exception:
            logger.exception("خطا در پاک‌سازی دوره‌ای فایل‌های موقت")
        await asyncio.sleep(interval_seconds)


async def _start_health_server():
    """
    یک وب‌سرور بسیار ساده که فقط به درخواست‌های GET با 'OK' پاسخ می‌دهد.
    - Render (و مشابه آن) از این پورت باز برای تشخیص «زنده بودن سرویس» استفاده می‌کند.
    - همچنین می‌توانید از سرویس‌های رایگان مثل UptimeRobot برای پینگ گرفتن از این
      آدرس هر ۵-۱۰ دقیقه استفاده کنید تا سرویس رایگان Render به خواب نرود.
    """
    port = int(os.environ.get("PORT", 8080))

    async def handle_ping(request):
        return web.Response(text="Bot is alive ✅")

    app = web.Application()
    app.router.add_get("/", handle_ping)

    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "0.0.0.0", port)
    await site.start()
    logger.info("وب‌سرور سلامت روی پورت %s فعال شد.", port)


async def main():
    if not BOT_TOKEN or BOT_TOKEN == "PUT_YOUR_TELEGRAM_BOT_TOKEN_HERE":
        raise RuntimeError(
            "توکن ربات تنظیم نشده است! "
            "توکن را در فایل config.py یا متغیر محیطی BOT_TOKEN قرار دهید."
        )

    bot = Bot(token=BOT_TOKEN, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
    dp = Dispatcher()
    dp.include_router(router)

    # اجرای پاک‌سازی خودکار در پس‌زمینه
    asyncio.create_task(_periodic_cleanup())

    # اجرای وب‌سرور سلامت (لازم برای Render Free Web Service)
    asyncio.create_task(_start_health_server())

    logger.info("ربات در حال اجراست...")
    await bot.delete_webhook(drop_pending_updates=True)
    await dp.start_polling(bot)


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except (KeyboardInterrupt, SystemExit):
        logger.info("ربات متوقف شد.")
