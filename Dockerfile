FROM oven/bun:1 AS bun
FROM node:24-bookworm-slim AS workbench
COPY --from=bun /usr/local/bin/bun /usr/local/bin/bun
WORKDIR /webui
COPY omokage/webui/package.json omokage/webui/bun.lock ./
RUN bun install --frozen-lockfile
COPY omokage/webui/ ./
RUN npm run build

FROM python:3.11-slim AS build
WORKDIR /src
COPY pyproject.toml README.md LICENSE ./
COPY licenses/ licenses/
COPY omokage/ omokage/
COPY --from=workbench /webui/dist/ omokage/webui/dist/
RUN python -m pip wheel --no-deps --wheel-dir /wheels .

FROM python:3.11-slim
ARG EXTRAS=tags
ENV OMOKAGE_DATA_DIR=/data/state OMOKAGE_MODEL_DIR=/data/models
COPY --from=build /wheels /wheels
RUN python -m pip install --no-cache-dir "/wheels/$(ls /wheels)[${EXTRAS}]" && rm -r /wheels
VOLUME ["/data"]
EXPOSE 7870
CMD ["omokage", "webui", "--host", "0.0.0.0", "--port", "7870", "--strict-port"]
