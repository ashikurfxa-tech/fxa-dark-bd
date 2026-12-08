FROM python:3.12-slim
# Set --build-arg INSTALL_CLAMAV=1 to bake in ClamAV for upload scanning (adds ~300 MB)
ARG INSTALL_CLAMAV=0
ENV PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 DATA_DIR=/data
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg \
 && if [ "$INSTALL_CLAMAV" = "1" ]; then apt-get install -y --no-install-recommends clamav && freshclam || true; fi \
 && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY requirements.txt .
RUN pip install -r requirements.txt
COPY . .
RUN useradd -m app && mkdir -p /data && chown -R app /data /app
USER app
VOLUME ["/data"]
EXPOSE 8000
HEALTHCHECK CMD python -c "import urllib.request;urllib.request.urlopen('http://127.0.0.1:8000/healthz')" || exit 1
# Big uploads need a long timeout; threads (not many workers) keep the in-memory rate limiter effective
CMD ["gunicorn", "wsgi:app", "-b", "0.0.0.0:8000", "--workers", "1", "--threads", "8", "--timeout", "600"]
