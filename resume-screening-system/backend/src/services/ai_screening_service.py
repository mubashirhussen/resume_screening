import csv
import hashlib
import html
import io
import os
import re
import shutil
import subprocess
import tempfile
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np
import joblib
import pandas as pd
from pypdf import PdfReader
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity
from sklearn.pipeline import FeatureUnion, Pipeline
from sklearn.svm import LinearSVC

from ..config import settings
from ..utils.logger import setup_logger

logger = setup_logger("nexus_hire.screening")

SKILL_ALIASES: Dict[str, str] = {
    "web3js": "Web3",
    "ui/ux design": "UI/UX",
    "android development": "Android SDK",
    "ml": "Machine Learning",
    "dl": "Deep Learning",
    "js": "JavaScript",
    "ts": "TypeScript",
    "oop": "Object-Oriented Programming",
    "unit tests": "Unit Testing",
}

DEFAULT_EXTRA_SKILLS = {
    "PyTorch",
    "Scikit-Learn",
    "FastAPI",
    "Flask",
    "Django",
    "Git",
    "GraphQL",
    "Go",
    "Rust",
    "Power BI",
    "Spark",
    "Python",
    "SQL",
    "Java",
    "React",
    "TypeScript",
    "JavaScript",
    "HTML",
    "CSS",
    "TensorFlow",
    "Machine Learning",
    "Deep Learning",
    "NLP",
    "Spring",
    "Spring Boot",
    "Microservices",
    "REST APIs",
    "JSON",
    "Docker",
    "Kubernetes",
    "AWS",
    "Linux",
    "CI/CD",
    "pytest",
    "unittest",
    "Unit Testing",
    "Object-Oriented Programming",
    "Communication",
    "Teamwork",
    "Problem Solving",
}

EDU_PATTERN = re.compile(
    r"((?:Ph\.?D\.?|Doctorate|Master'?s?|M\.?Sc\.?|M\.?Tech\.?|MBA|"
    r"Bachelor'?s?|B\.?Sc\.?|B\.?Tech\.?|B\.?E\.?)\s+(?:in|of)?\s*[A-Za-z &/]+)",
    re.IGNORECASE,
)


def normalize_skills(skills_input: Any) -> List[str]:
    """Normalize a comma-separated string or iterable of skills without duplicates."""
    if skills_input is None or (isinstance(skills_input, float) and np.isnan(skills_input)):
        return []
    if isinstance(skills_input, str):
        raw_items = [s.strip() for s in skills_input.split(",") if s.strip()]
    else:
        raw_items = [str(s).strip() for s in skills_input if str(s).strip()]

    cleaned: List[str] = []
    seen = set()
    for item in raw_items:
        canon = SKILL_ALIASES.get(item.lower(), item)
        key = canon.lower()
        if key not in seen:
            seen.add(key)
            cleaned.append(canon)
    return cleaned


def clean_experience_level(value: Optional[str]) -> str:
    if value is None or (isinstance(value, float) and np.isnan(value)):
        return "Not specified"
    cleaned = re.sub(r"[^A-Za-z]", "", str(value)).strip().title()
    return cleaned if cleaned in {"Entry", "Mid", "Senior"} else "Not specified"


def universal_mapper_fixed(role_name: str) -> str:
    """Map job titles into professional families without substring collisions."""
    r = re.sub(r"[^A-Z0-9+#/\s]", " ", str(role_name).upper()).strip()
    tokens = set(r.split())

    if any(k in r for k in ["PROJECT MANAGER", "AGILE", "SCRUM", "PRODUCT MANAGER"]):
        return "MANAGEMENT & AGILE"
    if "HR" in tokens or any(k in r for k in ["HUMAN RESOURCE", "RECRUIT", "TALENT"]):
        return "HR & RECRUITMENT"
    if any(k in r for k in ["MARKETING", "SEO", "PPC", "DIGITAL MARKETING"]):
        return "MARKETING & SALES"
    if any(k in r for k in ["FINANCE", "PORTFOLIO", "INVESTMENT", "BANKING", "ACCOUNTING"]):
        return "FINANCE"
    if any(k in r for k in ["CYBERSECURITY", "SECURITY", "PENETRATION", "INFOSEC"]):
        return "CYBERSECURITY"
    if any(k in r for k in ["DEVOPS", "KUBERNETES", "DOCKER", "CLOUD", "SRE"]):
        return "DEVOPS & CLOUD"
    if any(k in r for k in ["BLOCKCHAIN", "SOLIDITY", "WEB3"]):
        return "BLOCKCHAIN DEVELOPMENT"
    if any(k in r for k in ["GAME DEVELOPER", "GAME DESIGNER", "VIDEO GAME"]):
        return "GAME DEVELOPMENT"
    if any(k in r for k in ["MOBILE DEVELOPER", "IOS", "ANDROID"]):
        return "MOBILE DEVELOPMENT"
    if any(k in r for k in ["DESIGNER", "UI/UX", "UI UX"]):
        return "DESIGN & UI-UX"
    if any(
        k in r
        for k in [
            "FULL STACK",
            "FRONTEND",
            "BACKEND",
            "WEB DEVELOPER",
            "PHP DEVELOPER",
            "C# DEVELOPER",
            "SOFTWARE ENGINEER",
        ]
    ):
        return "SOFTWARE & WEB DEVELOPMENT"
    if any(k in r for k in ["DATA SCIENTIST", "DATA ANALYST", "MACHINE LEARNING", "AIML", "DEEP LEARNING"]):
        return "DATA SCIENCE & AI"
    return "OTHER"


def extract_text_from_pdf_bytes(raw_bytes: bytes, filename: str = "resume.pdf") -> Dict[str, str]:
    """Extract text from PDF bytes while handling empty, scanned, or corrupted files."""
    if not raw_bytes:
        return {"status": "empty_or_scanned", "text": "", "error": "File is 0 bytes.", "method": "none"}
    try:
        reader = PdfReader(io.BytesIO(raw_bytes))
        pages_text = [(page.extract_text() or "").strip() for page in reader.pages]
        full_text = "\n".join(p for p in pages_text if p).strip()
        if len(full_text) >= 20:
            return {"status": "ok", "text": full_text, "error": "", "method": "pdf_text"}

        ocr_text = _try_ocr_pdf_bytes(raw_bytes)
        if len(ocr_text) >= 20:
            return {"status": "ok", "text": ocr_text, "error": "", "method": "ocr"}

        return {
            "status": "empty_or_scanned",
            "text": full_text,
            "error": "No extractable text found (empty or scanned image PDF).",
            "method": "none",
        }
    except Exception as exc:
        logger.warning("Failed to parse PDF file '%s': %s", Path(filename).name, type(exc).__name__)
        return {
            "status": "corrupted",
            "text": "",
            "error": f"Unreadable or corrupted PDF ({type(exc).__name__}).",
            "method": "none",
        }


def extract_text_from_docx_bytes(raw_bytes: bytes, filename: str = "resume.docx") -> Dict[str, str]:
    """Extract paragraph text from DOCX bytes using stdlib zipfile + XML without extra dependencies."""
    if not raw_bytes:
        return {"status": "empty_or_scanned", "text": "", "error": "File is 0 bytes.", "method": "none"}
    try:
        with zipfile.ZipFile(io.BytesIO(raw_bytes)) as zf:
            if "word/document.xml" not in zf.namelist():
                return {
                    "status": "corrupted",
                    "text": "",
                    "error": "Invalid DOCX archive (missing word/document.xml).",
                    "method": "none",
                }
            xml_bytes = zf.read("word/document.xml")
        root = ET.fromstring(xml_bytes)
        paragraphs: List[str] = []
        for p in root.iter():
            if p.tag.endswith("}p"):
                runs = [node.text for node in p.iter() if node.tag.endswith("}t") and node.text]
                line = "".join(runs).strip()
                if line:
                    paragraphs.append(line)
        full_text = "\n".join(paragraphs).strip()
        if len(full_text) < 20:
            return {
                "status": "empty_or_scanned",
                "text": full_text,
                "error": "No extractable text found in DOCX file.",
                "method": "none",
            }
        return {"status": "ok", "text": full_text, "error": "", "method": "docx_text"}
    except Exception as exc:
        logger.warning("Failed to parse DOCX file '%s': %s", Path(filename).name, type(exc).__name__)
        return {
            "status": "corrupted",
            "text": "",
            "error": f"Unreadable or corrupted DOCX ({type(exc).__name__}).",
            "method": "none",
        }


IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".tiff", ".tif", ".gif"}
TEXT_EXTENSIONS = {".txt", ".md", ".csv", ".json", ".log", ".yaml", ".yml"}
HTML_EXTENSIONS = {".html", ".htm", ".xml"}


def _find_tesseract_exe() -> Optional[str]:
    found = shutil.which("tesseract")
    if found:
        return found
    for candidate in (
        r"C:\Program Files\Tesseract-OCR\tesseract.exe",
        r"C:\Program Files (x86)\Tesseract-OCR\tesseract.exe",
    ):
        if os.path.exists(candidate):
            return candidate
    return None


def _run_ocr_on_pil_image(img: Any) -> Optional[str]:
    """Run OCR using pytesseract if available, else direct tesseract CLI."""
    try:
        import pytesseract

        return (pytesseract.image_to_string(img) or "").strip()
    except Exception:
        pass

    tesseract_exe = _find_tesseract_exe()
    if not tesseract_exe:
        return None

    with tempfile.TemporaryDirectory() as tmpdir:
        tmp_img = Path(tmpdir) / "page.png"
        img.convert("RGB").save(tmp_img, format="PNG")
        proc = subprocess.run(
            [tesseract_exe, str(tmp_img), "stdout"],
            capture_output=True,
            text=True,
            timeout=30,
        )
        if proc.returncode != 0:
            return None
        return (proc.stdout or "").strip()


def extract_text_from_image_bytes(raw_bytes: bytes, filename: str = "resume.png") -> Dict[str, str]:
    """Extract text from image resumes using Pillow + Tesseract OCR."""
    if not raw_bytes:
        return {"status": "empty_or_scanned", "text": "", "error": "File is 0 bytes.", "method": "none"}
    try:
        from PIL import Image

        with Image.open(io.BytesIO(raw_bytes)) as img:
            img.load()
            ocr_text = _run_ocr_on_pil_image(img)
    except Exception as exc:
        logger.warning("Failed to open image file '%s': %s", Path(filename).name, type(exc).__name__)
        return {
            "status": "corrupted",
            "text": "",
            "error": f"Unreadable or corrupted image ({type(exc).__name__}).",
            "method": "none",
        }

    if ocr_text is None:
        return {
            "status": "ocr_unavailable",
            "text": "",
            "error": "Tesseract OCR is unavailable to read image resumes.",
            "method": "none",
        }
    if len(ocr_text) < 20:
        return {
            "status": "empty_or_scanned",
            "text": ocr_text,
            "error": "No readable text found in image resume.",
            "method": "none",
        }
    return {"status": "ok", "text": ocr_text, "error": "", "method": "ocr_image"}


def extract_text_from_odt_bytes(raw_bytes: bytes, filename: str = "resume.odt") -> Dict[str, str]:
    if not raw_bytes:
        return {"status": "empty_or_scanned", "text": "", "error": "File is 0 bytes.", "method": "none"}
    try:
        with zipfile.ZipFile(io.BytesIO(raw_bytes)) as zf:
            if "content.xml" not in zf.namelist():
                return {"status": "corrupted", "text": "", "error": "Invalid ODT archive (missing content.xml).", "method": "none"}
            root = ET.fromstring(zf.read("content.xml"))
        lines = []
        for elem in root.iter():
            if elem.tag.endswith(("}p", "}h")):
                txt = "".join(t for t in elem.itertext()).strip()
                if txt:
                    lines.append(txt)
        full_text = "\n".join(lines).strip()
        if len(full_text) < 20:
            return {"status": "empty_or_scanned", "text": full_text, "error": "No extractable text found in ODT file.", "method": "none"}
        return {"status": "ok", "text": full_text, "error": "", "method": "odt_text"}
    except Exception as exc:
        return {"status": "corrupted", "text": "", "error": f"Unreadable or corrupted ODT ({type(exc).__name__}).", "method": "none"}


def extract_text_from_rtf_bytes(raw_bytes: bytes) -> Dict[str, str]:
    if not raw_bytes:
        return {"status": "empty_or_scanned", "text": "", "error": "File is 0 bytes.", "method": "none"}
    raw = raw_bytes.decode("latin-1", errors="ignore")
    # Remove RTF destinations like {\fonttbl ...}, control words, and braces
    stripped = re.sub(r"\{\\[^{}]*\}", " ", raw)
    stripped = re.sub(r"\\par[d]?\b", "\n", stripped)
    stripped = re.sub(r"\\[a-zA-Z]+-?\d*\s?", " ", stripped)
    stripped = re.sub(r"[{}]", " ", stripped)
    stripped = "\n".join(" ".join(ln.split()) for ln in stripped.splitlines() if ln.strip()).strip()
    if len(stripped) < 20:
        return {"status": "empty_or_scanned", "text": stripped, "error": "No readable text found in RTF file.", "method": "none"}
    return {"status": "ok", "text": stripped, "error": "", "method": "rtf_text"}


def extract_text_from_html_bytes(raw_bytes: bytes) -> Dict[str, str]:
    if not raw_bytes:
        return {"status": "empty_or_scanned", "text": "", "error": "File is 0 bytes.", "method": "none"}
    raw = raw_bytes.decode("utf-8", errors="ignore")
    cleaned = re.sub(r"(?is)<(script|style).*?>.*?</\1>", " ", raw)
    cleaned = re.sub(r"(?s)<[^>]+>", " ", cleaned)
    cleaned = html.unescape(cleaned)
    cleaned = "\n".join(" ".join(ln.split()) for ln in cleaned.splitlines() if ln.strip()).strip()
    if len(cleaned) < 20:
        return {"status": "empty_or_scanned", "text": cleaned, "error": "No readable text found in HTML/XML file.", "method": "none"}
    return {"status": "ok", "text": cleaned, "error": "", "method": "html_text"}


def extract_text_from_doc_bytes(raw_bytes: bytes) -> Dict[str, str]:
    """Best-effort text extraction for legacy .doc files (or text/RTF saved with .doc extension)."""
    if not raw_bytes:
        return {"status": "empty_or_scanned", "text": "", "error": "File is 0 bytes.", "method": "none"}
    head = raw_bytes[:16].lstrip()
    if head.startswith(b"{\\rtf"):
        return extract_text_from_rtf_bytes(raw_bytes)
    if head.startswith(b"PK\x03\x04"):
        return extract_text_from_docx_bytes(raw_bytes)
    # Extract clean UTF-16LE or ASCII printable runs from legacy binary .doc
    ascii_runs = re.findall(rb"[A-Za-z0-9@.,:;+/#()'\-\s]{6,}", raw_bytes)
    text = "\n".join(r.decode("ascii", errors="ignore").strip() for r in ascii_runs)
    text = "\n".join(" ".join(ln.split()) for ln in text.splitlines() if len(ln.strip()) >= 3).strip()
    if len(text) < 20:
        return {"status": "unreadable", "text": "", "error": "Legacy .doc binary contained no readable text.", "method": "none"}
    return {"status": "ok", "text": text, "error": "", "method": "doc_text"}


def extract_text_from_plain_bytes(raw_bytes: bytes) -> Dict[str, str]:
    if not raw_bytes:
        return {"status": "empty_or_scanned", "text": "", "error": "File is 0 bytes.", "method": "none"}
    if raw_bytes.count(b"\x00") > max(4, len(raw_bytes) // 10):
        return {"status": "unreadable", "text": "", "error": "Binary file contains no extractable resume text.", "method": "none"}
    decoded = None
    for enc in ("utf-8", "utf-16", "latin-1"):
        try:
            decoded = raw_bytes.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    if decoded is None:
        return {"status": "unreadable", "text": "", "error": "Could not decode file as text.", "method": "none"}

    printable = sum(1 for ch in decoded if ch.isprintable() or ch in "\r\n\t")
    if decoded and (printable / len(decoded)) < 0.80:
        return {"status": "unreadable", "text": "", "error": "Binary file contains no extractable resume text.", "method": "none"}

    cleaned = "\n".join(ln.rstrip() for ln in decoded.splitlines()).strip()
    if len(cleaned) < 20:
        return {"status": "empty_or_scanned", "text": cleaned, "error": "File contains too little text (< 20 chars).", "method": "none"}
    return {"status": "ok", "text": cleaned, "error": "", "method": "plain_text"}


def extract_text_from_any_bytes(raw_bytes: bytes, filename: str) -> Dict[str, str]:
    """Dispatch extraction across PDF, DOCX, ODT, RTF, DOC, HTML/XML, images, text, or arbitrary files."""
    if not raw_bytes:
        return {"status": "empty_or_scanned", "text": "", "error": "File is 0 bytes.", "method": "none"}

    ext = Path(filename).suffix.lower()
    head = raw_bytes[:16]

    if ext == ".pdf" or head.startswith(b"%PDF"):
        return extract_text_from_pdf_bytes(raw_bytes, filename=filename)
    if ext == ".docx":
        return extract_text_from_docx_bytes(raw_bytes, filename=filename)
    if ext == ".odt":
        return extract_text_from_odt_bytes(raw_bytes, filename=filename)
    if ext == ".rtf" or head.lstrip().startswith(b"{\\rtf"):
        return extract_text_from_rtf_bytes(raw_bytes)
    if ext == ".doc":
        return extract_text_from_doc_bytes(raw_bytes)
    if ext in HTML_EXTENSIONS:
        return extract_text_from_html_bytes(raw_bytes)
    if ext in IMAGE_EXTENSIONS or head.startswith((b"\x89PNG", b"\xff\xd8\xff", b"GIF8", b"BM", b"II*\x00", b"MM\x00*")):
        return extract_text_from_image_bytes(raw_bytes, filename=filename)
    if ext in TEXT_EXTENSIONS:
        return extract_text_from_plain_bytes(raw_bytes)
    if head.startswith(b"PK\x03\x04"):
        docx_try = extract_text_from_docx_bytes(raw_bytes, filename=filename)
        if docx_try["status"] == "ok":
            return docx_try
        odt_try = extract_text_from_odt_bytes(raw_bytes, filename=filename)
        if odt_try["status"] == "ok":
            return odt_try
    return extract_text_from_plain_bytes(raw_bytes)


def _try_ocr_pdf_bytes(raw_bytes: bytes) -> str:
    """Optional OCR fallback using PyMuPDF or pypdf embedded images + Tesseract."""
    from PIL import Image

    try:
        import fitz  # PyMuPDF

        doc = fitz.open(stream=raw_bytes, filetype="pdf")
        chunks: List[str] = []
        for page in doc:
            pix = page.get_pixmap(dpi=150)
            with Image.open(io.BytesIO(pix.tobytes("png"))) as img:
                text = _run_ocr_on_pil_image(img) or ""
            if text:
                chunks.append(text)
        return "\n".join(chunks).strip()
    except Exception:
        pass

    try:
        reader = PdfReader(io.BytesIO(raw_bytes))
        chunks = []
        for page in reader.pages:
            for image_file in getattr(page, "images", []):
                with Image.open(io.BytesIO(image_file.data)) as img:
                    text = _run_ocr_on_pil_image(img) or ""
                if text:
                    chunks.append(text)
        return "\n".join(chunks).strip()
    except Exception:
        return ""


def extract_skills_from_text(text: str, skill_vocab: Sequence[str]) -> List[str]:
    if not text:
        return []
    found: List[str] = []
    seen = set()
    for skill in skill_vocab:
        pattern = r"(?<![A-Za-z0-9])" + re.escape(skill) + r"(?![A-Za-z0-9])"
        if re.search(pattern, text, re.IGNORECASE):
            canon = SKILL_ALIASES.get(skill.lower(), skill)
            if canon.lower() not in seen:
                seen.add(canon.lower())
                found.append(canon)
    return found


def extract_jd_core_sections(job_description: str) -> Tuple[str, str]:
    """Split structured markdown JDs into (required_text, semantic_text) to avoid boilerplate dilution."""
    if "##" not in job_description:
        return job_description, job_description

    sections = re.split(r"(?m)^##+\s*(.+)$", job_description)
    required_parts: List[str] = []
    semantic_parts: List[str] = [sections[0].strip()]

    for i in range(1, len(sections) - 1, 2):
        heading = sections[i].strip().lower()
        body = sections[i + 1].strip()
        if any(k in heading for k in ("application", "what we look for")):
            continue
        semantic_parts.append(body)
        if any(k in heading for k in ("required", "responsibilities", "about")):
            required_parts.append(body)

    required_text = "\n".join(p for p in required_parts if p).strip() or job_description
    semantic_text = "\n".join(p for p in semantic_parts if p).strip() or job_description
    return required_text, semantic_text


def extract_qualification_from_text(text: str) -> str:
    if not text:
        return "Not specified"
    match = EDU_PATTERN.search(text)
    return " ".join(match.group(1).split()) if match else "Not specified"


def extract_candidate_name_from_text(text: str) -> str:
    """Extract an explicit candidate name from structured headers without guessing."""
    if not text:
        return "Not specified"
    first_lines = [ln.strip() for ln in text.splitlines() if ln.strip()][:5]
    for line in first_lines:
        m_label = re.match(r"^(?:Candidate\s+Name|Name)\s*:\s*([A-Z][A-Za-z.'-]+(?:\s+[A-Z][A-Za-z.'-]+){1,3})$", line)
        if m_label:
            return m_label.group(1).strip()
        m_dash = re.match(
            r"^(?:(?:Candidate\s+Name|Name|Candidate)\s*:?\s+)?([A-Z][a-z]+(?:\s+[A-Z][a-z.'-]+){1,2})\s+[-–|]\s+.+$",
            line,
        )
        if m_dash:
            candidate = m_dash.group(1).strip()
            if not any(w in candidate.lower() for w in ("resume", "curriculum", "junior", "senior", "developer", "engineer")):
                return candidate
    return "Not specified"


def extract_experience_years_from_text(text: str) -> str:
    if not text:
        return "Not specified"
    m_years = re.search(r"(\d+\s*\+?)\s*(?:years?|yrs?)\s+(?:of\s+)?experience", text, re.IGNORECASE)
    if m_years:
        val = m_years.group(1).replace(" ", "")
        unit = "year" if val == "1" else "years"
        return f"{val} {unit}"
    return "Not specified"


def extract_experience_from_text(text: str) -> str:
    if not text:
        return "Not specified"
    m_years = re.search(r"(\d+)\s*\+?\s*(?:years?|yrs?)\s+(?:of\s+)?experience", text, re.IGNORECASE)
    if m_years:
        yrs = int(m_years.group(1))
        if yrs >= 5:
            return "Senior"
        if yrs >= 2:
            return "Mid"
        return "Entry"
    for level in ("Senior", "Mid", "Entry"):
        if re.search(rf"\b{level}\b", text, re.IGNORECASE):
            return level
    return "Not specified"


def _build_role_pipeline() -> Pipeline:
    features = FeatureUnion(
        [
            ("word_tfidf", TfidfVectorizer(ngram_range=(1, 2), sublinear_tf=True, min_df=1)),
            ("char_tfidf", TfidfVectorizer(analyzer="char_wb", ngram_range=(3, 5), sublinear_tf=True, min_df=2)),
        ]
    )
    clf = LinearSVC(C=1.5, class_weight="balanced", random_state=42)
    return Pipeline([("features", features), ("clf", clf)])


class AIScreeningService:
    """Singleton-friendly resume parsing, role prediction, and hybrid JD ranking service."""

    def __init__(
        self,
        dataset_path: Optional[str] = None,
        use_sentence_transformers: Optional[bool] = None,
        model_cache_path: Optional[str] = None,
    ):
        self.dataset_path = Path(dataset_path or settings.DATASET_PATH)
        self.model_cache_path = Path(model_cache_path or settings.MODEL_CACHE_PATH)
        self.use_st = settings.USE_SENTENCE_TRANSFORMERS if use_sentence_transformers is None else use_sentence_transformers
        self.known_skills: List[str] = sorted(DEFAULT_EXTRA_SKILLS, key=len, reverse=True)
        self.role_model: Optional[Pipeline] = None
        self.category_model: Optional[Pipeline] = None
        self.unique_training_profiles: int = 0
        self._embedder: Any = None
        self.semantic_backend: str = "tfidf-cosine-fallback"

        self._load_role_models()
        self._load_embedder()

    def _load_role_models(self) -> None:
        if not self.dataset_path.exists():
            logger.warning("Training dataset not found at %s; role models disabled.", self.dataset_path)
            return

        dataset_hash = hashlib.sha256(self.dataset_path.read_bytes()).hexdigest()
        if self.model_cache_path.exists():
            try:
                bundle = joblib.load(self.model_cache_path)
                if bundle.get("dataset_hash") == dataset_hash:
                    self.role_model = bundle["role_model"]
                    self.category_model = bundle["category_model"]
                    self.known_skills = bundle["known_skills"]
                    self.unique_training_profiles = bundle["unique_training_profiles"]
                    logger.info(
                        "Loaded cached LinearSVC models (%d unique profiles) from %s.",
                        self.unique_training_profiles,
                        self.model_cache_path.name,
                    )
                    return
            except Exception as exc:
                logger.warning("Ignoring invalid model cache (%s); retraining.", type(exc).__name__)

        df = pd.read_csv(self.dataset_path)
        df["skills_list"] = df["skills"].apply(normalize_skills)
        df["skills"] = df["skills_list"].apply(lambda xs: ", ".join(xs))
        df["experience_level"] = df["experience_level"].apply(clean_experience_level)
        df["qualification"] = df["qualification"].fillna("Not specified").astype(str).str.strip()
        df["category"] = df["job_role"].apply(universal_mapper_fixed)
        df["resume_text"] = df.apply(
            lambda r: f"Skills: {r['skills']}. Qualification: {r['qualification']}. Experience Level: {r['experience_level']}.",
            axis=1,
        )

        df_unique = df.drop_duplicates(subset=["skills", "qualification", "experience_level", "job_role"]).copy()
        self.unique_training_profiles = len(df_unique)

        dataset_skills = {s for skills in df_unique["skills_list"] for s in skills}
        self.known_skills = sorted(dataset_skills | DEFAULT_EXTRA_SKILLS, key=len, reverse=True)

        self.role_model = _build_role_pipeline().fit(df_unique["resume_text"], df_unique["job_role"])
        self.category_model = _build_role_pipeline().fit(df_unique["resume_text"], df_unique["category"])

        try:
            self.model_cache_path.parent.mkdir(parents=True, exist_ok=True)
            joblib.dump(
                {
                    "dataset_hash": dataset_hash,
                    "role_model": self.role_model,
                    "category_model": self.category_model,
                    "known_skills": self.known_skills,
                    "unique_training_profiles": self.unique_training_profiles,
                },
                self.model_cache_path,
            )
            logger.info("Saved trained LinearSVC models to %s.", self.model_cache_path.name)
        except Exception as exc:
            logger.warning("Could not cache models to disk (%s).", type(exc).__name__)

        logger.info("Trained leakage-free LinearSVC models on %d unique profiles.", self.unique_training_profiles)

    def _load_embedder(self) -> None:
        if not self.use_st:
            self.semantic_backend = "tfidf-cosine-fallback"
            return
        try:
            from sentence_transformers import SentenceTransformer

            self._embedder = SentenceTransformer(settings.SENTENCE_MODEL_NAME)
            self.semantic_backend = f"sentence-transformers:{settings.SENTENCE_MODEL_NAME}"
            logger.info("Loaded SentenceTransformer model '%s'.", settings.SENTENCE_MODEL_NAME)
        except Exception as exc:
            self._embedder = None
            self.semantic_backend = "tfidf-cosine-fallback"
            logger.info("SentenceTransformer unavailable (%s); using TF-IDF cosine fallback.", type(exc).__name__)

    def extract_required_skills(self, job_description: str, explicit_skills: Optional[List[str]] = None) -> List[str]:
        if explicit_skills:
            normalized = normalize_skills(explicit_skills)
            if normalized:
                return normalized
        required_text, _ = extract_jd_core_sections(job_description)
        extracted = extract_skills_from_text(required_text, self.known_skills)
        return extracted or extract_skills_from_text(job_description, self.known_skills)

    def parse_pdf_uploads(
        self, files: Sequence[Tuple[str, bytes]], max_size_mb: int = settings.MAX_PDF_SIZE_MB
    ) -> Tuple[List[Dict[str, Any]], List[Dict[str, str]]]:
        """Backward-compatible wrapper supporting .pdf, .docx, and .zip resume uploads."""
        return self.parse_resume_uploads(files, max_size_mb=max_size_mb)

    def parse_resume_uploads(
        self, files: Sequence[Tuple[str, bytes]], max_size_mb: int = settings.MAX_PDF_SIZE_MB
    ) -> Tuple[List[Dict[str, Any]], List[Dict[str, str]]]:
        """Parse and deduplicate uploaded resumes across PDF, image, text, document, ZIP, or any readable format."""
        accepted: List[Dict[str, Any]] = []
        skipped: List[Dict[str, str]] = []
        seen_hashes = set()
        max_bytes = max_size_mb * 1024 * 1024
        expanded_files: List[Tuple[str, bytes]] = []

        for idx, (filename, raw_bytes) in enumerate(files, start=1):
            safe_name = Path(filename or f"resume_{idx}").name
            lower_name = safe_name.lower()

            if len(raw_bytes) > max_bytes * (3 if lower_name.endswith(".zip") else 1):
                skipped.append(
                    {
                        "filename": safe_name,
                        "status": "too_large",
                        "reason": f"File exceeds {max_size_mb} MB upload limit.",
                    }
                )
                continue

            if lower_name.endswith(".zip"):
                if not raw_bytes:
                    skipped.append({"filename": safe_name, "status": "empty_or_scanned", "reason": "ZIP file is 0 bytes."})
                    continue
                try:
                    with zipfile.ZipFile(io.BytesIO(raw_bytes)) as zf:
                        members = [
                            info for info in zf.infolist()
                            if not info.is_dir()
                            and not info.filename.startswith("__MACOSX/")
                            and not Path(info.filename).name.startswith("._")
                        ]
                        if not members:
                            skipped.append({"filename": safe_name, "status": "empty_or_scanned", "reason": "ZIP archive contains no files."})
                            continue
                        for info in members[:100]:
                            inner_name = Path(info.filename).name
                            label = f"{safe_name}/{inner_name}"
                            if info.file_size > max_bytes:
                                skipped.append({"filename": label, "status": "too_large", "reason": f"Member exceeds {max_size_mb} MB limit."})
                                continue
                            expanded_files.append((label, zf.read(info.filename)))
                except Exception as exc:
                    skipped.append({"filename": safe_name, "status": "corrupted", "reason": f"Corrupted ZIP archive ({type(exc).__name__})."})
                continue

            expanded_files.append((safe_name, raw_bytes))

        for safe_name, raw_bytes in expanded_files:
            if len(raw_bytes) > max_bytes:
                skipped.append(
                    {
                        "filename": safe_name,
                        "status": "too_large",
                        "reason": f"File exceeds {max_size_mb} MB upload limit.",
                    }
                )
                continue

            file_hash = hashlib.md5(raw_bytes).hexdigest() if raw_bytes else ""
            parsed = extract_text_from_any_bytes(raw_bytes, filename=safe_name)

            if parsed["status"] != "ok":
                skipped.append({"filename": safe_name, "status": parsed["status"], "reason": parsed["error"]})
                continue

            norm_text = re.sub(r"\s+", " ", parsed["text"].lower()).strip()
            text_hash = hashlib.md5(norm_text.encode("utf-8")).hexdigest()
            if file_hash in seen_hashes or text_hash in seen_hashes:
                skipped.append(
                    {"filename": safe_name, "status": "duplicate", "reason": "Duplicate resume content in batch."}
                )
                continue
            seen_hashes.update([file_hash, text_hash])

            skills = extract_skills_from_text(parsed["text"], self.known_skills)
            qualification = extract_qualification_from_text(parsed["text"])
            experience_level = extract_experience_from_text(parsed["text"])
            experience_years = extract_experience_years_from_text(parsed["text"])
            candidate_name = extract_candidate_name_from_text(parsed["text"])
            candidate_id = Path(safe_name).stem

            accepted.append(
                {
                    "candidate_id": candidate_id,
                    "candidate_name": candidate_name,
                    "filename": safe_name,
                    "skills": skills,
                    "qualification": qualification,
                    "experience_level": experience_level,
                    "experience_years": experience_years,
                    "extraction_method": parsed.get("method", "pdf_text"),
                    "resume_text": parsed["text"],
                    "feature_text": (
                        f"Skills: {', '.join(skills)}. Qualification: {qualification}. "
                        f"Experience Level: {experience_level}."
                    ),
                    "profile_signature": f"{'|'.join(s.lower() for s in skills)}||{qualification.lower()}||{experience_level.lower()}",
                }
            )

        logger.info("Processed resume batch: accepted=%d, skipped=%d", len(accepted), len(skipped))
        return accepted, skipped

    def compute_semantic_similarity(self, texts: List[str], jd_text: str) -> np.ndarray:
        _, semantic_jd = extract_jd_core_sections(jd_text)
        if not texts or not semantic_jd.strip():
            return np.zeros(len(texts), dtype=float)
        if self._embedder is not None:
            res_emb = self._embedder.encode(texts, normalize_embeddings=True)
            jd_emb = self._embedder.encode([semantic_jd], normalize_embeddings=True)
            sims = cosine_similarity(jd_emb, res_emb).flatten()
            return np.clip(sims, 0.0, 1.0)
        vectorizer = TfidfVectorizer(stop_words="english", ngram_range=(1, 2))
        matrix = vectorizer.fit_transform(texts + [semantic_jd])
        sims = cosine_similarity(matrix[-1], matrix[:-1]).flatten()
        return np.clip(sims, 0.0, 1.0)

    def predict_roles(self, feature_texts: List[str]) -> Tuple[List[str], List[str]]:
        if not feature_texts:
            return [], []
        if self.role_model is None or self.category_model is None:
            return ["Unavailable"] * len(feature_texts), ["Unavailable"] * len(feature_texts)
        return list(self.role_model.predict(feature_texts)), list(self.category_model.predict(feature_texts))

    def rank_candidates(
        self,
        candidates: List[Dict[str, Any]],
        job_description: str,
        required_skills: Optional[List[str]] = None,
        keyword_weight: float = settings.KEYWORD_WEIGHT,
        semantic_weight: float = settings.SEMANTIC_WEIGHT,
    ) -> Tuple[List[Dict[str, Any]], List[Dict[str, str]], List[str], float, float]:
        """Deduplicate candidates, predict roles separately, score against JD, and rank."""
        total_w = keyword_weight + semantic_weight
        if total_w <= 0:
            keyword_weight, semantic_weight = 0.55, 0.45
        else:
            keyword_weight, semantic_weight = keyword_weight / total_w, semantic_weight / total_w

        req_skills = self.extract_required_skills(job_description, required_skills)
        req_lower = {s.lower(): s for s in req_skills}

        unique_candidates: List[Dict[str, Any]] = []
        extra_skipped: List[Dict[str, str]] = []
        seen_profiles = set()

        for cand in candidates:
            sig = cand.get("profile_signature") or (
                f"{'|'.join(s.lower() for s in cand.get('skills', []))}||"
                f"{cand.get('qualification', 'Not specified').lower()}||"
                f"{cand.get('experience_level', 'Not specified').lower()}"
            )
            # Only deduplicate on non-empty skill profiles so two distinct empty-skill resumes still preserve unique text hashes
            if cand.get("skills") and sig in seen_profiles:
                extra_skipped.append(
                    {
                        "filename": cand.get("filename", cand.get("candidate_id", "unknown")),
                        "status": "duplicate",
                        "reason": "Duplicate candidate profile.",
                    }
                )
                continue
            seen_profiles.add(sig)
            unique_candidates.append(cand)

        if not unique_candidates:
            return [], extra_skipped, req_skills, keyword_weight, semantic_weight

        feature_texts = [c["feature_text"] for c in unique_candidates]
        match_texts = [c.get("resume_text") or c["feature_text"] for c in unique_candidates]

        pred_roles, pred_cats = self.predict_roles(feature_texts)
        sem_scores = self.compute_semantic_similarity(match_texts, job_description)

        results: List[Dict[str, Any]] = []
        for idx, cand in enumerate(unique_candidates):
            cand_skills = cand.get("skills", [])
            cand_lower = {s.lower() for s in cand_skills}

            matched = [canon for low, canon in req_lower.items() if low in cand_lower]
            missing = [canon for low, canon in req_lower.items() if low not in cand_lower]
            additional = [s for s in cand_skills if s.lower() not in req_lower]

            kw_score = (len(matched) / len(req_skills)) if req_skills else 0.0
            sem_score = float(sem_scores[idx])
            overall = round((keyword_weight * kw_score + semantic_weight * sem_score) * 100.0, 2)

            explanation = (
                f"{len(matched)}/{len(req_skills)} required skills matched "
                f"(KW {kw_score * 100:.0f}% x {keyword_weight:.2f} + Sem {sem_score * 100:.0f}% x {semantic_weight:.2f})"
                if req_skills
                else f"No explicit skills in JD; Semantic similarity {sem_score * 100:.0f}%"
            )

            results.append(
                {
                    "candidate_id": cand["candidate_id"],
                    "candidate_name": cand.get("candidate_name", "Not specified"),
                    "filename": cand.get("filename", f"{cand['candidate_id']}.pdf"),
                    "predicted_role": pred_roles[idx],
                    "predicted_category": pred_cats[idx],
                    "overall_score": overall,
                    "keyword_score": round(kw_score * 100.0, 2),
                    "semantic_score": round(sem_score * 100.0, 2),
                    "matched_skills": matched,
                    "missing_skills": missing,
                    "additional_skills": additional,
                    "qualification": cand.get("qualification", "Not specified"),
                    "experience_level": cand.get("experience_level", "Not specified"),
                    "experience_years": cand.get("experience_years", "Not specified"),
                    "extraction_method": cand.get("extraction_method", "pdf_text"),
                    "score_explanation": explanation,
                }
            )

        results.sort(key=lambda r: (-r["overall_score"], r["candidate_id"]))
        for rank_idx, row in enumerate(results, start=1):
            row["rank"] = rank_idx

        return results, extra_skipped, req_skills, round(keyword_weight, 4), round(semantic_weight, 4)

    @staticmethod
    def export_results_csv(ranked_candidates: List[Dict[str, Any]]) -> str:
        output = io.StringIO()
        fieldnames = [
            "Rank",
            "Candidate ID",
            "Candidate Name",
            "Filename",
            "Predicted Job Role",
            "Predicted Category",
            "Overall Match Score (%)",
            "Keyword Score (%)",
            "Semantic Score (%)",
            "Matched Skills",
            "Missing Skills",
            "Additional Skills",
            "Qualification",
            "Experience Level",
            "Experience Years",
            "Extraction Method",
            "Score Explanation",
        ]
        writer = csv.DictWriter(output, fieldnames=fieldnames)
        writer.writeheader()
        for c in ranked_candidates:
            writer.writerow(
                {
                    "Rank": c["rank"],
                    "Candidate ID": c["candidate_id"],
                    "Candidate Name": c.get("candidate_name", "Not specified"),
                    "Filename": c["filename"],
                    "Predicted Job Role": c["predicted_role"],
                    "Predicted Category": c["predicted_category"],
                    "Overall Match Score (%)": c["overall_score"],
                    "Keyword Score (%)": c["keyword_score"],
                    "Semantic Score (%)": c["semantic_score"],
                    "Matched Skills": ", ".join(c["matched_skills"]) if c["matched_skills"] else "None",
                    "Missing Skills": ", ".join(c["missing_skills"]) if c["missing_skills"] else "None",
                    "Additional Skills": ", ".join(c["additional_skills"]) if c["additional_skills"] else "None",
                    "Qualification": c["qualification"],
                    "Experience Level": c["experience_level"],
                    "Experience Years": c.get("experience_years", "Not specified"),
                    "Extraction Method": c.get("extraction_method", "pdf_text"),
                    "Score Explanation": c["score_explanation"],
                }
            )
        return output.getvalue()
