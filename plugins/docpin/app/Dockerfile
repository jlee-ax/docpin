FROM python:3.12-slim@sha256:423ed6ab25b1921a477529254bfeeabf5855151dc2c3141699a1bfc852199fbf

ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1
ENV HOST=0.0.0.0
ENV PORT=8765
ENV DATA_DIR=/data

WORKDIR /app
COPY server.py index.html robots.txt ./
COPY agent_settings.py agent_updates.py quick_document.py ./
COPY paper_agent ./paper_agent
COPY extensions ./extensions
COPY skills ./skills
COPY scripts ./scripts
COPY assets ./assets
COPY vendor ./vendor

RUN useradd --create-home --shell /usr/sbin/nologin appuser \
    && mkdir -p /data \
    && chown -R appuser:appuser /data /app

USER appuser
EXPOSE 8765

CMD ["python3", "server.py"]
