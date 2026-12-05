# Nexus Hire — AI Resume Screening System

Nexus Hire is a full-stack AI Resume Screening and Candidate Ranking application built with FastAPI, scikit-learn, `pypdf`, SQLite persistence, a standalone HTML/CSS recruiter dashboard (`../Dashboard/`), a React + TypeScript frontend (`frontend/`), and a Google Colab pipeline (`../Nexus_Hire_Improved.ipynb`).

## Workspace Structure

- `../candidates_dataset_clean.csv` & `../candidates_dataset_unique.csv`: Cleaned dataset (1,000 rows → 97 deduplicated unique synthetic profiles).
- `../Nexus_Hire_Improved.ipynb`: 10-cell Google Colab pipeline with `all-MiniLM-L6-v2` embeddings, leakage-free `LinearSVC` role evaluation, JD-matching benchmarks, and edge-case tests.
- `../Dashboard/dashboard.html` & `../Dashboard/dashboard.css`: Recruiter dashboard served directly by FastAPI at `/dashboard/dashboard.html`.
- `backend/`: FastAPI screening API, PDF parser, `LinearSVC` role classifier, hybrid scorer, SQLite session store, and pytest suite.
- `frontend/`: React + TypeScript + Vite web frontend wired to `/api/screening/*`.

## Quick Start (Backend + Recruiter Dashboard)

1. Navigate to `backend` and activate the Python 3.10 virtual environment:
   ```powershell
   cd backend
   .\venv\Scripts\Activate.ps1
   pip install -r requirements.txt
   ```
2. Start the FastAPI server (port `8001` avoids conflicts if port `8000` is occupied):
   ```powershell
   uvicorn src.main:app --host 127.0.0.1 --port 8001 --reload
   ```
3. Open `http://127.0.0.1:8001/dashboard/dashboard.html` in your browser.

## Quick Start (React Frontend)

```powershell
cd frontend
npm install
npx tsc --noEmit
npm run build
npm run dev
```

## Running Tests

```powershell
cd backend
.\venv\Scripts\python.exe -m pytest -v
```
