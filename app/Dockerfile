FROM python:3.12-slim

ARG APP_VERSION=dev
ENV APP_VERSION=${APP_VERSION} \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY app.py .

# Run as a non-root user (common Kyverno / security policy requirement)
RUN useradd --uid 10001 --no-create-home appuser
USER 10001

EXPOSE 8080
# --worker-tmp-dir /dev/shm lets the container run with a read-only root filesystem
CMD ["gunicorn", "--bind", "0.0.0.0:8080", "--workers", "2", "--threads", "2", \
     "--keep-alive", "75", \
     "--worker-tmp-dir", "/dev/shm", "--access-logfile", "-", "app:app"]