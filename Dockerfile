FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

# ffmpeg/ffprobe are required to convert synthesized MP3 into OGG/Opus voice notes.
RUN apt-get update \
    && apt-get install -y --no-install-recommends ffmpeg \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

COPY app ./app

RUN useradd --create-home --uid 10001 bot \
    && mkdir -p /data /models \
    && chown -R bot:bot /app /data /models

USER bot

ENV DB_PATH=/data/bot.db \
    WHISPER_DOWNLOAD_ROOT=/models

CMD ["python", "-m", "app.main"]
