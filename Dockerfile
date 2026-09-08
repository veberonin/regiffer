FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    WORK_DIR=/tmp/regiffer \
    DB_PATH=/data/regiffer.db

WORKDIR /srv

# ffmpeg приезжает статическим бинарём вместе с пакетом imageio-ffmpeg,
# поэтому системный ffmpeg ставить не нужно — образ остаётся лёгким.
COPY requirements.txt ./
RUN pip install -r requirements.txt

COPY app ./app
COPY tests ./tests

RUN mkdir -p /data /tmp/regiffer
VOLUME ["/data"]

CMD ["python", "-m", "app"]
