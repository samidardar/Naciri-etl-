# =============================================================================
# Stage 1: Builder
# Install compiled Python packages (lxml, Pillow) using build tools.
# These tools are NOT included in the runtime image.
# =============================================================================
FROM python:3.11-slim AS builder

WORKDIR /build

RUN apt-get update && apt-get install -y --no-install-recommends \
    gcc \
    g++ \
    libxml2-dev \
    libxslt-dev \
    libjpeg-dev \
    zlib1g-dev \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN pip install --no-cache-dir --prefix=/install -r requirements.txt


# =============================================================================
# Stage 2: Runtime
# Lean image with only Chromium OS dependencies and application code.
# =============================================================================
FROM python:3.11-slim AS runtime

# Chromium runtime OS dependencies (minimal, explicit — NOT playwright --with-deps)
RUN apt-get update && apt-get install -y --no-install-recommends \
    # Chromium core
    libnss3 \
    libnspr4 \
    libatk1.0-0 \
    libatk-bridge2.0-0 \
    libcups2 \
    libxkbcommon0 \
    libxcomposite1 \
    libxdamage1 \
    libxfixes3 \
    libxrandr2 \
    libgbm1 \
    libasound2 \
    libpango-1.0-0 \
    libcairo2 \
    libvulkan1 \
    fonts-liberation \
    # lxml / Pillow runtime
    libxml2 \
    libxslt1.1 \
    libjpeg62-turbo \
    zlib1g \
    && rm -rf /var/lib/apt/lists/*

# Copy compiled Python packages from builder
COPY --from=builder /install /usr/local

# Install Playwright Chromium binary only (OS deps handled above)
RUN playwright install chromium

# Create non-root user (Cloud Run security requirement)
RUN useradd --create-home --shell /bin/bash --uid 1001 appuser

WORKDIR /app

# Copy application source
COPY src/ ./src/
COPY main.py .

# In Cloud Run: Vertex AI auth uses the attached service account automatically
# (Workload Identity — no service account JSON file needed)
# GOOGLE_APPLICATION_CREDENTIALS is only needed for local development.
RUN mkdir -p /app && chown -R appuser:appuser /app

USER appuser

# Cloud Run Jobs: exit code 0 = success, non-zero = failure (triggers retry/alert)
ENTRYPOINT ["python", "main.py"]
