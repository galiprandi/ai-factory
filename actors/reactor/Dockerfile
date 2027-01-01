# MP-30 Reactor container image.
#
# Packages the MP-28 deterministic event-driven Reactor as a pinned container
# image satisfying the repository asset contract
# (contracts/assets/assets.v1.json, identity "reactor"). Functional behavior
# of the Reactor is unchanged: the same reactor_cli.py entrypoint runs the
# same deterministic dependency-release engine. Configuration is injected
# exclusively through the asset-contract environment variables:
#
#   AI_FACTORY_REACTOR_TOPIC            (bus topic to consume)
#   AI_FACTORY_KAFKA_BOOTSTRAP_SERVERS   (broker bootstrap servers)
#
# No credential, provider secret, or host auth state is baked into this
# image. The Reactor needs none.
FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app
COPY requirements.txt /tmp/requirements.txt
RUN pip install --no-cache-dir -r /tmp/requirements.txt
COPY ai_factory_events /app/ai_factory_events
COPY ai_factory_runtime /app/ai_factory_runtime
COPY ai_factory_github /app/ai_factory_github
COPY contracts/events /app/contracts/events
COPY scripts/events/reactor_cli.py /app/reactor_cli.py
RUN useradd --system --uid 10003 --create-home reactor && chown -R reactor:reactor /app
USER 10003
ENTRYPOINT ["python", "/app/reactor_cli.py"]
CMD ["run"]
