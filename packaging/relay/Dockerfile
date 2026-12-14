FROM python:3.12-slim

WORKDIR /app

RUN pip install --no-cache-dir cryptography>=42.0.0 websockets>=12.0

COPY remote/__init__.py remote/__init__.py
COPY remote/crypto.py remote/crypto.py
COPY remote/relay_server.py remote/relay_server.py

ENV APEX_RELAY_HOST=0.0.0.0
ENV APEX_RELAY_PORT=8770

EXPOSE 8770

HEALTHCHECK --interval=30s --timeout=5s --start-period=5s --retries=3 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8770/healthz', timeout=3)" || exit 1

CMD ["python", "-m", "remote.relay_server", "--host", "0.0.0.0", "--port", "8770", "--require-signed"]
