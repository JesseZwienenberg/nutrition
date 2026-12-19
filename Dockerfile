# The online version of the app, as Cloud Run runs it.
# GitHub builds and deploys this automatically: see .github/workflows/deploy.yml.
FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    TZ=Europe/Amsterdam \
    NUTRITION_PORT=8080

WORKDIR /app
COPY . .
# Editable install, same as on your PC, so the app finds its files the same way.
# Then compile all Python code (Python's own, the libraries, the app) once, here.
# The base image ships without compiled files and PYTHONDONTWRITEBYTECODE stops
# Python from saving them, so without this every cold start first compiled some
# 6,000 files. Measured 19 December: the first page after 3.5 s, with this 1.0 s.
RUN pip install -e . \
    && python -m compileall -q \
         "$(python -c 'import sysconfig; print(sysconfig.get_path("stdlib"))')" /app/nutrition \
    && useradd --create-home --uid 10001 app \
    && mkdir -p data \
    && chown -R app:app /app
USER app

EXPOSE 8080
CMD ["python", "-m", "nutrition.serve"]
