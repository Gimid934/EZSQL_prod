FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    EZSQL_DATA_DIR=/data
WORKDIR /app

COPY backend/requirements-runtime.txt /app/backend/requirements-runtime.txt
RUN python -m pip install --no-cache-dir -r backend/requirements-runtime.txt \
    && useradd --create-home --uid 10001 ezsql \
    && mkdir /data \
    && chown ezsql:ezsql /data

COPY backend/__init__.py backend/app.py backend/lessons.json /app/backend/
COPY docs/api-contract.json /app/docs/api-contract.json

USER ezsql
EXPOSE 8000
CMD ["python", "-m", "uvicorn", "backend.app:app", "--host", "0.0.0.0", "--port", "8000"]
