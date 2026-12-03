FROM node:22.15.0-bookworm-slim AS node
FROM python:3.12.10-slim-bookworm
COPY --from=node /usr/local/bin/node /usr/local/bin/node
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
COPY bot/requirements.lock /app/bot/requirements.lock
RUN apt-get update && apt-get install -y --no-install-recommends libstdc++6 ca-certificates && rm -rf /var/lib/apt/lists/* && pip install --no-cache-dir -r bot/requirements.lock && useradd --uid 10001 --create-home metasystem && mkdir /data && chown metasystem:metasystem /data
COPY index.html build-audit.cjs /app/
COPY audit /app/audit
COPY bot /app/bot
RUN node build-audit.cjs
USER metasystem
CMD ["uvicorn","bot.app:app","--host","0.0.0.0","--port","8000","--no-access-log","--proxy-headers","--forwarded-allow-ips=*"]
