FROM python:3.12-slim AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

COPY pyproject.toml ./
COPY app ./app

RUN pip install --upgrade pip && pip install .

RUN addgroup --system reviseflow \
    && adduser --system --ingroup reviseflow reviseflow \
    && mkdir -p /data/uploads \
    && chown -R reviseflow:reviseflow /app /data/uploads

USER reviseflow

ENV LOCAL_STORAGE_PATH=/data/uploads

EXPOSE 8000

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
