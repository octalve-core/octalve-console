FROM python:3.12-slim-bookworm
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /opt/octalve/backend
COPY backend/requirements.txt .
RUN python -m pip install --no-cache-dir -r requirements.txt && python -m pip check
COPY backend/ ./
USER 10001:10001
HEALTHCHECK --interval=2m --timeout=30s --retries=3 --start-period=4m CMD ["python", "scripts/commercial_worker.py", "--health"]
ENTRYPOINT ["python","scripts/commercial_worker.py"]
