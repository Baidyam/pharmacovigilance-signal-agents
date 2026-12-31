# pv-signal-agents: one image for the Streamlit app (default), the CLI and the MCP server.
#
#   docker build -t pv-signal-agents .
#   docker run --rm -p 127.0.0.1:8501:8501 --env-file .env -v pv-runs:/app/runs pv-signal-agents
#
# Keys come from --env-file at run time; no .env is copied into the image.

FROM python:3.14-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    # The API response cache; mount a volume here to keep it between containers
    PV_CACHE_DIR=/home/app/.cache/pv-signal-agents

RUN useradd --create-home --uid 1000 app
WORKDIR /app

# Editable install keeps the source at /app, so the app finds evals/, runs/ and
# .streamlit/ beside it, exactly as in a local checkout.
COPY pyproject.toml README.md LICENSE ./
COPY src ./src
RUN pip install -e ".[ui]"

COPY .streamlit ./.streamlit
COPY evals ./evals
RUN mkdir -p runs /home/app/.cache/pv-signal-agents \
    && chown -R app:app runs /home/app/.cache

USER app
EXPOSE 8501 8000
VOLUME ["/app/runs", "/home/app/.cache/pv-signal-agents"]

# Streamlit app. Other commands:
#   docker run ... pv-signal-agents pv-assess atorvastatin rhabdomyolysis
#   docker run ... -p 127.0.0.1:8000:8000 pv-signal-agents pv-mcp --transport http --host 0.0.0.0
CMD ["pv-ui", "--server.address=0.0.0.0", "--server.port=8501", "--server.headless=true"]
