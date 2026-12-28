ARG BASE=mcr.microsoft.com/dotnet/runtime-deps:10.0
FROM ${BASE}
LABEL org.opencontainers.image.source=https://github.com/actionplatform/images-base
WORKDIR /app
USER $APP_UID
