FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUTF8=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

# tzdata нужен, чтобы TZ из docker-compose корректно влиял на время в уведомлениях
RUN apt-get update \
    && apt-get install -y --no-install-recommends tzdata \
    && rm -rf /var/lib/apt/lists/*

# Сначала зависимости — слой кэшируется, пока не меняется requirements.txt
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

COPY run.py ./
COPY app ./app

RUN mkdir -p /app/data

VOLUME ["/app/data"]

STOPSIGNAL SIGTERM

CMD ["python", "run.py"]
