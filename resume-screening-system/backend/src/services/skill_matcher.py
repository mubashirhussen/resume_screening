from functools import lru_cache
import re
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

# Canonical key -> preferred display label
CANONICAL_DISPLAY_NAMES: Dict[str, str] = {
    "python": "Python",
    "numpy": "NumPy",
    "pandas": "Pandas",
    "scikit-learn": "Scikit-Learn",
    "tensorflow": "TensorFlow",
    "pytorch": "PyTorch",
    "matplotlib": "Matplotlib",
    "seaborn": "Seaborn",
    "rest api": "REST APIs",
    "fastapi": "FastAPI",
    "flask": "Flask",
    "django": "Django",
    "git": "Git",
    "github": "GitHub",
    "gitlab": "GitLab",
    "postman": "Postman",
    "vs code": "VS Code",
    "jupyter notebook": "Jupyter Notebook",
    "machine learning": "Machine Learning",
    "deep learning": "Deep Learning",
    "nlp": "NLP",
    "c": "C",
    "c++": "C++",
    "c#": "C#",
    ".net": ".NET",
    "java": "Java",
    "javascript": "JavaScript",
    "typescript": "TypeScript",
    "react": "React",
    "react native": "React Native",
    "node.js": "Node.js",
    "next.js": "Next.js",
    "html": "HTML",
    "css": "CSS",
    "sql": "SQL",
    "nosql": "NoSQL",
    "mysql": "MySQL",
    "postgresql": "PostgreSQL",
    "mongodb": "MongoDB",
    "redis": "Redis",
    "spring": "Spring",
    "spring boot": "Spring Boot",
    "microservices": "Microservices",
    "json": "JSON",
    "graphql": "GraphQL",
    "go": "Go",
    "rust": "Rust",
    "php": "PHP",
    "power bi": "Power BI",
    "tableau": "Tableau",
    "spark": "Spark",
    "docker": "Docker",
    "kubernetes": "Kubernetes",
    "aws": "AWS",
    "azure": "Azure",
    "gcp": "GCP",
    "linux": "Linux",
    "ci/cd": "CI/CD",
    "pytest": "pytest",
    "unittest": "unittest",
    "unit testing": "Unit Testing",
    "object-oriented programming": "Object-Oriented Programming",
    "ui/ux": "UI/UX",
    "web3": "Web3",
    "solidity": "Solidity",
    "ethereum": "Ethereum",
    "android sdk": "Android SDK",
    "ios": "iOS",
    "flutter": "Flutter",
    "communication": "Communication",
    "teamwork": "Teamwork",
    "problem solving": "Problem Solving",
}

# Normalized alias form -> canonical skill key
SKILL_ALIAS_MAP: Dict[str, str] = {
    "py": "python",
    "python3": "python",
    "python 3": "python",
    "num py": "numpy",
    "pd": "pandas",
    "scikit learn": "scikit-learn",
    "scikitlearn": "scikit-learn",
    "sklearn": "scikit-learn",
    "tf": "tensorflow",
    "tensor flow": "tensorflow",
    "rest api": "rest api",
    "rest apis": "rest api",
    "rest-api": "rest api",
    "rest-apis": "rest api",
    "restful api": "rest api",
    "restful apis": "rest api",
    "fast api": "fastapi",
    "git hub": "github",
    "vscode": "vs code",
    "vs-code": "vs code",
    "visual studio code": "vs code",
    "jupyter": "jupyter notebook",
    "jupyterlab": "jupyter notebook",
    "jupyter lab": "jupyter notebook",
    "jupyter-notebook": "jupyter notebook",
    "ml": "machine learning",
    "dl": "deep learning",
    "natural language processing": "nlp",
    "cpp": "c++",
    "c plus plus": "c++",
    "csharp": "c#",
    "c sharp": "c#",
    "dotnet": ".net",
    "asp.net": ".net",
    "asp net": ".net",
    "js": "javascript",
    "ecmascript": "javascript",
    "ts": "typescript",
    "reactjs": "react",
    "react.js": "react",
    "react js": "react",
    "react-native": "react native",
    "nodejs": "node.js",
    "node js": "node.js",
    "nextjs": "next.js",
    "next js": "next.js",
    "html5": "html",
    "css3": "css",
    "postgres": "postgresql",
    "mongo": "mongodb",
    "no sql": "nosql",
    "no-sql": "nosql",
    "springboot": "spring boot",
    "spring-boot": "spring boot",
    "golang": "go",
    "k8s": "kubernetes",
    "amazon web services": "aws",
    "google cloud": "gcp",
    "google cloud platform": "gcp",
    "cicd": "ci/cd",
    "ci cd": "ci/cd",
    "unit tests": "unit testing",
    "unit test": "unit testing",
    "oop": "object-oriented programming",
    "object oriented programming": "object-oriented programming",
    "object-oriented programming": "object-oriented programming",
    "ui/ux design": "ui/ux",
    "ui ux": "ui/ux",
    "ui ux design": "ui/ux",
    "web3js": "web3",
    "web3.js": "web3",
    "android development": "android sdk",
    "powerbi": "power bi",
}

# Canonical key -> all surface text forms that identify this skill in resumes/JDs
_CANONICAL_TO_VARIANTS: Dict[str, List[str]] = {}
for _alias, _canon in SKILL_ALIAS_MAP.items():
    _CANONICAL_TO_VARIANTS.setdefault(_canon, []).append(_alias)
for _canon, _display in CANONICAL_DISPLAY_NAMES.items():
    _CANONICAL_TO_VARIANTS.setdefault(_canon, [])
    if _canon not in _CANONICAL_TO_VARIANTS[_canon]:
        _CANONICAL_TO_VARIANTS[_canon].insert(0, _canon)
    if _display.lower() not in _CANONICAL_TO_VARIANTS[_canon]:
        _CANONICAL_TO_VARIANTS[_canon].append(_display.lower())

# Keep genuine slash/ampersand compound skills intact rather than splitting them
_NON_SPLIT_COMPOUNDS = {"ci/cd", "ui/ux", "tcp/ip", "r&d", "html/css"}

DEFAULT_KNOWN_SKILLS = set(CANONICAL_DISPLAY_NAMES.values())


def canonical_skill_key(skill: str) -> str:
    """Normalize a skill string into a canonical lowercase identifier for comparison."""
    text = re.sub(r"\s+", " ", str(skill or "").strip()).lower()
    if not text:
        return ""

    # Normalize spaced separators around hyphens/slashes (e.g., "scikit - learn" -> "scikit-learn")
    text = re.sub(r"\s*-\s*", "-", text)
    text = re.sub(r"\s*/\s*", "/", text)

    if text in SKILL_ALIAS_MAP:
        return SKILL_ALIAS_MAP[text]

    hyphen_spaced = text.replace("-", " ").replace("_", " ")
    hyphen_spaced = re.sub(r"\s+", " ", hyphen_spaced).strip()
    if hyphen_spaced in SKILL_ALIAS_MAP:
        return SKILL_ALIAS_MAP[hyphen_spaced]
    if hyphen_spaced in CANONICAL_DISPLAY_NAMES:
        return hyphen_spaced

    return SKILL_ALIAS_MAP.get(text, text)


def preferred_skill_label(raw_skill: str) -> str:
    """Return preferred display casing for a known skill, or cleaned original casing."""
    cleaned = re.sub(r"\s+", " ", str(raw_skill or "").strip())
    if not cleaned:
        return ""
    key = canonical_skill_key(cleaned)
    if key in CANONICAL_DISPLAY_NAMES:
        return CANONICAL_DISPLAY_NAMES[key]
    return cleaned


def split_skill_phrases(skills_input: Any) -> List[str]:
    """Split comma/newline/composite '&' skill phrases cleanly without breaking compound terms."""
    if skills_input is None:
        return []
    if isinstance(skills_input, float):
        return []
    if isinstance(skills_input, str):
        raw_items = [s.strip() for s in re.split(r"[,;\n]+", skills_input) if s.strip()]
    else:
        raw_items = [str(s).strip() for s in skills_input if str(s).strip()]

    expanded: List[str] = []
    for item in raw_items:
        lower = re.sub(r"\s+", " ", item.lower()).strip()
        if lower in _NON_SPLIT_COMPOUNDS:
            expanded.append(item)
            continue
        # Expand composite phrases like "Machine Learning & NLP" or "NumPy and Pandas"
        if re.search(r"\s+(?:&|and)\s+", item, re.IGNORECASE):
            parts = [p.strip() for p in re.split(r"\s+(?:&|and)\s+", item, flags=re.IGNORECASE) if p.strip()]
            if len(parts) > 1 and all(len(p) >= 1 for p in parts):
                expanded.extend(parts)
                continue
        expanded.append(item)
    return expanded


def normalize_skills(skills_input: Any) -> List[str]:
    """Normalize and deduplicate a skill string or iterable while preserving order."""
    raw_items = split_skill_phrases(skills_input)
    cleaned: List[str] = []
    seen = set()
    for item in raw_items:
        key = canonical_skill_key(item)
        if not key or key in seen:
            continue
        seen.add(key)
        cleaned.append(preferred_skill_label(item))
    return cleaned


@lru_cache(maxsize=4096)
def _compile_variant_pattern(variant: str) -> re.Pattern[str]:
    """Build a token-aware regex preventing partial collisions (e.g. C vs C++, Java vs JavaScript)."""
    v = variant.strip().lower()
    escaped = re.escape(v)
    # Allow flexible whitespace or hyphen between multi-word terms (use lambda to avoid re.sub escape expansion)
    escaped = re.sub(r"(?:\\ |\\-)+", lambda _: r"[\s\-]+", escaped)

    # Left boundary: avoid matching inside alphanumeric/plus/hash/dot identifiers unless term begins with dot
    if v.startswith("."):
        left = r"(?<![A-Za-z0-9_+#])"
    else:
        left = r"(?<![A-Za-z0-9_+#.])"

    # Right boundary: protect C vs C++/C#, Java vs JavaScript, SQL vs NoSQL, Git vs GitHub
    right = r"(?![A-Za-z0-9_+#])"

    if v in {"react", "reactjs", "react.js", "react js"}:
        right = r"(?!\s+native\b)(?![A-Za-z0-9_+#])"
    elif v == "c":
        # Extra guard against matching "C." initials or inside "O(C)"? Keep clean token check around punctuation
        left = r"(?<![A-Za-z0-9_+#.\-])"
        right = r"(?![A-Za-z0-9_+#])"

    return re.compile(left + escaped + right, re.IGNORECASE)


def _find_skill_match(text: str, skill: str) -> Optional[re.Match[str]]:
    """Return the first token-aware regex match for `skill` (or a valid alias) in `text`."""
    if not text or not skill:
        return None
    key = canonical_skill_key(skill)
    variants = list(_CANONICAL_TO_VARIANTS.get(key, []))
    cleaned_raw = re.sub(r"\s+", " ", skill.strip()).lower()
    if cleaned_raw and cleaned_raw not in variants:
        variants.insert(0, cleaned_raw)
    if key and key not in variants:
        variants.append(key)

    # Check longer variants first for clean evidence spans
    for variant in sorted(set(variants), key=len, reverse=True):
        if not variant:
            continue
        match = _compile_variant_pattern(variant).search(text)
        if match:
            return match
    return None


def find_skill_evidence(text: str, skill: str) -> Optional[str]:
    """Return the exact matched text snippet if `skill` (or a valid alias) appears as a distinct token."""
    match = _find_skill_match(text, skill)
    return match.group(0) if match else None


def extract_skills_from_text(text: str, skill_vocab: Sequence[str]) -> List[str]:
    """Extract normalized skills present in `text` using token-aware matching without duplicates, in text order."""
    if not text:
        return []
    found: List[Tuple[int, str]] = []
    seen = set()
    for skill in skill_vocab:
        key = canonical_skill_key(skill)
        if not key or key in seen:
            continue
        match = _find_skill_match(text, skill)
        if match is not None:
            seen.add(key)
            found.append((match.start(), preferred_skill_label(skill)))
    found.sort(key=lambda pair: pair[0])
    return [label for _, label in found]


def match_candidate_skills(
    required_skills: Sequence[str],
    preferred_skills: Sequence[str],
    candidate_skills: Sequence[str],
    resume_text: str = "",
) -> Dict[str, Any]:
    """
    Match candidate skills + direct resume evidence against normalized required and preferred JD skills.
    Guarantees deduplication, case-insensitivity, alias equivalence, and exact token boundaries.
    """
    req_map: Dict[str, str] = {}
    for s in split_skill_phrases(list(required_skills)):
        key = canonical_skill_key(s)
        if key and key not in req_map:
            # Preserve JD display spelling when known/clean, else canonical label
            req_map[key] = preferred_skill_label(s) if key in CANONICAL_DISPLAY_NAMES else re.sub(r"\s+", " ", s.strip())

    pref_map: Dict[str, str] = {}
    for s in split_skill_phrases(list(preferred_skills)):
        key = canonical_skill_key(s)
        if key and key not in req_map and key not in pref_map:
            pref_map[key] = preferred_skill_label(s) if key in CANONICAL_DISPLAY_NAMES else re.sub(r"\s+", " ", s.strip())

    cand_map: Dict[str, str] = {}
    for s in split_skill_phrases(list(candidate_skills)):
        key = canonical_skill_key(s)
        if key and key not in cand_map:
            cand_map[key] = preferred_skill_label(s)

    matched_required: List[str] = []
    missing_required: List[str] = []
    matched_preferred: List[str] = []
    missing_preferred: List[str] = []
    skill_evidence: Dict[str, str] = {}

    for key, label in req_map.items():
        if key in cand_map:
            matched_required.append(label)
            evidence_span = find_skill_evidence(resume_text, label) if resume_text else None
            skill_evidence[label] = (
                f"Found '{evidence_span}' in resume" if evidence_span else f"Matched candidate skill '{cand_map[key]}'"
            )
        else:
            evidence_span = find_skill_evidence(resume_text, label) if resume_text else None
            if evidence_span:
                matched_required.append(label)
                cand_map[key] = label
                skill_evidence[label] = f"Found '{evidence_span}' directly in resume text"
            else:
                missing_required.append(label)

    for key, label in pref_map.items():
        if key in cand_map:
            matched_preferred.append(label)
            evidence_span = find_skill_evidence(resume_text, label) if resume_text else None
            skill_evidence[label] = (
                f"Preferred skill '{evidence_span}' found in resume"
                if evidence_span
                else f"Matched candidate skill '{cand_map[key]}'"
            )
        else:
            evidence_span = find_skill_evidence(resume_text, label) if resume_text else None
            if evidence_span:
                matched_preferred.append(label)
                cand_map[key] = label
                skill_evidence[label] = f"Preferred skill '{evidence_span}' found in resume"
            else:
                missing_preferred.append(label)

    additional_skills = [
        label for key, label in cand_map.items() if key not in req_map and key not in pref_map
    ]

    return {
        "required_skills": list(req_map.values()),
        "preferred_skills": list(pref_map.values()),
        "matched_required": matched_required,
        "missing_required": missing_required,
        "matched_preferred": matched_preferred,
        "missing_preferred": missing_preferred,
        "additional_skills": additional_skills,
        "skill_evidence": skill_evidence,
        "resolved_candidate_skills": list(cand_map.values()),
    }
