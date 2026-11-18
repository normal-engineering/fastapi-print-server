FROM python:3.12-slim-bookworm

RUN apt-get update && apt-get install -y --no-install-recommends \
        git \
        ca-certificates \
        cups \
        cups-client \
        cups-bsd \
        cups-filters \
        libcups2-dev \
        gcc \
    && rm -rf /var/lib/apt/lists/* \
    && echo "FileDevice Yes" >> /etc/cups/cupsd.conf

ARG GIT_REPO=https://github.com/normal-engineering/fastapi-print-server.git
ARG GIT_REF=main

WORKDIR /app
RUN git clone --depth 1 --branch "${GIT_REF}" "${GIT_REPO}" /app \
    && pip install --no-cache-dir -r requirements.txt

COPY docker-entrypoint.sh /app/docker-entrypoint.sh
RUN chmod +x /app/docker-entrypoint.sh

EXPOSE 6000

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:6000/')"

ENTRYPOINT ["./docker-entrypoint.sh"]
