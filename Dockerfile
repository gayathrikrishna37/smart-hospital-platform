# One image for every service; SERVICE selects which ASGI app to run.
FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PYTHONPATH=/app DATA_DIR=/app/data/runtime PORT=8000
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY common ./common
COPY services ./services
COPY agents ./agents
COPY frontend ./frontend
COPY data/kb ./data/kb
RUN useradd -u 10001 -m app && mkdir -p /app/data/runtime && chown -R app /app/data
USER app
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=3s CMD python -c "import urllib.request,os;urllib.request.urlopen(f'http://127.0.0.1:{os.environ[\"PORT\"]}/health')" || exit 1
# SERVICE=gateway|identity|patient|doctor_staff|appointment|emr|lab|pharmacy|billing|bed_ward|notification|broker|agents
CMD ["sh", "-c", "if [ \"$SERVICE\" = agents ]; then M=agents.app:app; else M=services.${SERVICE:-gateway}.app:app; fi; exec uvicorn $M --host 0.0.0.0 --port $PORT --proxy-headers"]
