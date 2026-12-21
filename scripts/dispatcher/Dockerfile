FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app
COPY requirements.txt /tmp/requirements.txt
RUN pip install --no-cache-dir -r /tmp/requirements.txt
COPY ai_factory_events /app/ai_factory_events
COPY ai_factory_runtime /app/ai_factory_runtime
COPY contracts /app/contracts
COPY scripts/events/dispatcher_cli.py /app/dispatcher_cli.py
RUN useradd --system --uid 10002 --create-home dispatcher && chown -R dispatcher:dispatcher /app
USER 10002
ENTRYPOINT ["python", "/app/dispatcher_cli.py"]
CMD ["run"]
