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
from .skill_matcher import (
    DEFAULT_KNOWN_SKILLS,
    calculate_weighted_job_match_score,
    canonical_skill_key,
    evaluate_professional_qualities,
    extract_general_expectations,
    extract_professional_qualities,
    extract_skills_from_text,
    filter_technical_skills,
    find_skill_evidence,
    is_professional_quality_or_expectation,
    match_candidate_skills,
    normalize_skills,
)

logger = setup_logger("nexus_hire.screening")

DEFAULT_EXTRA_SKILLS = DEFAULT_KNOWN_SKILLS | {
    "Unit Testing",
    "Object-Oriented Programming",
}

# Require explicit degree keywords or uppercase abbreviations (B.E./M.E.) so lowercase "be" never triggers
EDU_PATTERN = re.compile(
    r"(?:"
    r"(?:Ph\.?D\.?|Doctorate|Master'?s?|M\.?Sc\.?|M\.?Tech\.?|MBA|MCA|"
    r"Bachelor'?s?|B\.?Sc\.?|B\.?Tech\.?|BCA|Diploma)"
    r"|\b(?:B\.E\.(?!\w)|B\.E\b|M\.E\.(?!\w)|M\.E\b)"
    r")"
    r"(?:\s+(?:in|of)\s+[A-Za-z][A-Za-z &/]{1,50})?",
)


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


def _split_jd_sections(job_description: str) -> Dict[str, str]:
    """Split markdown or colon-headed JD blocks into structured sections."""
    lines = (job_description or "").splitlines()
    buckets: Dict[str, List[str]] = {
        "intro": [],
        "responsibilities": [],
        "required": [],
        "preferred": [],
        "qualities": [],
        "expectations": [],
        "ignore": [],
    }
    current = "intro"
    header_re = re.compile(
        r"^\s*(?:#{1,4}\s*|\*{2})?([A-Za-z][A-Za-z0-9 /&\-']{2,45}?)(?:\*{2})?\s*:\s*(.*)$"
    )
    bold_header_re = re.compile(
        r"^\s*\*{2}([A-Za-z][A-Za-z0-9 /&\-']{2,45}?)\*{2}\s*$"
    )
    md_header_re = re.compile(r"^\s*#{1,4}\s+(.+)$")
    plain_headings = {
        "job description", "about the role", "about", "overview",
        "responsibilities", "key responsibilities", "role responsibilities", "duties",
        "required skills", "required technical skills", "required qualifications",
        "requirements", "technical skills", "skills required", "must-have skills", "qualifications",
        "preferred skills", "preferred qualifications", "nice to have", "bonus skills", "optional skills",
        "professional qualities", "soft skills", "personal qualities",
        "general expectations", "expectations", "application requirements",
    }

    for raw_line in lines:
        stripped = raw_line.strip()
        heading = None
        inline_rest = ""
        m_md = md_header_re.match(stripped)
        m_bold = bold_header_re.match(stripped) if not m_md else None
        m_col = header_re.match(stripped) if (not m_md and not m_bold) else None

        if m_md:
            heading = m_md.group(1).strip().lower()
        elif m_bold:
            heading = m_bold.group(1).strip().lower()
        elif stripped.lower() in plain_headings:
            heading = stripped.lower()
        elif m_col and not stripped.startswith("-"):
            cand_head = m_col.group(1).strip().lower()
            if len(cand_head.split()) <= 5 and any(
                k in cand_head
                for k in (
                    "required", "requirement", "must-have", "must have", "qualification",
                    "responsibilit", "what you'll do", "what you will do", "duties",
                    "preferred", "nice-to-have", "nice to have", "bonus", "optional", "good to have",
                    "technical skill", "key skill", "core skill", "skills", "competenc",
                    "eligibility", "what you bring", "what you'll bring",
                    "professional qualit", "soft skill", "personal qualit", "interpersonal", "behavioral",
                    "expectation", "job description", "about", "what we look for", "application",
                )
            ):
                heading = cand_head
                inline_rest = m_col.group(2).strip()

        if heading is not None:
            if any(k in heading for k in ("preferred", "nice-to-have", "nice to have", "bonus", "optional", "good to have")):
                current = "preferred"
            elif any(k in heading for k in ("professional qualit", "soft skill", "personal qualit", "interpersonal", "behavioral")):
                current = "qualities"
            elif "expectation" in heading:
                current = "expectations"
            elif any(
                k in heading
                for k in (
                    "required", "requirement", "must-have", "must have", "qualification",
                    "technical skill", "key skill", "core skill", "skills", "competenc",
                    "eligibility", "what you bring", "what you'll bring",
                )
            ):
                current = "required"
            elif any(k in heading for k in ("responsibilit", "what you'll do", "what you will do", "duties")):
                current = "responsibilities"
            elif any(k in heading for k in ("application", "what we look for")):
                current = "ignore"
            else:
                current = "intro"
            if inline_rest:
                buckets[current].append(inline_rest)
            continue

        buckets[current].append(raw_line)

    return {k: "\n".join(v).strip() for k, v in buckets.items()}


def extract_jd_core_sections(job_description: str) -> Tuple[str, str]:
    """Split structured JDs into (required_text, semantic_text) to avoid boilerplate dilution."""
    secs = _split_jd_sections(job_description)
    required_text = secs["required"] or secs["responsibilities"] or job_description
    semantic_parts = [p for p in (secs["intro"], secs["responsibilities"], secs["required"], secs["preferred"]) if p]
    semantic_text = "\n".join(semantic_parts).strip() or job_description
    return required_text, semantic_text


def extract_jd_preferred_text(job_description: str) -> str:
    """Return preferred/optional JD section text when explicitly demarcated."""
    return _split_jd_sections(job_description)["preferred"]


def infer_requirement_weights(source_text: str, required_skills: Sequence[str]) -> Dict[str, int]:
    """
    Assign deterministic requirement importance weights (3=Critical, 2=Important, 1=Supporting)
    from JD requirement wording.
    """
    critical_re = re.compile(
        r"\b(?:strong|fundamentals?|must|essential|critical|core|mandatory|proficient|proficiency|expert|deep)\b",
        re.IGNORECASE,
    )
    supporting_re = re.compile(
        r"\b(?:basic|ability\s+to|exposure|awareness|helpful|supporting|good\s+to\s+have|plus)\b",
        re.IGNORECASE,
    )
    lines = [ln.strip() for ln in re.split(r"[\n;]+", source_text or "") if ln.strip()]
    weights: Dict[str, int] = {}

    for skill in required_skills:
        best_weight = 0
        for line in lines:
            if find_skill_evidence(line, skill) is not None:
                if critical_re.search(line):
                    w = 3
                elif supporting_re.search(line):
                    w = 1
                else:
                    w = 2
                best_weight = max(best_weight, w)
        weights[skill] = best_weight or 2
    return weights


def extract_target_role_from_jd(job_description: str) -> str:
    """Extract target job title from structured JD headers without inventing unspecified roles."""
    text = (job_description or "").strip()
    if not text:
        return "Not specified"

    for pat in (
        r"(?im)^\*{0,2}(?:Job\s*Title|Target\s*Role|Role|Position)\*{0,2}\s*:\s*\*{0,2}([^\n*]+)",
        r"(?im)^#\s*Job\s*Description\s*:\s*(.+)$",
        r"(?i)(?:seeking|looking\s+for|hiring)\s+(?:an?|the)\s+([A-Z][A-Za-z0-9/+#& -]{2,55}?)(?:\s+(?:with|who|skilled|proficient|to)\b|[.,\n])",
    ):
        m = re.search(pat, text)
        if m:
            candidate = re.sub(r"\s+", " ", m.group(1)).strip(" -–|:.")
            if 2 <= len(candidate) <= 70 and candidate.lower() not in {"candidate", "developer", "engineer", "someone"}:
                return candidate

    first_line = next((ln.strip("#* ") for ln in text.splitlines() if ln.strip()), "")
    if first_line and len(first_line.split()) <= 6 and not first_line.endswith("."):
        lower = first_line.lower()
        role_cues = (
            "developer", "engineer", "scientist", "analyst", "manager", "designer",
            "architect", "consultant", "specialist", "lead", "intern", "administrator",
        )
        if any(cue in lower for cue in role_cues):
            return first_line
    return "Not specified"


def extract_qualification_from_text(text: str) -> str:
    if not text:
        return "Not specified"
    match = EDU_PATTERN.search(text)
    if not match:
        return "Not specified"
    # Stop trailing academic phrase cleanly before common non-degree words
    raw = re.split(r"[\r\n,;|•]", match.group(0))[0]
    cleaned = " ".join(raw.split()).strip(" .,-")
    return cleaned if len(cleaned) >= 3 else "Not specified"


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
    m_years = re.search(
        r"(\d+\s*\+?)\s*(?:years?|yrs?)(?:\s+(?:of\s+)?(?:experience|exp\.?)|\b)",
        text,
        re.IGNORECASE,
    )
    if m_years:
        val = m_years.group(1).replace(" ", "")
        unit = "year" if val == "1" else "years"
        return f"{val} {unit}"
    m_label = re.search(r"Experience\s*:\s*(\d+\s*\+?)\s*(?:years?|yrs?)", text, re.IGNORECASE)
    if m_label:
        val = m_label.group(1).replace(" ", "")
        unit = "year" if val == "1" else "years"
        return f"{val} {unit}"
    return "Not specified"


def extract_experience_from_text(text: str) -> str:
    if not text:
        return "Not specified"
    if re.search(r"\b0\s*[-–—to]+\s*[12]\s*(?:years?|yrs?)\b", text, re.IGNORECASE):
        return "Entry"
    m_years = re.search(
        r"(\d+)\s*\+?\s*(?:years?|yrs?)(?:\s+(?:of\s+)?(?:experience|exp\.?)|\b)",
        text,
        re.IGNORECASE,
    )
    if not m_years:
        m_years = re.search(r"Experience\s*:\s*(\d+)\s*\+?\s*(?:years?|yrs?)", text, re.IGNORECASE)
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
    if re.search(r"\b(?:Fresher|Intern|Internship|Graduate Trainee)\b", text, re.IGNORECASE):
        return "Entry"
    return "Not specified"


def _skills_only_feature_text(text_or_skills: Any) -> str:
    """Convert resume skills into deduplicated canonical snake-case skill tokens without degree/level noise."""
    if isinstance(text_or_skills, (list, tuple, set)):
        raw_items = [str(x).strip() for x in text_or_skills if str(x).strip()]
    else:
        raw = str(text_or_skills or "").strip()
        m = re.match(
            r"^\s*Skills\s*:\s*(.+?)(?:\.\s*Qualification\s*:|\.\s*Experience\s*Level\s*:|$)",
            raw,
            re.IGNORECASE | re.DOTALL,
        )
        skills_part = m.group(1) if m else raw
        raw_items = [s.strip() for s in re.split(r"[,;\n]+", skills_part) if s.strip()]
    normalized = normalize_skills(raw_items)
    seen = set()
    tokens: List[str] = []
    for skill in normalized:
        tok = re.sub(r"\s+", "_", canonical_skill_key(skill))
        if tok and tok not in seen:
            seen.add(tok)
            tokens.append(tok)
    return " ".join(tokens)


def _build_role_pipeline() -> Pipeline:
    """Classify career roles strictly from normalized skill groups and skill-pair co-occurrence."""
    features = TfidfVectorizer(
        token_pattern=r"(?u)[a-z0-9_+.#/-]+",
        ngram_range=(1, 2),
        sublinear_tf=True,
        min_df=1,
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
                if bundle.get("dataset_hash") == dataset_hash and bundle.get("model_version") == "skills_v2":
                    self.role_model = bundle["role_model"]
                    self.category_model = bundle["category_model"]
                    raw_known = {
                        s for s in bundle["known_skills"] if not is_professional_quality_or_expectation(s)
                    }
                    self.known_skills = sorted(raw_known | DEFAULT_EXTRA_SKILLS, key=len, reverse=True)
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
        df["skill_feature_text"] = df["skills_list"].apply(_skills_only_feature_text)
        df["resume_text"] = df.apply(
            lambda r: f"Skills: {r['skills']}. Qualification: {r['qualification']}. Experience Level: {r['experience_level']}.",
            axis=1,
        )

        df_unique = df.drop_duplicates(subset=["skills", "job_role"]).copy()
        self.unique_training_profiles = len(df_unique)

        dataset_skills = {
            s for skills in df_unique["skills_list"] for s in skills if not is_professional_quality_or_expectation(s)
        }
        self.known_skills = sorted(dataset_skills | DEFAULT_EXTRA_SKILLS, key=len, reverse=True)

        self.role_model = _build_role_pipeline().fit(df_unique["skill_feature_text"], df_unique["job_role"])
        self.category_model = _build_role_pipeline().fit(df_unique["skill_feature_text"], df_unique["category"])

        try:
            self.model_cache_path.parent.mkdir(parents=True, exist_ok=True)
            joblib.dump(
                {
                    "model_version": "skills_v2",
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

    def parse_job_description(
        self, job_description: str, explicit_skills: Optional[List[str]] = None
    ) -> Dict[str, Any]:
        """Classify JD into Category A (Technical Skills), Category B (Professional Qualities), and Category C (Expectations)."""
        jd_clean = (job_description or "").strip()
        target_role = extract_target_role_from_jd(jd_clean)
        sections = _split_jd_sections(jd_clean)
        required_section_text = sections["required"]
        responsibilities_text = sections["responsibilities"]
        preferred_text = sections["preferred"]
        qualities_text = sections["qualities"]
        expectations_text = sections["expectations"]
        required_text = required_section_text or responsibilities_text or jd_clean

        skills_source = "required_skills_section"
        requirements_inferred = False

        if explicit_skills:
            required_skills = filter_technical_skills(normalize_skills(explicit_skills))
            skills_source = "explicit_override"
        else:
            extracted_req = (
                filter_technical_skills(extract_skills_from_text(required_section_text, self.known_skills))
                if required_section_text
                else []
            )
            if extracted_req:
                required_skills = extracted_req
            elif responsibilities_text:
                required_skills = filter_technical_skills(
                    extract_skills_from_text(responsibilities_text, self.known_skills)
                )
                if required_skills:
                    skills_source = "inferred_from_responsibilities"
                    requirements_inferred = True
            else:
                required_skills = []

            if not required_skills:
                fallback_parts = [p for p in (sections["intro"], jd_clean) if p]
                fallback_body = "\n".join(fallback_parts).strip()
                # Exclude preferred, qualities, and expectations sections when inferring technical skills
                for non_req in (preferred_text, qualities_text, expectations_text):
                    if non_req and non_req in fallback_body:
                        fallback_body = fallback_body.replace(non_req, " ")
                required_skills = filter_technical_skills(
                    extract_skills_from_text(fallback_body, self.known_skills)
                )
                if required_skills:
                    skills_source = "inferred_from_jd"
                    requirements_inferred = True

        pref_candidates = (
            filter_technical_skills(extract_skills_from_text(preferred_text, self.known_skills))
            if preferred_text
            else []
        )
        req_keys = {canonical_skill_key(s) for s in required_skills}
        preferred_skills = [s for s in pref_candidates if canonical_skill_key(s) not in req_keys]

        professional_qualities = extract_professional_qualities(
            "\n".join(p for p in (qualities_text, jd_clean) if p)
        )
        general_expectations = extract_general_expectations(
            "\n".join(p for p in (expectations_text, jd_clean) if p)
        )

        weight_source = required_section_text or responsibilities_text or jd_clean
        requirement_weights = infer_requirement_weights(weight_source, required_skills)

        req_qual = extract_qualification_from_text(required_text)
        if req_qual == "Not specified" and sections["intro"]:
            req_qual = extract_qualification_from_text(sections["intro"])
        req_exp = extract_experience_from_text(required_text)
        if req_exp == "Not specified" and sections["intro"]:
            req_exp = extract_experience_from_text(sections["intro"])

        warnings: List[str] = []
        if target_role == "Not specified":
            warnings.append("Target role title is not clearly stated in the job description.")
        if not required_skills:
            warnings.append(
                "Unable to calculate — no technical skills found in the job description. Add required technical skills."
            )
        if re.search(r"\b(?:fast learner|self[- ]starter|team player|good attitude|problem solver)\b", jd_clean, re.IGNORECASE):
            warnings.append(
                "Behavioral/professional qualities were extracted separately without affecting the technical job match score."
            )
        if len(jd_clean) < 40:
            warnings.append("Job description is brief; adding specific required tools and responsibilities improves screening clarity.")

        return {
            "target_role": target_role,
            "required_skills": required_skills,
            "preferred_skills": preferred_skills,
            "professional_qualities": professional_qualities,
            "general_expectations": general_expectations,
            "requirement_weights": requirement_weights,
            "skills_source": skills_source,
            "requirements_inferred": requirements_inferred,
            "required_qualification": req_qual,
            "required_experience_level": req_exp,
            "jd_warnings": warnings,
        }

    def extract_required_skills(self, job_description: str, explicit_skills: Optional[List[str]] = None) -> List[str]:
        return self.parse_job_description(job_description, explicit_skills=explicit_skills)["required_skills"]

    @staticmethod
    def evaluate_role_alignment(
        target_role: str,
        predicted_role: str,
        predicted_category: str,
        matched_required: Sequence[str],
        required_skills: Sequence[str],
    ) -> Tuple[str, str]:
        """Compare predicted resume role and skill coverage against the JD target role separately."""
        if predicted_role in {"Insufficient evidence", "Unavailable"}:
            return (
                "Insufficient Evidence",
                "Resume does not contain enough clear skill or domain evidence to assess role alignment.",
            )

        req_count = len(required_skills)
        matched_count = len(matched_required)
        req_ratio = (matched_count / req_count) if req_count else None

        if target_role == "Not specified":
            if req_ratio is None:
                return (
                    "Insufficient Evidence",
                    "Target role and required skills were not specified in the job description.",
                )
            if req_ratio >= 0.65:
                return (
                    "Aligned",
                    f"Matches {matched_count}/{req_count} required skills; JD did not state a target role title.",
                )
            if req_ratio >= 0.30:
                return (
                    "Partially Aligned",
                    f"Matches {matched_count}/{req_count} required skills; predicted role is {predicted_role}.",
                )
            return (
                "Not Aligned",
                f"Low overlap ({matched_count}/{req_count} required skills); predicted role is {predicted_role}.",
            )

        target_cat = universal_mapper_fixed(target_role)
        t_tokens = {t for t in re.findall(r"[a-z0-9+#]+", target_role.lower()) if t not in {"junior", "senior", "mid", "lead", "developer", "engineer"}}
        p_tokens = {t for t in re.findall(r"[a-z0-9+#]+", predicted_role.lower()) if t not in {"junior", "senior", "mid", "lead", "developer", "engineer"}}
        direct_role_overlap = bool(t_tokens & p_tokens) or (target_role.lower() in predicted_role.lower()) or (predicted_role.lower() in target_role.lower())
        same_family = target_cat != "OTHER" and target_cat == predicted_category

        if (direct_role_overlap or same_family) and (req_ratio is None or req_ratio >= 0.5):
            return (
                "Aligned",
                f"Predicted role '{predicted_role}' aligns with target '{target_role}' ({matched_count}/{req_count} required skills matched)."
                if req_count
                else f"Predicted role '{predicted_role}' aligns with target '{target_role}'.",
            )
        if same_family or direct_role_overlap or (req_ratio is not None and req_ratio >= 0.4):
            return (
                "Partially Aligned",
                f"Predicted role '{predicted_role}' partially overlaps target '{target_role}' ({matched_count}/{req_count} required skills matched).",
            )
        return (
            "Not Aligned",
            f"Predicted role '{predicted_role}' ({predicted_category}) differs from target '{target_role}' ({matched_count}/{req_count} required skills matched).",
        )

    @staticmethod
    def _degree_rank(text: str) -> int:
        low = (text or "").lower()
        if any(k in low for k in ("ph.d", "phd", "doctorate")):
            return 4
        if any(k in low for k in ("master", "m.sc", "msc", "m.tech", "mtech", "mba", "mca", "m.e")):
            return 3
        if any(k in low for k in ("bachelor", "b.sc", "bsc", "b.tech", "btech", "bca", "b.e")):
            return 2
        if "diploma" in low:
            return 1
        return 0

    @staticmethod
    def _exp_rank(level: str) -> int:
        return {"entry": 1, "mid": 2, "senior": 3}.get((level or "").strip().lower(), 0)

    @classmethod
    def evaluate_candidate_gaps(
        cls,
        *,
        req_skills: Sequence[str],
        missing_req: Sequence[str],
        partial_req: Sequence[str] = (),
        missing_pref: Sequence[str],
        req_qual: str,
        cand_qual: str,
        req_exp: str,
        cand_exp: str,
        target_role: str,
        pred_role: str,
        alignment: str,
    ) -> List[str]:
        """Return clear, actionable gaps explaining why a candidate falls short of an exact 100% JD match."""
        gaps: List[str] = []
        if not req_skills:
            gaps.append(
                "Unable to calculate — no required skills found in the job description."
            )
        if missing_req:
            gaps.append(
                f"Missing required skill(s): {', '.join(missing_req)}. Add verified project or work experience demonstrating these skills."
            )
        if partial_req:
            gaps.append(
                f"Partial required skill evidence for: {', '.join(partial_req)}. Document direct hands-on examples clearly in your resume."
            )
        if missing_pref:
            gaps.append(
                f"Preferred/optional skill(s) not listed: {', '.join(missing_pref)} (does not reduce Job Match Score)."
            )
        if req_qual and req_qual != "Not specified":
            req_r = cls._degree_rank(req_qual)
            cand_r = cls._degree_rank(cand_qual)
            if cand_qual == "Not specified":
                gaps.append(
                    f"Qualification gap: JD specifies '{req_qual}', but no degree was clearly extracted from your resume. List your education clearly."
                )
            elif req_r > 0 and cand_r > 0 and cand_r < req_r:
                gaps.append(
                    f"Qualification gap: JD prefers '{req_qual}', while resume lists '{cand_qual}'."
                )
        if req_exp and req_exp != "Not specified":
            req_e = cls._exp_rank(req_exp)
            cand_e = cls._exp_rank(cand_exp)
            if cand_exp == "Not specified":
                gaps.append(
                    f"Experience gap: JD asks for '{req_exp}' experience level, which is not clearly stated in the resume. Add role durations/years."
                )
            elif req_e > 0 and cand_e > 0 and cand_e < req_e:
                gaps.append(
                    f"Experience gap: JD seeks '{req_exp}' level experience, while resume reflects '{cand_exp}'. Highlight advanced ownership and impact."
                )
        if target_role and target_role != "Not specified" and alignment != "Aligned":
            gaps.append(
                f"Role alignment gap ({alignment}): profile reads closer to '{pred_role}' than '{target_role}'. Tailor summary and project bullets to the target role."
            )
        return gaps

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

    def _extract_jd_concepts(self, text: str) -> List[str]:
        """Extract canonical non-boilerplate concepts and normalized skills for JD-anchored similarity."""
        from sklearn.feature_extraction.text import ENGLISH_STOP_WORDS

        jd_filler = ENGLISH_STOP_WORDS | {
            "seeking", "looking", "hiring", "candidate", "candidates", "applicant", "applicants",
            "role", "position", "job", "title", "description", "responsibilities", "responsibility",
            "requirements", "requirement", "required", "preferred", "qualifications", "qualification",
            "experience", "experienced", "hands", "strong", "good", "excellent", "ability",
            "skills", "skill", "years", "year", "plus", "using", "use", "used", "build", "building",
            "develop", "developing", "development", "work", "working", "team", "teams", "familiar",
            "knowledge", "exposure", "proficiency", "proficient", "junior", "senior", "mid", "level",
            "understanding", "demonstrated", "proven", "including", "related", "field",
            "scalable", "robust", "clean", "efficient", "modern", "high", "quality", "fast",
            "services", "service", "solutions", "solution", "applications", "application",
            "projects", "project", "collaborate", "deliver", "maintain", "create", "ensure",
            "support", "various", "environment", "best", "practices", "practice", "end",
        }
        skills = [canonical_skill_key(s) for s in extract_skills_from_text(text, self.known_skills)]
        raw_tokens = re.findall(r"[a-z0-9][a-z0-9+#./\-]*", text.lower())
        concepts: List[str] = []
        seen = set()

        for sk in skills:
            if sk and sk not in seen:
                seen.add(sk)
                concepts.append(sk)

        for tok in raw_tokens:
            clean_tok = tok.strip(".-/")
            if not clean_tok or len(clean_tok) < 2 and clean_tok not in {"c", "r"}:
                continue
            if clean_tok in jd_filler:
                continue
            # Avoid duplicating tokens already captured inside a multi-word skill like "rest apis"
            if any(clean_tok in sk.split() or clean_tok in sk.replace("-", " ").split() for sk in skills):
                continue
            canon = canonical_skill_key(clean_tok)
            if canon and canon not in seen:
                seen.add(canon)
                concepts.append(canon)
        return concepts

    def compute_semantic_similarity(self, texts: List[str], jd_text: str) -> np.ndarray:
        _, semantic_jd = extract_jd_core_sections(jd_text)
        if not texts or not semantic_jd.strip():
            return np.zeros(len(texts), dtype=float)
        if self._embedder is not None:
            res_emb = self._embedder.encode(texts, normalize_embeddings=True)
            jd_emb = self._embedder.encode([semantic_jd], normalize_embeddings=True)
            sims = cosine_similarity(jd_emb, res_emb).flatten()
            return np.clip(sims, 0.0, 1.0)

        # Calibrated TF-IDF + JD-concept fallback: avoids 2-doc IDF inversion and long-resume norm dilution
        from .skill_matcher import find_skill_evidence

        jd_concepts = self._extract_jd_concepts(semantic_jd)
        jd_skill_keys = {canonical_skill_key(s) for s in extract_skills_from_text(semantic_jd, self.known_skills)}
        jd_concept_set = set(jd_concepts)
        concept_weights = {c: (2.0 if c in jd_skill_keys else 1.0) for c in jd_concepts}
        total_jd_weight = sum(concept_weights.values()) or 1.0

        scores: List[float] = []
        focused_docs: List[str] = []
        for cand_text in texts:
            cand_raw = cand_text or ""
            cand_lower = cand_raw.lower()
            cand_raw_tokens = {t.strip(".-/") for t in re.findall(r"[a-z0-9][a-z0-9+#./\-]*", cand_lower)}
            cand_canon_tokens = {canonical_skill_key(t) for t in cand_raw_tokens if t}
            cand_concepts = cand_raw_tokens | cand_canon_tokens

            matched_set = set()
            for concept in jd_concepts:
                if concept in cand_concepts:
                    matched_set.add(concept)
                elif concept in jd_skill_keys and find_skill_evidence(cand_raw, concept) is not None:
                    matched_set.add(concept)

            matched_weight = sum(concept_weights[c] for c in matched_set)
            jd_cov = matched_weight / total_jd_weight
            # Preserve 2x weight for discriminating skill tokens over generic words
            focused_tokens = sorted(matched_set | (cand_raw_tokens & jd_concept_set))
            weighted_tokens: List[str] = []
            for tok in focused_tokens:
                slug = tok.replace(" ", "_")
                weighted_tokens.append(slug)
                if tok in jd_skill_keys:
                    weighted_tokens.append(slug)
            focused_docs.append(" ".join(weighted_tokens) if weighted_tokens else cand_raw)
            scores.append(jd_cov)

        jd_vec_tokens: List[str] = []
        for c in jd_concepts:
            slug = c.replace(" ", "_")
            jd_vec_tokens.append(slug)
            if c in jd_skill_keys:
                jd_vec_tokens.append(slug)
        jd_vec_str = " ".join(jd_vec_tokens) if jd_vec_tokens else semantic_jd

        # Avoid small-batch IDF inversion; skill weighting already prioritizes core requirements
        vectorizer = TfidfVectorizer(
            stop_words="english",
            use_idf=False,
            sublinear_tf=True,
            token_pattern=r"(?u)[a-zA-Z0-9][a-zA-Z0-9+#._]*",
            ngram_range=(1, 1),
        )
        matrix = vectorizer.fit_transform(focused_docs + [jd_vec_str])
        tfidf_sims = np.clip(cosine_similarity(matrix[-1], matrix[:-1]).flatten(), 0.0, 1.0)

        blended = [
            float(np.clip(0.60 * cov + 0.40 * float(ts), 0.0, 1.0))
            for cov, ts in zip(scores, tfidf_sims)
        ]
        return np.array(blended, dtype=float)

    def predict_roles(self, feature_texts: List[str]) -> Tuple[List[str], List[str]]:
        if not feature_texts:
            return [], []
        if self.role_model is None or self.category_model is None:
            return ["Unavailable"] * len(feature_texts), ["Unavailable"] * len(feature_texts)

        pred_roles: List[str] = []
        pred_cats: List[str] = []
        for text in feature_texts:
            skill_tokens = _skills_only_feature_text(text)
            if not skill_tokens:
                pred_roles.append("Insufficient evidence")
                pred_cats.append("Insufficient evidence")
            else:
                role = str(self.role_model.predict([skill_tokens])[0])
                pred_roles.append(role)
                pred_cats.append(universal_mapper_fixed(role))
        return pred_roles, pred_cats

    def rank_candidates(
        self,
        candidates: List[Dict[str, Any]],
        job_description: str,
        required_skills: Optional[List[str]] = None,
        keyword_weight: float = settings.KEYWORD_WEIGHT,
        semantic_weight: float = settings.SEMANTIC_WEIGHT,
    ) -> Tuple[List[Dict[str, Any]], List[Dict[str, str]], List[str], float, float]:
        """Deduplicate candidates, predict roles separately, score against structured JD, and rank."""
        total_w = keyword_weight + semantic_weight
        if total_w <= 0:
            keyword_weight, semantic_weight = 0.55, 0.45
        else:
            keyword_weight, semantic_weight = keyword_weight / total_w, semantic_weight / total_w

        jd_meta = self.parse_job_description(job_description, explicit_skills=required_skills)
        self.last_jd_meta = jd_meta
        req_skills: List[str] = jd_meta["required_skills"]
        pref_skills: List[str] = jd_meta["preferred_skills"]
        jd_qualities: List[str] = jd_meta.get("professional_qualities", [])
        req_weights: Dict[str, int] = jd_meta.get("requirement_weights") or {s: 2 for s in req_skills}
        requirements_inferred: bool = bool(jd_meta.get("requirements_inferred", False))
        target_role: str = jd_meta["target_role"]

        unique_candidates: List[Dict[str, Any]] = []
        extra_skipped: List[Dict[str, str]] = []
        seen_profiles = set()

        for cand in candidates:
            sig = cand.get("profile_signature") or (
                f"{'|'.join(canonical_skill_key(s) for s in cand.get('skills', []))}||"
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

        raw_pred_roles, raw_pred_cats = self.predict_roles(feature_texts)
        sem_scores = self.compute_semantic_similarity(match_texts, job_description)

        results: List[Dict[str, Any]] = []
        for idx, cand in enumerate(unique_candidates):
            resume_text = cand.get("resume_text") or ""
            cand_skills = filter_technical_skills(cand.get("skills", []))

            matched_info = match_candidate_skills(
                required_skills=req_skills,
                preferred_skills=pref_skills,
                candidate_skills=cand_skills,
                resume_text=resume_text,
                allow_partial=False,
            )
            matched = matched_info["matched_required"]
            partial = matched_info["partial_required"]
            missing = matched_info["missing_required"]
            matched_pref = matched_info["matched_preferred"]
            missing_pref = matched_info["missing_preferred"]
            additional = matched_info["additional_skills"]
            resolved_cand_skills = matched_info["resolved_candidate_skills"]
            requirement_statuses = matched_info["requirement_statuses"]
            qualities_eval = evaluate_professional_qualities(jd_qualities, resume_text)

            # Insufficient-evidence guard for role prediction
            if not resolved_cand_skills and len(re.sub(r"\s+", " ", resume_text).strip()) < 60:
                pred_role = "Insufficient evidence"
                pred_cat = "Insufficient evidence"
            else:
                pred_role = raw_pred_roles[idx]
                pred_cat = raw_pred_cats[idx]

            alignment, alignment_expl = self.evaluate_role_alignment(
                target_role=target_role,
                predicted_role=pred_role,
                predicted_category=pred_cat,
                matched_required=matched,
                required_skills=req_skills,
            )

            score_info = calculate_weighted_job_match_score(
                required_weights=req_weights,
                matched_skills=matched,
                partial_skills=partial,
                missing_skills=missing,
                equal_weights=True,
            )

            cand_qual = cand.get("qualification", "Not specified")
            cand_exp = cand.get("experience_level", "Not specified")
            resume_gaps = self.evaluate_candidate_gaps(
                req_skills=req_skills,
                missing_req=missing,
                partial_req=partial,
                missing_pref=missing_pref,
                req_qual=jd_meta.get("required_qualification", "Not specified"),
                cand_qual=cand_qual,
                req_exp=jd_meta.get("required_experience_level", "Not specified"),
                cand_exp=cand_exp,
                target_role=target_role,
                pred_role=pred_role,
                alignment=alignment,
            )

            sem_score = float(sem_scores[idx])
            if score_info["status"] == "unable_to_calculate":
                overall: Optional[float] = None
                precise_score: Optional[float] = None
                job_match_status = "unable_to_calculate"
                job_match_label = "Unable to calculate — no technical skills found."
                explanation = "Unable to calculate — no technical skills found in the job description."
                kw_pct = 0.0
            else:
                overall = float(score_info["display_score"])
                precise_score = float(score_info["precise_score"])
                job_match_status = "scored"
                job_match_label = score_info["display_label"]
                kw_pct = precise_score
                total_req = score_info["total_required"]
                inferred_prefix = "Required technical skills inferred from responsibilities. " if requirements_inferred else ""
                if overall == 100.0:
                    explanation = (
                        f"{inferred_prefix}Matched all {total_req} of {total_req} required technical skills "
                        f"({job_match_label}). Exact 100% requirement match."
                    )
                else:
                    parts = [
                        f"{inferred_prefix}Matched {len(matched)} of {total_req} required technical skills ({job_match_label})."
                    ]
                    if missing:
                        parts.append(f"{len(missing)} required technical skill(s) were not found in the resume: {', '.join(missing)}.")
                    if jd_qualities:
                        parts.append("Professional qualities were evaluated separately without affecting this technical score.")
                    explanation = " ".join(parts)

            results.append(
                {
                    "candidate_id": cand["candidate_id"],
                    "candidate_name": cand.get("candidate_name", "Not specified"),
                    "filename": cand.get("filename", f"{cand['candidate_id']}.pdf"),
                    "target_role": target_role,
                    "predicted_role": pred_role,
                    "predicted_category": pred_cat,
                    "role_alignment": alignment,
                    "role_alignment_explanation": alignment_expl,
                    "overall_score": overall,
                    "precise_match_score": precise_score,
                    "job_match_status": job_match_status,
                    "job_match_label": job_match_label,
                    "keyword_score": round(kw_pct, 2),
                    "semantic_score": round(sem_score * 100.0, 2),
                    "matched_skills": matched,
                    "partial_skills": partial,
                    "missing_skills": missing,
                    "matched_preferred_skills": matched_pref,
                    "missing_preferred_skills": missing_pref,
                    "additional_skills": additional,
                    "professional_qualities": qualities_eval,
                    "requirement_weights": req_weights,
                    "requirement_statuses": requirement_statuses,
                    "matched_critical_count": int(score_info["matched_critical_count"]),
                    "skill_evidence": matched_info["skill_evidence"],
                    "qualification": cand_qual,
                    "experience_level": cand_exp,
                    "experience_years": cand.get("experience_years", "Not specified"),
                    "extraction_method": cand.get("extraction_method", "pdf_text"),
                    "score_explanation": explanation,
                    "resume_gaps": resume_gaps,
                }
            )

        def _exp_years_num(val: str) -> float:
            m = re.search(r"(\d+(?:\.\d+)?)", str(val or ""))
            return float(m.group(1)) if m else 0.0

        results.sort(
            key=lambda r: (
                1 if r["overall_score"] is None else 0,
                -(r["overall_score"] if r["overall_score"] is not None else -1.0),
                -int(r["matched_critical_count"]),
                -self._exp_rank(r["experience_level"]),
                -_exp_years_num(r.get("experience_years", "")),
                -r["semantic_score"],
                -len(r["matched_skills"]),
                r["candidate_id"],
            )
        )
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
            "Target Role",
            "Predicted Job Role",
            "Predicted Category",
            "Role Alignment",
            "Technical Job Match Score (%)",
            "Matched Skills",
            "Missing Skills",
            "Extra Skills",
            "Professional Qualities",
            "Matched Preferred Skills",
            "Missing Preferred Skills",
            "Qualification",
            "Experience Level",
            "Experience Years",
            "Extraction Method",
            "Skill Match Summary",
        ]
        writer = csv.DictWriter(output, fieldnames=fieldnames)
        writer.writeheader()
        for c in ranked_candidates:
            qual_str = "; ".join(
                f"{q.get('quality')}: {q.get('status')}"
                for q in (c.get("professional_qualities") or [])
                if isinstance(q, dict)
            )
            writer.writerow(
                {
                    "Rank": c["rank"],
                    "Candidate ID": c["candidate_id"],
                    "Candidate Name": c.get("candidate_name", "Not specified"),
                    "Filename": c["filename"],
                    "Target Role": c.get("target_role", "Not specified"),
                    "Predicted Job Role": c["predicted_role"],
                    "Predicted Category": c["predicted_category"],
                    "Role Alignment": c.get("role_alignment", "Not specified"),
                    "Technical Job Match Score (%)": c.get("job_match_label") or (c["overall_score"] if c["overall_score"] is not None else "Unable to calculate"),
                    "Matched Skills": ", ".join(c["matched_skills"]) if c["matched_skills"] else "None",
                    "Missing Skills": ", ".join(c["missing_skills"]) if c["missing_skills"] else "None",
                    "Extra Skills": ", ".join(c["additional_skills"]) if c["additional_skills"] else "None",
                    "Professional Qualities": qual_str or "None identified in JD",
                    "Matched Preferred Skills": ", ".join(c.get("matched_preferred_skills") or []) or "None",
                    "Missing Preferred Skills": ", ".join(c.get("missing_preferred_skills") or []) or "None",
                    "Qualification": c["qualification"],
                    "Experience Level": c["experience_level"],
                    "Experience Years": c.get("experience_years", "Not specified"),
                    "Extraction Method": c.get("extraction_method", "pdf_text"),
                    "Skill Match Summary": c["score_explanation"],
                }
            )
        return output.getvalue()
