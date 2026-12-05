FROM python:3.10-slim

WORKDIR /app/backend

COPY backend/requirements.txt ./requirements.txt
RUN pip install --no-cache-dir -r requirements.txt

COPY backend/src ./src
COPY candidates_dataset_unique.csv /app/candidates_dataset_unique.csv
COPY Dashboard /app/Dashboard

ENV DATASET_PATH=/app/candidates_dataset_unique.csv
ENV SCREENING_DB_PATH=/app/backend/data/nexus_hire.db

EXPOSE 8001

CMD ["uvicorn", "src.main:app", "--host", "0.0.0.0", "--port", "8001"]
