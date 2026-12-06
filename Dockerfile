FROM python:3.12-slim AS base
WORKDIR /app
ENV PYTHONPATH=/app/src RECSYS_HOME=/app PYTHONUNBUFFERED=1
COPY requirements-serving.txt .
RUN pip install --no-cache-dir -r requirements-serving.txt --extra-index-url https://download.pytorch.org/whl/cpu
COPY src ./src
COPY configs ./configs

# docker build --target lambda .   (needs ./model_bundle from scripts/export_champion.py)
FROM base AS lambda
RUN pip install --no-cache-dir awslambdaric mangum
COPY model_bundle ./model_bundle
ENV MODEL_BUNDLE=/app/model_bundle RECSYS_ARTIFACTS=/tmp/artifacts
ENTRYPOINT ["python", "-m", "awslambdaric"]
CMD ["recsys.serving.main.handler"]

# docker build --target train .
FROM base AS train
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt --extra-index-url https://download.pytorch.org/whl/cpu
ENTRYPOINT ["python", "-m", "recsys.training.sagemaker_entry"]

# Default target: local API; mount ./artifacts at /app/artifacts.
FROM base AS api
RUN useradd --uid 10001 app && mkdir artifacts && chown app artifacts
USER app
EXPOSE 8000
CMD ["uvicorn", "recsys.serving.main:app", "--host", "0.0.0.0", "--port", "8000", "--no-access-log"]
