# One image for the api, worker and seed services (ARCHITECTURE §5).
FROM python:3.15-slim

# No .pyc files in the mounted source; logs appear immediately
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /code

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

# Never run the app as root (Celery also refuses to run quietly as root)
RUN useradd --create-home pramaan
USER pramaan

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
