FROM python:3.13-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1
ENV HOME=/tmp
ENV ATS_BACKEND_HOST=0.0.0.0
ENV ATS_BACKEND_PORT=420
ENV ATS_PIPER_MODEL_DIR=/models/piper

WORKDIR /app
COPY requirements.txt ./requirements.txt
RUN python -m pip install --no-cache-dir --disable-pip-version-check -r requirements.txt
COPY backend ./backend

EXPOSE 420
CMD ["python", "backend/annoythestreamer.py"]
