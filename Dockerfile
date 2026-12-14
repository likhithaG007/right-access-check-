FROM python:3.15-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    DEBIAN_FRONTEND=noninteractive \
    PIP_NO_CACHE_DIR=1 \
    PLAYWRIGHT_BROWSERS_PATH=/ms-playwright \
    PORT=10000

WORKDIR /app

# Install base OS prerequisites including libatomic1 (required by Playwright's Node.js driver)
RUN apt-get update && apt-get install -y --no-install-recommends \
    ca-certificates \
    curl \
    libatomic1 \
    && rm -rf /var/lib/apt/lists/*

# Install Python dependencies first to optimize Docker layer caching
COPY requirements.txt .
RUN pip install --upgrade pip && pip install --no-cache-dir -r requirements.txt

# Refresh apt cache, install Chromium + all required OS shared dependencies, and clean apt cache
RUN apt-get update && playwright install --with-deps chromium && rm -rf /var/lib/apt/lists/*

# Verify Playwright driver (node) starts cleanly and Chromium executable exists
RUN playwright --version && python -c "from pathlib import Path; from playwright.sync_api import sync_playwright; p = sync_playwright().start(); exe = Path(p.chromium.executable_path); p.stop(); assert exe.exists(), f'Chromium executable missing at {exe}'; print('Chromium ready:', exe)"

# Copy application code, templates, static assets, datasets, and trained ML models
COPY . .

# Create writable runtime directories (reports & temporary screenshots)
RUN mkdir -p /app/reports /app/screenshots

EXPOSE 10000

# Single worker with threads preserves in-memory SCAN_STORE consistency across routes
# while avoiding multiple Chromium instances competing for memory on Render.
CMD ["sh", "-c", "exec gunicorn --bind 0.0.0.0:${PORT:-10000} --workers 1 --threads 4 --timeout 120 --access-logfile - --error-logfile - app:app"]
