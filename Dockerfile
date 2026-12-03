# Local-only OMEGA backend draft; not a production deployment.
FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PORT=8080
WORKDIR /app
COPY requirements.txt /app/requirements.txt
RUN --mount=type=secret,id=pip_ca,target=/run/secrets/pip_ca.pem \
    if [ -f /run/secrets/pip_ca.pem ]; then export PIP_CERT=/run/secrets/pip_ca.pem; fi; \
    pip install --no-cache-dir -r /app/requirements.txt
COPY backend/ /app/backend/
COPY web/ /app/web/
COPY scripts/omega_acceptance_gate.py /app/scripts/
COPY evidence/omega-100-acceptance.json evidence/omega-100-spec-fingerprints.json /app/evidence/
RUN chmod -R a+rX,go-w /app && \
    useradd --system --uid 10001 --no-create-home appuser && \
    mkdir -p /var/lib/omega && chown 10001:10001 /var/lib/omega
USER 10001:10001
EXPOSE 8080
HEALTHCHECK --interval=30s --timeout=3s --start-period=5s --retries=3 \
 CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8080/api/health', timeout=2).read()"]
CMD ["python", "/app/backend/server.py"]
