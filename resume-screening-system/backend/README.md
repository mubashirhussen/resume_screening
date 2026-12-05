# Nexus Hire — Backend API

FastAPI backend providing batch PDF resume extraction, duplicate detection, leakage-free `LinearSVC` job-role classification, hybrid keyword + semantic JD ranking, SQLite session persistence, and CSV export.

## Prerequisites

- Python 3.10+
- Optional: `sentence-transformers` for dense `all-MiniLM-L6-v2` embeddings (falls back cleanly to TF-IDF cosine similarity when absent)
- Optional: `pymupdf` + `pytesseract` + Tesseract OCR for image-only scanned PDFs

## Setup & Run

```powershell
cd resume-screening-system\backend
.\venv\Scripts\Activate.ps1
pip install -r requirements.txt
uvicorn src.main:app --host 127.0.0.1 --port 8001 --reload
```

- Trained `LinearSVC` role and category models are cached to `data/nexus_models.joblib` (verified by SHA-256 against `candidates_dataset_unique.csv`).
- Uploaded batches, submitted job descriptions, and screening sessions are persisted in `nexus_hire.db` (SQLite).
- The recruiter dashboard is mounted at `/dashboard/dashboard.html`.

## API Endpoints (`/api/screening`)

- `GET /api/screening/health` — Model readiness, active semantic backend, and training profile count.
- `POST /api/screening/resumes/upload` — Batch upload and deduplicate multiple PDFs (`files`).
- `POST /api/screening/jobs` — Validate and save a job description (`job_description`, optional `required_skills`, weights).
- `GET /api/screening/jobs` — List saved job descriptions.
- `POST /api/screening/batches/{batch_id}/rank` — Rank a previously uploaded batch against a `job_id` or inline JD.
- `POST /api/screening/screen` — One-shot multipart screening (`job_description`, optional `required_skills`, weights, `files`).
- `GET /api/screening/sessions` — List recent persisted screening sessions.
- `DELETE /api/screening/sessions/{session_id}` — Delete a persisted screening session.
- `GET /api/screening/results/{session_id}?min_score=0` — Retrieve ranked candidates (optionally filtered by `min_score`).
- `GET /api/screening/results/{session_id}/export?min_score=0` — Download ranked or shortlisted results as CSV.

## Testing

```powershell
.\venv\Scripts\python.exe -m pytest -v
```
