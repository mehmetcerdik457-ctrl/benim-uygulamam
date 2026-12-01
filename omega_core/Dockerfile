FROM python:3.11-slim
WORKDIR /app
COPY requirements-container.txt /tmp/requirements.txt
RUN python -m pip install --no-cache-dir -r /tmp/requirements.txt \
    && groupadd --gid 10001 omega && useradd --uid 10001 --gid omega --no-create-home omega
COPY main.py security.py container_entry.py /app/omega_core/
USER 10001:10001
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
CMD ["python","-m","uvicorn","omega_core.container_entry:app","--uds","/run/omega-api/omega.sock","--no-access-log","--no-proxy-headers"]
