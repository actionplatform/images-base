ARG BASE=debian:bookworm-slim
FROM ${BASE}
LABEL org.opencontainers.image.source=https://github.com/actionplatform/images-base
RUN apt-get update -qq && apt-get install -y --no-install-recommends ca-certificates && rm -rf /var/lib/apt/lists/* \
 && groupadd --system --gid 65532 nonroot \
 && useradd --system --uid 65532 --gid 65532 --home-dir /app --create-home --no-log-init nonroot
WORKDIR /app
USER 65532:65532
