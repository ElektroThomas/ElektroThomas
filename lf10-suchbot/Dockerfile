FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    TZ=Europe/Berlin

RUN apt-get update \
    && apt-get install -y --no-install-recommends tzdata \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY requirements.txt .
RUN pip install -r requirements.txt
COPY . .

# Datenbank, Berichte und E-Mail-Anhänge liegen hier -> als Volume einbinden und sichern
VOLUME ["/app/ausgabe"]
EXPOSE 8080
CMD ["python", "portal.py", "--host", "0.0.0.0", "--port", "8080"]
