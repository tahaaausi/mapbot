# این Dockerfile به Render (یا هر PaaS دیگری که از Docker پشتیبانی می‌کند)
# اجازه می‌دهد پکیج‌های سیستمی موردنیاز (Tesseract OCR + Poppler) را نصب کند —
# چیزی که با pip به‌تنهایی ممکن نیست.

FROM python:3.11-slim

# نصب پکیج‌های سیستمی: Tesseract (با زبان فارسی و انگلیسی) و Poppler (برای PDF)
RUN apt-get update && apt-get install -y --no-install-recommends \
    tesseract-ocr \
    tesseract-ocr-fas \
    tesseract-ocr-eng \
    poppler-utils \
    libgl1 \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# ابتدا فقط requirements را کپی می‌کنیم تا کش داکر بهینه بماند
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# کپی بقیه سورس پروژه
COPY . .

# Render مقدار PORT را خودش در متغیر محیطی ست می‌کند
ENV PORT=8080
EXPOSE 8080

CMD ["python", "bot.py"]
