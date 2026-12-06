FROM python:3.11-slim

# Prevent .pyc files and ensure stdout/stderr logs appear immediately in docker logs
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

# Create a non-root user for security
RUN useradd --create-home --shell /bin/bash botuser

# Copy package metadata and source code
COPY pyproject.toml README.md ./
COPY src ./src

# Install the package
RUN pip install --upgrade pip && \
    pip install .

USER botuser

# Run the 15-minute scheduled agent continuously
CMD ["jc-trading-ai"]
