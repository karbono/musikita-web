FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PATH="/app/bin:${PATH}" \
    MUSIKITA_CONFIG_DIR=/config \
    MUSIKITA_STATE_DIR=/data \
    MUSIKITA_MUSIC_ROOT=/music \
    MUSIKITA_MUSIC_DIR=/music \
    MUSIKITA_TRASH_DIR=/music/.papelera \
    MUSIKITA_STAGING_DIR=/music/.ytm-staging \
    MUSIKITA_LISTEN=0.0.0.0:8088

RUN apt-get update && apt-get install -y --no-install-recommends \
      ffmpeg \
      sqlite3 \
      curl \
      tzdata \
    && rm -rf /var/lib/apt/lists/* \
    && useradd --create-home --uid 1000 --shell /usr/sbin/nologin musikita \
    && mkdir -p /app /music /data /config \
    && chown -R musikita:musikita /music /data /config

WORKDIR /app

COPY requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir -r /app/requirements.txt

COPY --chown=musikita:musikita *.py pytest.ini /app/
COPY --chown=musikita:musikita static /app/static
COPY --chown=musikita:musikita bin /app/bin
RUN chmod +x /app/bin/ytm-*

USER musikita

VOLUME ["/music", "/data", "/config"]
EXPOSE 8088

HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
  CMD curl -fsS http://127.0.0.1:8088/manifest.webmanifest > /dev/null || exit 1

CMD ["python", "/app/web.py"]
