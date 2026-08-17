FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

COPY requirements.txt .
RUN python -m pip install --upgrade pip \
    && python -m pip install -r requirements.txt

ENV HOME=/tmp/app_home

RUN addgroup --system app \
    && adduser --system --ingroup app app \
    && mkdir -p /tmp/app_home /tmp/fastembed_cache \
    && chown app:app /tmp/app_home /tmp/fastembed_cache

COPY --chown=app:app app ./app
COPY --chown=app:app data ./data
COPY --chown=app:app scripts ./scripts

USER app

EXPOSE 8000

CMD ["python", "-m", "uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
