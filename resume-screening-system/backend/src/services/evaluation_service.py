from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence
import math

import pandas as pd
from sklearn.metrics import (
    accuracy_score,
    confusion_matrix,
    precision_recall_fscore_support,
)
from sklearn.model_selection import LeaveOneOut, StratifiedKFold

from ..config import settings
from .ai_screening_service import (
    AIScreeningService,
    _build_role_pipeline,
    _skills_only_feature_text,
    clean_experience_level,
    universal_mapper_fixed,
)
from .skill_matcher import normalize_skills


def _load_deduplicated_dataset(dataset_path: Optional[str] = None) -> pd.DataFrame:
    path = Path(dataset_path or settings.DATASET_PATH)
    df = pd.read_csv(path)
    df["skills_list"] = df["skills"].apply(normalize_skills)
    df["skills"] = df["skills_list"].apply(lambda xs: ", ".join(xs))
    df["experience_level"] = df["experience_level"].apply(clean_experience_level)
    df["qualification"] = df["qualification"].fillna("Not specified").astype(str).str.strip()
    df["category"] = df["job_role"].apply(universal_mapper_fixed)
    df["skill_feature_text"] = df["skills_list"].apply(_skills_only_feature_text)
    df["feature_text"] = df.apply(
        lambda r: f"Skills: {r['skills']}. Qualification: {r['qualification']}. Experience Level: {r['experience_level']}.",
        axis=1,
    )
    return df.drop_duplicates(subset=["skills", "job_role"]).reset_index(drop=True)


def evaluate_classification(dataset_path: Optional[str] = None) -> Dict[str, Any]:
    """
    Leakage-free classification evaluation for job_role and category.
    Each CV fold fits TF-IDF + LinearSVC strictly on training indices.
    """
    df = _load_deduplicated_dataset(dataset_path)
    texts = df["skill_feature_text"].tolist()

    # 1. Leave-One-Out CV on all unique profiles for fine-grained job_role
    loo = LeaveOneOut()
    y_role = df["job_role"].tolist()
    loo_preds: List[str] = [""] * len(y_role)
    for train_idx, test_idx in loo.split(texts):
        x_tr = [texts[i] for i in train_idx]
        y_tr = [y_role[i] for i in train_idx]
        x_te = [texts[i] for i in test_idx]
        model = _build_role_pipeline().fit(x_tr, y_tr)
        loo_preds[test_idx[0]] = model.predict(x_te)[0]

    labels_role = sorted(set(y_role))
    role_acc = float(accuracy_score(y_role, loo_preds))
    role_p_mac, role_r_mac, role_f1_mac, _ = precision_recall_fscore_support(
        y_role, loo_preds, average="macro", zero_division=0
    )
    role_p_w, role_r_w, role_f1_w, _ = precision_recall_fscore_support(
        y_role, loo_preds, average="weighted", zero_division=0
    )
    per_p, per_r, per_f1, per_sup = precision_recall_fscore_support(
        y_role, loo_preds, labels=labels_role, zero_division=0
    )
    role_per_class = {
        lbl: {
            "support": int(per_sup[i]),
            "precision": round(float(per_p[i]), 4),
            "recall": round(float(per_r[i]), 4),
            "f1": round(float(per_f1[i]), 4),
        }
        for i, lbl in enumerate(labels_role)
    }
    role_cm = confusion_matrix(y_role, loo_preds, labels=labels_role).tolist()

    # 2. Stratified 3-Fold CV on coarse category (excluding classes with < 3 samples)
    cat_counts = df["category"].value_counts()
    valid_cats = set(cat_counts[cat_counts >= 3].index)
    df_cat = df[df["category"].isin(valid_cats)].reset_index(drop=True)
    skf = StratifiedKFold(n_splits=3, shuffle=True, random_state=42)
    cat_texts = df_cat["skill_feature_text"].tolist()
    y_cat = df_cat["category"].tolist()
    cat_preds = [""] * len(y_cat)
    for train_idx, test_idx in skf.split(cat_texts, y_cat):
        x_tr = [cat_texts[i] for i in train_idx]
        y_tr = [y_cat[i] for i in train_idx]
        x_te = [cat_texts[i] for i in test_idx]
        model = _build_role_pipeline().fit(x_tr, y_tr)
        preds = model.predict(x_te)
        for offset, pred in zip(test_idx, preds):
            cat_preds[offset] = pred

    cat_labels = sorted(set(y_cat))
    cat_acc = float(accuracy_score(y_cat, cat_preds))
    cat_p_mac, cat_r_mac, cat_f1_mac, _ = precision_recall_fscore_support(
        y_cat, cat_preds, average="macro", zero_division=0
    )
    cat_p_w, cat_r_w, cat_f1_w, _ = precision_recall_fscore_support(
        y_cat, cat_preds, average="weighted", zero_division=0
    )

    return {
        "unique_samples": len(df),
        "role_class_count": len(labels_role),
        "class_distribution": {str(k): int(v) for k, v in df["job_role"].value_counts().items()},
        "job_role_loo": {
            "split_method": f"Leave-One-Out CV across {len(df)} deduplicated profiles (no train/test leakage)",
            "accuracy": round(role_acc, 4),
            "macro_precision": round(float(role_p_mac), 4),
            "macro_recall": round(float(role_r_mac), 4),
            "macro_f1": round(float(role_f1_mac), 4),
            "weighted_f1": round(float(role_f1_w), 4),
            "labels": labels_role,
            "confusion_matrix": role_cm,
            "per_class": role_per_class,
        },
        "category_stratified_3fold": {
            "split_method": f"Stratified 3-Fold CV across {len(df_cat)} profiles in {len(cat_labels)} categories with >=3 samples",
            "excluded_categories": sorted(set(df["category"]) - valid_cats),
            "accuracy": round(cat_acc, 4),
            "macro_precision": round(float(cat_p_mac), 4),
            "macro_recall": round(float(cat_r_mac), 4),
            "macro_f1": round(float(cat_f1_mac), 4),
            "weighted_f1": round(float(cat_f1_w), 4),
        },
        "limitations": [
            f"Dataset contains {len(df)} deduplicated synthetic skill-group profiles across {len(labels_role)} fine-grained roles.",
            f"Minimum samples per role: {int(df['job_role'].value_counts().min())}; maximum samples per role: {int(df['job_role'].value_counts().max())}.",
            "98% production accuracy cannot be claimed on synthetic skill profiles alone; collect >=30-50 real labeled resumes per role.",
        ],
    }


def _dcg_at_k(rels: Sequence[int], k: int) -> float:
    return sum((rel / math.log2(idx + 2)) for idx, rel in enumerate(rels[:k]))


def evaluate_jd_matching(
    dataset_path: Optional[str] = None,
    k_values: Sequence[int] = (1, 3, 5),
) -> Dict[str, Any]:
    """
    Evaluate Resume-to-JD ranking against independent benchmark role JDs on deduplicated profiles.
    Relevance is binary (candidate ground-truth job_role == query target role).
    """
    df = _load_deduplicated_dataset(dataset_path)
    service = AIScreeningService(dataset_path=dataset_path, use_sentence_transformers=False)

    candidates = [
        {
            "candidate_id": str(row["candidate_id"]),
            "candidate_name": str(row["candidate_id"]),
            "filename": f"{row['candidate_id']}.txt",
            "skills": list(row["skills_list"]),
            "qualification": row["qualification"],
            "experience_level": row["experience_level"],
            "resume_text": str(row["resume_text"]),
            "feature_text": str(row["feature_text"]),
            "true_role": str(row["job_role"]),
        }
        for _, row in df.iterrows()
    ]
    role_by_cid = {c["candidate_id"]: c["true_role"] for c in candidates}

    # Benchmark role JDs separate from training rows
    benchmark_queries = [
        {
            "target_role": "Backend Developer",
            "jd": "# Job Description: Backend Developer\n**Job Title:** Backend Developer\n## Required Qualifications\n- Experience with Python, SQL, REST APIs, Docker, and Git.",
        },
        {
            "target_role": "Frontend Developer",
            "jd": "# Job Description: Frontend Developer\n**Job Title:** Frontend Developer\n## Required Qualifications\n- Proficiency in JavaScript, TypeScript, React, HTML, and CSS.",
        },
        {
            "target_role": "Data Scientist",
            "jd": "# Job Description: Data Scientist\n**Job Title:** Data Scientist\n## Required Qualifications\n- Strong background in Python, Machine Learning, SQL, Pandas, and Scikit-Learn.",
        },
        {
            "target_role": "DevOps Engineer",
            "jd": "# Job Description: DevOps Engineer\n**Job Title:** DevOps Engineer\n## Required Qualifications\n- Hands-on Docker, Kubernetes, AWS, Linux, and CI/CD pipelines.",
        },
        {
            "target_role": "Mobile Developer",
            "jd": "# Job Description: Mobile Developer\n**Job Title:** Mobile Developer\n## Required Qualifications\n- Experience building mobile apps with Flutter, React Native, or Android SDK.",
        },
    ]

    p_at_k: Dict[int, List[float]] = {k: [] for k in k_values}
    r_at_5: List[float] = []
    mrrs: List[float] = []
    ndcg_5: List[float] = []
    per_query: List[Dict[str, Any]] = []

    for q in benchmark_queries:
        ranked, _, _, _, _ = service.rank_candidates(candidates, q["jd"])
        total_rel = sum(1 for c in candidates if c["true_role"] == q["target_role"])
        rels = [1 if role_by_cid.get(row["candidate_id"]) == q["target_role"] else 0 for row in ranked]

        rr = next((1.0 / (i + 1) for i, rel in enumerate(rels) if rel == 1), 0.0)
        mrrs.append(rr)

        for k in k_values:
            p_at_k[k].append(sum(rels[:k]) / max(1, min(k, len(rels))))

        rec5 = (sum(rels[:5]) / total_rel) if total_rel else 0.0
        r_at_5.append(rec5)

        ideal = sorted(rels, reverse=True)
        idcg = _dcg_at_k(ideal, 5)
        ndcg = (_dcg_at_k(rels, 5) / idcg) if idcg > 0 else 0.0
        ndcg_5.append(ndcg)

        per_query.append(
            {
                "target_role": q["target_role"],
                "relevant_count": total_rel,
                "precision_at_3": round(sum(rels[:3]) / 3.0, 4),
                "recall_at_5": round(rec5, 4),
                "mrr": round(rr, 4),
                "ndcg_at_5": round(ndcg, 4),
            }
        )

    return {
        "query_count": len(benchmark_queries),
        "candidate_pool_size": len(candidates),
        "precision_at_1": round(sum(p_at_k[1]) / len(benchmark_queries), 4),
        "precision_at_3": round(sum(p_at_k[3]) / len(benchmark_queries), 4),
        "precision_at_5": round(sum(p_at_k[5]) / len(benchmark_queries), 4),
        "recall_at_5": round(sum(r_at_5) / len(benchmark_queries), 4),
        "mrr": round(sum(mrrs) / len(benchmark_queries), 4),
        "ndcg_at_5": round(sum(ndcg_5) / len(benchmark_queries), 4),
        "per_query": per_query,
    }
