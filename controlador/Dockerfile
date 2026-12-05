FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONWARNINGS="ignore:pkg_resources is deprecated:UserWarning"

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .
RUN groupadd --system app \
    && useradd --system --create-home --gid app app \
    && mkdir -p /data \
    && chown -R app:app /app /data

USER app

CMD ["python", "main.py"]
