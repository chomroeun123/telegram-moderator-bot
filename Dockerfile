# Dockerfile for Python 3.13 Telegram Moderation Bot
FROM python:3.13-slim

# Set environment variables
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

# Install system dependencies (libarchive-tools + p7zip-full for smart .rar/.7z inspection)
RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    sqlite3 \
    libarchive-tools \
    p7zip-full \
    && rm -rf /var/lib/apt/lists/*

# Install python dependencies
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Copy application source
COPY . .

# Ensure data and logs directories exist
RUN mkdir -p data logs

# Run as non-root user for security
RUN useradd -m botuser && chown -R botuser:botuser /app
USER botuser

EXPOSE 8080

CMD ["python", "bot.py"]
