# =============================================================
# Auxchamps Agentic ETL Pipeline — Dockerfile
# Optimized for GCP Cloud Run
# =============================================================

# --- Stage 1: Builder ---
FROM python:3.11-slim AS builder

WORKDIR /app

# Install build dependencies
RUN apt-get update && \
    apt-get install -y --no-install-recommends gcc && \
    rm -rf /var/lib/apt/lists/*

# Install Python dependencies
COPY requirements.txt .
RUN pip install --no-cache-dir --prefix=/install -r requirements.txt

# --- Stage 2: Runtime ---
FROM python:3.11-slim AS runtime

# Install Playwright system dependencies + Chromium
RUN apt-get update && \
    apt-get install -y --no-install-recommends \
        libnss3 \
        libatk1.0-0 \
        libatk-bridge2.0-0 \
        libcups2 \
        libdrm2 \
        libxkbcommon0 \
        libxcomposite1 \
        libxdamage1 \
        libxfixes3 \
        libxrandr2 \
        libgbm1 \
        libpango-1.0-0 \
        libcairo2 \
        libasound2 \
        libatspi2.0-0 \
        libwayland-client0 \
        fonts-liberation \
        fonts-noto-color-emoji \
        && rm -rf /var/lib/apt/lists/*

# Create non-root user for security
RUN groupadd -r etluser && useradd -r -g etluser -m etluser

WORKDIR /app

# Copy Python packages from builder
COPY --from=builder /install /usr/local

# Install Playwright browsers (Chromium only)
RUN playwright install chromium && \
    playwright install-deps chromium

# Copy application code
COPY src/ ./src/
COPY main.py .

# Switch to non-root user
USER etluser

# Cloud Run uses PORT env var (default 8080)
ENV PORT=8080
ENV PYTHONUNBUFFERED=1
ENV PYTHONDONTWRITEBYTECODE=1

# Health check for Cloud Run
HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD python -c "print('healthy')" || exit 1

# Run the ETL pipeline
CMD ["python", "main.py"]
