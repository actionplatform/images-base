ARG BASE=mcr.microsoft.com/dotnet/sdk:10.0
FROM python:3.12-slim AS apbuild
COPY pyproject.toml README.md LICENSE /src/
COPY ap_build /src/ap_build
RUN pip install --no-cache-dir --target /opt/ap-build /src

FROM ${BASE}
LABEL org.opencontainers.image.source=https://github.com/actionplatform/images-base
ARG SDKS="9.0 10.0"
RUN apt-get update -qq \
 && apt-get install -y --no-install-recommends make zip curl python3 \
 && rm -rf /var/lib/apt/lists/* \
 && curl -fsSL https://dot.net/v1/dotnet-install.sh -o /tmp/dotnet-install.sh \
 && for channel in $SDKS; do bash /tmp/dotnet-install.sh --channel "$channel" --install-dir /usr/share/dotnet --no-path; done \
 && rm /tmp/dotnet-install.sh
COPY --from=apbuild /opt/ap-build /opt/ap-build
RUN printf '#!/bin/sh\nexec python3 -m ap_build "$@"\n' > /usr/local/bin/ap-build && chmod +x /usr/local/bin/ap-build
ENV PYTHONPATH=/opt/ap-build AP_LANGUAGE=csharp DOTNET_CLI_TELEMETRY_OPTOUT=1 DOTNET_NOLOGO=1
WORKDIR /w
ENTRYPOINT ["ap-build"]
