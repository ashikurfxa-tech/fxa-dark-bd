FROM python:3.12-slim
ARG INSTALL_CLAMAV=0
ENV PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 DATA_DIR=/data
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg \
 && if [ "$INSTALL_CLAMAV" = "1" ]; then apt-get install -y --no-install-recommends clamav && freshclam || true; fi \
 && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY requirements.txt .
RUN pip install -r requirements.txt
COPY . .
RUN mkdir -p /data
EXPOSE 8000
CMD ["sh", "-c", "exec gunicorn wsgi:app -b 0.0.0.0:${PORT:-8000} --workers 1 --threads 8 --timeout 600"]
