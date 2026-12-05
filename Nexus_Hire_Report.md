# Nexus Hire — AI Resume Screening & Candidate Ranking Report

**Project:** Nexus Hire (AI Resume Screening and Candidate Ranking System)  
**Environment:** Python 3.10 / Google Colab & Local Workspace (`resume_screening`)  
**Scope:** Audit of `Resume_screening_dataset.ipynb`, dataset rectification, leakage-free job-role classification, hybrid JD-to-resume matching, automated edge-case testing, recruiter dashboard UI, and next-step roadmap.

---

## 1. Executive Summary

The original Colab notebook (`Resume_screening_dataset.ipynb`) failed immediately with `FileNotFoundError: '/content/sample_data/expanded_resume_dataset.csv'`, contained direct label leakage (`job_role` passed into test features and rule overrides), had substring-collision bugs in `universal_mapper`, and contained 903 duplicate rows out of 1,000 records.

We rectified and extracted the dataset, built a modular 10-cell Colab pipeline (`Nexus_Hire_Improved.ipynb`), separated **job-role classification** from **resume-to-JD matching**, added batch PDF ingestion with edge-case tests, and created a standalone `Dashboard/` UI (`dashboard.html` and `dashboard.css`).

On leakage-free **deduplicated unique profiles** (`n=97`), `LinearSVC` achieved:
- **Category classification (11 non-singleton families, `n=96`, 3-fold StratifiedCV):** `0.9792` Accuracy (`97.92%`), `0.9774` Weighted F1 (`0.9789` Macro F1).
- **Exact `job_role` classification (20 non-singleton roles, `n=95`, 3-fold StratifiedCV):** `0.9474` Accuracy (`94.74%`), `0.9471` Weighted F1 (`0.9483` Macro F1), outperforming the `LogisticRegression` baseline (`0.9263` Accuracy).
- **Separate JD-to-resume matching benchmark (5 target role JDs, TF-IDF cosine fallback):** Mean `Precision@3 = 1.0000`, Mean `MRR = 1.0000`, Top-1 Hit Rate `1.0000`.

---

## 2. Audit Findings on Original Notebook (`Resume_screening_dataset.ipynb`)

| Issue | Observed Root Cause | Impact | Fix Applied |
| :--- | :--- | :--- | :--- |
| **Crash on load** | `pd.read_csv("/content/sample_data/expanded_resume_dataset.csv")` missing | Notebook raised `FileNotFoundError` | Extracted & rectified embedded data into `candidates_dataset_clean.csv` |
| **Label leakage in `X_test`** | `f"{r['skills']} {r['job_role']}"` fed target label as input | Artificial inflation of test accuracy | Built `resume_text` solely from `skills`, `qualification`, and `experience_level` |
| **Rule-based label cheating** | `pinpoint_exact_role(..., hint=row['job_role'])` & `if "MARKETING" in r_up` | Used ground-truth label to predict label | Removed all ground-truth overrides and `hint` leakage |
| **Heavy duplication** | 1,000 rows contained only 97 unique normalized profiles (`903` duplicates) | Random split leaks memorized templates | Deduplicated to `candidates_dataset_unique.csv` before CV/holdout evaluation |
| **Class imbalance / singletons** | `Finance` (1 unique row) and `Video Game Designer` (1 unique row) | Breaks stratified splits across 22 roles | Reported singletons explicitly; filtered `count >= n_splits` for CV |
| **`universal_mapper` collisions** | `"AI"` matched `"BLOCKCHAIN"`; `"PYTHON"` ran before `"FULL STACK"`; Mobile/Game/C# fell to `TECHNICAL SPECIALIST` | Mis-mapped roles (`Blockchain Developer` → `DATA SCIENCE & AI`) | Rewrote `universal_mapper_fixed` with word-token & ordered phrase checks (0 `OTHER` fallbacks) |
| **Formatting & skill typos** | Row `784`: `"Entry,"`; row `810`: `Web3js`; `UI/UX Design` vs `UI/UX`; `Android Development` vs `Android SDK` | Split identical skills/levels into noisy tokens | Cleaned `experience_level` & normalized skill aliases via `SKILL_ALIASES` |
| **Broken CSV export** | `results_df.to_csv("", index=False)` | Failed to write output CSV | Saved cleanly to `NexusHire_Ranked_Results.csv` |

---

## 3. Dataset Audit (`candidates_dataset_clean.csv` vs `candidates_dataset_unique.csv`)

- **Total extracted rows:** `1,000` (`candidate_id` `1`–`1000`, `0` missing values after cleaning)
- **Deduplicated unique profiles:** `97` (`903` exact duplicate templates removed)
- **Unique `job_role` labels:** `22`
- **Unique `category` families:** `12` (`BLOCKCHAIN DEVELOPMENT`, `CYBERSECURITY`, `DATA SCIENCE & AI`, `DESIGN & UI-UX`, `DEVOPS & CLOUD`, `FINANCE`, `GAME DEVELOPMENT`, `HR & RECRUITMENT`, `MANAGEMENT & AGILE`, `MARKETING & SALES`, `MOBILE DEVELOPMENT`, `SOFTWARE & WEB DEVELOPMENT`)
- **Singleton `job_role` classes (`count == 1`):** `Finance` (`1`), `Video Game Designer` (`1`)

---

## 4. Pipeline Architecture (`Nexus_Hire_Improved.ipynb`)

1. **Cells 1–3 — Setup, Normalization & Audit:** Installs Colab dependencies (`pypdf`, `sentence-transformers`, `scikit-learn`, `pandas`, `numpy`), normalizes skills/experience/categories, loads `candidates_dataset_clean.csv`, and creates `df_unique`.
2. **Cell 4 — Batch PDF Ingestion (`extract_text_from_pdf`, `process_resume_batch`):**
   - Flags 0-byte or `< 20`-character PDFs as `empty_or_scanned`.
   - Catches malformed binary PDFs as `corrupted` without halting the batch.
   - Deduplicates identical PDFs via MD5 byte hash and normalized-text hash.
   - Leaves missing education or experience as `"Not specified"` rather than inventing defaults.
3. **Cell 5 — Leakage-Free Job-Role Classification (`build_role_pipeline`):**
   - `FeatureUnion` combining word TF-IDF `(1, 2)` and `char_wb` TF-IDF `(3, 5)` (`sublinear_tf=True`).
   - Compares `LogisticRegression` (`C=2.0`, `class_weight='balanced'`) vs `LinearSVC` (`C=1.5`, `class_weight='balanced'`).
4. **Cell 6 — Hybrid JD Matching & Candidate Ranking (`screen_and_rank_candidates`):**
   - Uses `SentenceTransformer('all-MiniLM-L6-v2')` cosine similarity (with automatic TF-IDF cosine fallback if `sentence_transformers` is absent).
   - Score formula: `overall_score = (keyword_weight * kw_score + semantic_weight * sem_score) * 100` (default `0.55` / `0.45`).
   - Deduplicates candidate profiles prior to ranking and reports `Matched Skills`, `Missing Skills`, `Additional Skills`, `Qualification`, `Experience`, and `Score Explanation`.
5. **Cell 7 — Separate JD-Matching Benchmark (`evaluate_jd_matching`):**
   - Evaluates retrieval quality independently of role classification across 5 benchmark JDs (`Data Scientist`, `Frontend Developer`, `Backend Developer`, `Full Stack Java Developer`, `AIML`).
6. **Cell 8 — Recruiter Results Interface (`run_recruiter_screening`):**
   - Displays ranked candidates in pandas and exports `NexusHire_Ranked_Results.csv`.
7. **Cell 9 — Automated Edge-Case Test Suite:**
   - Verifies empty/corrupted PDFs, missing fields, duplicate suppression, unrelated resumes, and candidate ordering.

---

## 5. Observed Evaluation Results

### 5.1 Job-Role Classification (Python 3.10, `scikit-learn 1.7.2`)

| Task & Split | Model | Accuracy | Precision (W) | Recall (W) | F1 (W) | F1 (Macro) |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: |
| **Category (3-fold CV, unique `n=96`, 11 classes)** | `LogisticRegression` | `0.9792` | `0.9805` | `0.9792` | `0.9774` | `0.9789` |
| **Category (3-fold CV, unique `n=96`, 11 classes)** | `LinearSVC` | `0.9792` | `0.9805` | `0.9792` | `0.9774` | `0.9789` |
| **Category (75/25 holdout, `train=72`, `test=24`)** | `LinearSVC` | `1.0000` | — | — | `1.0000` | — |
| **Exact `job_role` (3-fold CV, unique `n=95`, 20 classes)** | `LogisticRegression` | `0.9263` | `0.9351` | `0.9263` | `0.9277` | `0.9294` |
| **Exact `job_role` (3-fold CV, unique `n=95`, 20 classes)** | `LinearSVC` | `0.9474` | `0.9491` | `0.9474` | `0.9471` | `0.9483` |
| **Exact `job_role` (Full 1,000-row 80/20 split — inflated)** | `LinearSVC` | `0.9900` | — | — | — | — |

**Confusion Matrix Error Analysis (`LinearSVC` on unique profiles):**
- **Category level (`94/96` correct):** `2` of `6` `MOBILE DEVELOPMENT` profiles (Java/Kotlin/REST APIs) were predicted as `SOFTWARE & WEB DEVELOPMENT`.
- **Job-role level (`90/95` diagonal correct across 20×20 matrix):**
  - `Backend Developer` → `Full Stack Java Developer`: `2`
  - `Full Stack Java Developer` → `Backend Developer`: `2`
  - `DevOps Engineer` → `Kubernetes Operations Engineer`: `1`

> **Why `0.9900` on the full 1,000 rows is misleading:** Because the 1,000-row file repeats the same 97 profiles ~10 times each, a random 80/20 split places near-identical copies in both train and test. The deduplicated `StratifiedKFold` scores (`0.9792` category, `0.9474` role) reflect genuine generalization across unseen skill templates.

### 5.2 Separate Resume-to-JD Matching Benchmark (Cell 7, TF-IDF Fallback)

| Target Role JD | Precision@3 | Top-1 Exact Match | MRR | Top-3 Actual Roles |
| :--- | :---: | :---: | :---: | :--- |
| **Data Scientist** | `1.0` | `True` | `1.0` | Data Scientist, Data Scientist, Data Scientist |
| **Frontend Developer** | `1.0` | `True` | `1.0` | Frontend Developer, Frontend Developer, Frontend Developer |
| **Backend Developer** | `1.0` | `True` | `1.0` | Backend Developer, Backend Developer, Backend Developer |
| **Full Stack Java Developer** | `1.0` | `True` | `1.0` | Full Stack Java Developer, Full Stack Java Developer, Full Stack Java Developer |
| **AIML** | `1.0` | `True` | `1.0` | AIML, AIML, AIML |

- **Mean Precision@3:** `1.0000` | **Mean MRR:** `1.0000` | **Top-1 Hit Rate:** `1.0000`
- **Sample Senior Data Scientist Ranking (Cell 8):** Deduplicated `1,000` rows to `97` candidates; Candidate `#1` (`Data Scientist`, `5/5` required skills matched) ranked #1 with `68.71%` (`KW 100% * 0.55 + Sem 30% * 0.45`).

---

## 6. Automated Test Cases Verified

| Test Case | Input / Scenario | Observed Result |
| :--- | :--- | :--- |
| **Empty PDF** | `empty.pdf` (0 bytes) & `scanned_blank.pdf` (blank `reportlab` page) | Returned `status="empty_or_scanned"`, skipped cleanly |
| **Corrupted PDF** | `corrupt.pdf` (malformed header bytes) | Returned `status="corrupted"`, batch continued |
| **Missing information** | `skills=""`, `qualification=None`, `experience_level=None` | `Matched Skills="None"`, `Qualification="Not specified"`, `Experience="Not specified"` |
| **Duplicate resumes** | `exact_match_dup` in DataFrame; `alice_copy.pdf` in PDF batch | Deduplicated (`4` ranked from `5` rows; `alice_copy.pdf` flagged `status="duplicate"`) |
| **Match ordering & unrelated resume** | Exact DS vs partial DS vs HR resume against DS JD | `exact_match` #1, `partial_match` #2, `missing_info`/`unrelated_hr` bottom |

---

## 7. Deliverables & Workspace Artifacts

| Artifact | Purpose |
| :--- | :--- |
| `candidates_dataset_clean.csv` | Rectified 1,000-row dataset with normalized skills, experience, leakage-free `resume_text`, and fixed `category` |
| `candidates_dataset_unique.csv` | Deduplicated 97 unique candidate profiles for valid model training/evaluation |
| `Nexus_Hire_Improved.ipynb` | Complete 10-cell Google Colab notebook (PDF extraction, role classifier, MiniLM + keyword matcher, structured JD parsing, tests) |
| `NexusHire_Ranked_Results.csv` | Ranked output table exported from Cell 8 (97 deduplicated candidates) |
| `Dashboard/dashboard.html` & `Dashboard/dashboard.css` | FastAPI-connected dark-theme recruiter UI (structured JD presets, multi-PDF upload, weight slider, past-session loader/delete, evaluated-skills summary, CSV export) |
| `resume-screening-system/backend/` | FastAPI screening API (`/api/screening/*`), `.joblib` model cache (`nexus_models.joblib`), SQLite persistence (`nexus_hire.db`), OCR fallback, and 7 pytest integration tests |
| `resume-screening-system/frontend/` | React + TypeScript UI aligned with `/api/screening/*` (`tsc --noEmit` + `vite build` clean) |
| `Nexus_Hire_Report.md` | This project audit, implementation, and evaluation report |

---

## 8. Full-Stack Integration & Verification Summary

- **FastAPI Backend (`resume-screening-system/backend`):**
  - Endpoints implemented: `GET /api/screening/health`, `POST /api/screening/resumes/upload`, `POST /api/screening/jobs`, `POST /api/screening/batches/{batch_id}/rank`, `POST /api/screening/screen`, `GET /api/screening/sessions`, `DELETE /api/screening/sessions/{session_id}`, `GET /api/screening/results/{session_id}`, and `GET /api/screening/results/{session_id}/export`.
  - Structured markdown JD parsing (`extract_jd_core_sections`) separates `Required Qualifications` / `Key Responsibilities` from `Preferred Qualifications` and `Application Requirements`.
  - Extracts explicit `candidate_name` and `experience_years` when present, supports optional PyMuPDF + Tesseract OCR fallback, persists trained models via `joblib`, and persists batches/jobs/sessions in SQLite.
  - Verified with `pytest tests\test_screening_api.py -v`: **`7 passed`**.
- **Frontend (`Dashboard/` & `resume-screening-system/frontend`):**
  - `Dashboard/dashboard.html` serves live from FastAPI at `/dashboard/dashboard.html` (`http://127.0.0.1:8001/dashboard/dashboard.html`).
  - `resume-screening-system/frontend`: `npx tsc --noEmit` and `npm run build` both passed with exit code `0`.

---

## 9. Known Limitations & Recommended Next Steps

1. **Synthetic sample size (`n=97` unique profiles):** Genuine 98%+ accuracy across all 22 fine-grained roles on real-world resumes requires expanding non-duplicate labeled resumes (especially for `Finance`, `Video Game Designer`, `AIML`, `C# Developer`, `PHP Developer`, `Backend Developer`, and `Mobile Developer`).
2. **Colab `all-MiniLM-L6-v2` & OCR runtime verification:** Local testing ran the TF-IDF cosine fallback because `sentence-transformers` / `torch` and Tesseract OCR were not installed locally; execute Cell 1 in Google Colab to run full `all-MiniLM-L6-v2` embeddings.
3. **Live browser UI & legacy DB stubs:** Browser automation could not attach locally because Chrome remote debugging (`DevToolsActivePort`) was disabled; additionally, legacy scaffolded DB/auth stubs (`resumes.py`, `jobs.py`, `auth.py`) remain separate from `/api/screening/*` if multi-user authentication is added later.
