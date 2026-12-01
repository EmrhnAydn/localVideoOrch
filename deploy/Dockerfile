FROM python:3.12.12-slim-bookworm AS control
WORKDIR /app
COPY core core
COPY adapters adapters
COPY services/*.py services/
ENTRYPOINT ["python", "-m", "services.control"]

FROM control AS planner
COPY vendor/VideoTurko/scripts/uret.sh /opt/videoturko/scripts/
COPY vendor/VideoTurko/LICENSE vendor/VideoTurko/NOTICE /opt/videoturko/
ENTRYPOINT ["python", "-m", "services.worker"]

FROM control AS product-studio
COPY deploy/product-linux-requirements.txt /tmp/requirements-product.txt
RUN python -m pip install --no-cache-dir --only-binary=:all: --require-hashes -r /tmp/requirements-product.txt \
    && install -d -m 0700 -o 10001 -g 10002 /state /identity \
    && install -d -m 0750 -o 10001 -g 10002 /broker \
    && install -d -m 0770 -o 10002 -g 10002 /artifacts
COPY services/studio services/studio
USER 10001:10002
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
ENTRYPOINT ["/bin/sh", "-c", "umask 0007; exec python -m services.web --product \"$@\"", "--"]

FROM planner AS product-planner
RUN install -d -m 0770 -o 10002 -g 10002 /artifacts \
    && install -d -m 0700 -o 10002 -g 10002 /worker-locks \
    && install -d -m 0750 -o 10001 -g 10002 /broker
USER 10002:10002
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
ENTRYPOINT ["/bin/sh", "-c", "umask 0007; exec python -m services.worker --product \"$@\"", "--"]

FROM control AS studio
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg && rm -rf /var/lib/apt/lists/*
COPY services/studio services/studio
ENTRYPOINT ["python", "-m", "services.web", "--bind", "0.0.0.0"]
