FROM python:3.12-slim@sha256:5e2bdb1b0d542d5039cffb8181c65930093949194a65c365dfb1b0fe13a4fa5b
WORKDIR /app
RUN apt-get update && DEBIAN_FRONTEND=noninteractive apt-get upgrade -y --no-install-recommends && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends tzdata ca-certificates tesseract-ocr tesseract-ocr-spa tesseract-ocr-eng && rm -rf /var/lib/apt/lists/*
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY app ./app
COPY alembic.ini ./
COPY migrations ./migrations
RUN groupadd --system app && useradd --system --gid app --home-dir /app app && mkdir -p /app/data/cvs && chown -R app:app /app/data
# G-F: trazabilidad. Deploy-Local.ps1 pasa el commit exacto (git archive) y la referencia aprobada; fuera de un
# despliegue quedan en "dev" y Start-Local.ps1 no las acepta como versión desplegada.
ARG AJH_REVISION=dev
ARG AJH_REF=dev
LABEL org.opencontainers.image.revision=$AJH_REVISION org.opencontainers.image.ref.name=$AJH_REF \
      org.opencontainers.image.title="ai-job-hunter-backend" io.ai-job-hunter.components="api,migrate,pilot-ats"
ENV AJH_REVISION=$AJH_REVISION
USER app:app
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 CMD python -c "import urllib.request; token=open('/run/secrets/api_token').read().strip(); request=urllib.request.Request('http://127.0.0.1:8000/api/health',headers={'Authorization':'Bearer '+token}); urllib.request.urlopen(request,timeout=3).read()"
CMD ["sh", "-c", "alembic upgrade head && uvicorn app.main:app --host 0.0.0.0 --port 8000"]
