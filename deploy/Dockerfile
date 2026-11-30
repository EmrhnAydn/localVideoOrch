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

FROM control AS studio
COPY services/studio services/studio
ENTRYPOINT ["python", "-m", "services.web", "--bind", "0.0.0.0"]
