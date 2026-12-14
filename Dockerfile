FROM python:3.15-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PLAYWRIGHT_BROWSERS_PATH=/ms-playwright \
    PORT=10000

WORKDIR /app

# Install base TLS certificates and curl needed by Debian/Playwright tooling
RUN apt-get update && apt-get install -y --no-install-recommends \
    ca-certificates \
    curl \
    && rm -rf /var/lib/apt/lists/*

# Install Python dependencies first to optimize Docker layer caching
COPY requirements.txt .
RUN pip install --upgrade pip && pip install --no-cache-dir -r requirements.txt

# Install headless Chromium and all required OS shared libraries for Playwright
RUN playwright install --with-deps chromium && rm -rf /var/lib/apt/lists/*

# Copy application code, templates, static assets, datasets, and trained ML models
COPY . .

# Create writable runtime directories (reports & temporary screenshots)
RUN mkdir -p /app/reports /app/screenshots

EXPOSE 10000

# Single worker with threads preserves in-memory SCAN_STORE consistency across routes
# while avoiding multiple Chromium instances competing for memory on Render.
CMD ["sh", "-c", "exec gunicorn --bind 0.0.0.0:${PORT:-10000} --workers 1 --threads 4 --timeout 120 --access-logfile - --error-logfile - app:app"]
