FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app
COPY actors/echo_fixture/requirements.txt /tmp/requirements.txt
RUN pip install --no-cache-dir -r /tmp/requirements.txt
COPY ai_factory_events /app/ai_factory_events
COPY contracts/events /app/contracts/events
COPY actors/echo_fixture/echo_agent.py /app/echo_agent.py
RUN useradd --system --uid 10001 --create-home echoactor && chown -R echoactor:echoactor /app
USER 10001
ENTRYPOINT []
CMD ["python", "/app/echo_agent.py"]
