FROM python:3.11-slim

WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends \
    libfreetype6 libpng16-16 && \
    rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .
RUN mkdir -p /app/data/charts

ENV DASHBOARD_HOST=0.0.0.0
ENV PORT=5055

EXPOSE 5055

# Single worker (--workers 1) ensures APScheduler runs exactly once every 15 minutes
CMD ["sh", "-c", "gunicorn --workers 1 --worker-class gthread --threads 8 --timeout 120 --bind 0.0.0.0:${PORT:-5055} wsgi:application"]
