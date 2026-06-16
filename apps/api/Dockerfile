FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1
ENV PYTHONPATH=/app/apps/api:/app/packages/wc26-model/src

WORKDIR /app

COPY apps/api/requirements.txt ./apps/api/requirements.txt
RUN pip install --no-cache-dir -r apps/api/requirements.txt

COPY apps/api/alembic.ini ./apps/api/alembic.ini
COPY apps/api/alembic ./apps/api/alembic
COPY apps/api/app ./apps/api/app
COPY apps/api/scripts ./apps/api/scripts
COPY apps/api/tests ./apps/api/tests
COPY packages/wc26-model ./packages/wc26-model
COPY data/raw/stage7 ./data/raw/stage7
COPY data/raw/stage7 ./data_seed/raw/stage7
COPY data/support ./data/support
RUN chmod +x ./apps/api/scripts/seed_stage7_raw.sh

WORKDIR /app/apps/api

EXPOSE 8000

CMD ["sh", "-c", "/app/apps/api/scripts/seed_stage7_raw.sh && alembic upgrade head && uvicorn app.main:app --host 0.0.0.0 --port 8000"]
