# AWAS web app. Build: docker build -t awas .   Run: see docker-compose.yml
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

COPY requirements.txt .
RUN pip install -r requirements.txt

COPY . .

# Static files are collected at build time with throwaway values; real
# secrets are only given when the container runs.
RUN DJANGO_ENV=production SECRET_KEY=build-only-not-secret ALLOWED_HOSTS=localhost \
    DB_ENGINE=sqlite3 python manage.py collectstatic --noinput

# The app runs as a normal user. The uploads folder must exist and belong to
# that user before Docker mounts a volume on it, or uploads fail.
RUN useradd --create-home awas && mkdir -p /app/media && chown -R awas /app
USER awas

EXPOSE 8000
# Apply migrations, then serve. PORT is set by the host (Render), default 8000.
CMD ["sh", "-c", "python manage.py migrate --noinput && gunicorn awas_project.wsgi:application --bind 0.0.0.0:${PORT:-8000} --workers ${WEB_CONCURRENCY:-3} --timeout 60 --access-logfile -"]
