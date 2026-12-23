FROM node:24-slim AS agents-sdk

WORKDIR /sdk
COPY webUI/icon/package.json webUI/icon/package-lock.json ./
RUN npm ci --omit=dev

# Single runtime container: serves the static front-end AND API proxies.
# HF Spaces (sdk: docker) routes traffic to $PORT, default 7860.
FROM python:3.11-slim

WORKDIR /app

COPY backend/icon/webServer/requirements.txt /tmp/requirements.txt
RUN pip install --no-cache-dir -r /tmp/requirements.txt

COPY backend/icon/webServer/*.py /app/backend/icon/webServer/
COPY webUI/icon/public /app/webUI/icon/public
COPY webUI/icon/src /app/webUI/icon/src
COPY webUI/dataWindow /app/webUI/dataWindow
COPY --from=agents-sdk /sdk/node_modules/@openai/agents-realtime/dist/bundle/openai-realtime-agents.umd.js /app/webUI/icon/public/vendor/openai-realtime-agents.umd.js

ENV PYTHONPATH=/app

EXPOSE 7860

CMD ["uvicorn", "backend.icon.webServer.app:app", "--host", "0.0.0.0", "--port", "7860"]
