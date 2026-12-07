FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 UPLOAD_DIR=/data/uploads
WORKDIR /srv

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY . .

# Uploaded files live in a volume, which takes over this folder's owner.
RUN useradd --system skillo && mkdir -p /data/uploads && chown -R skillo /data
USER skillo

EXPOSE 8000
HEALTHCHECK --interval=15s --timeout=5s --start-period=60s \
    CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=4)"]

# One process only: the live video room and the exam clock live in it.
# Only the web server can reach this container, so its word on who is calling
# is trusted. Without that, everyone would share one sign-in limit.
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers", "--forwarded-allow-ips", "*"]
