# CrimeRadar API image for a Hugging Face Space (Docker SDK). build_space.py copies this file to the
# root of the Space bundle, next to backend/ and data/. Hugging Face runs it as user 1000 on port 7860.
FROM python:3.12-slim

RUN useradd -m -u 1000 user && mkdir -p /app && chown user:user /app
WORKDIR /app

# The data team's pipeline (ingest, dbt, export) runs inside the Space once a day.
COPY --chown=user requirements.txt requirements.txt
COPY --chown=user backend/requirements.txt backend/requirements.txt
RUN pip install --no-cache-dir -r requirements.txt -r backend/requirements.txt

COPY --chown=user pipeline pipeline
COPY --chown=user transform transform
COPY --chown=user backend backend
COPY --chown=user data data

ENV CRIMERADAR_DATA_DIR=/app/data \
    HAZARD_MODEL_PATH=/app/data/models/hazard_model.joblib \
    ASSISTANT_LLM=off \
    CRIMERADAR_AUTO_REFRESH=1 \
    CORS_ORIGINS=* \
    PYTHONUNBUFFERED=1

USER user
EXPOSE 7860
CMD ["uvicorn", "--app-dir", "backend", "app.main:app", "--host", "0.0.0.0", "--port", "7860", "--proxy-headers"]
