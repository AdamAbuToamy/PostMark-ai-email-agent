FROM python:3.12-slim-bookworm
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 DJANGO_SETTINGS_MODULE=portal.settings
WORKDIR /app
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt && pip check \
    && groupadd -g 1000 portal && useradd -u 1000 -g portal --no-create-home portal
COPY --chown=1000:1000 manage.py ./
COPY --chown=1000:1000 portal/ ./portal/
USER 1000:1000
CMD ["gunicorn", "portal.wsgi:application", "--bind", "0.0.0.0:9000", "--workers", "2", "--threads", "2", "--timeout", "30", "--error-logfile", "-"]
