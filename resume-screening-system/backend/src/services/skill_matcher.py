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
    "vue": "Vue",
    "redux": "Redux",
    "tailwind css": "Tailwind CSS",
    "responsive design": "Responsive Design",
    "debugging": "Debugging",
    "ui designs / wireframes": "UI Designs / Wireframes",
    "accessibility": "Accessibility",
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
    "excel": "Excel",
    "data analysis": "Data Analysis",
    "data visualization": "Data Visualization",
    "statistics": "Statistics",
    "looker": "Looker",
    "data cleaning": "Data Cleaning",
    "business intelligence": "Business Intelligence",
    "computer vision": "Computer Vision",
    "llms": "LLMs",
    "mlops": "MLOps",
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
    "bootstrap": "Bootstrap",
    "angular": "Angular",
    "express.js": "Express.js",
    "jira": "Jira",
    "sql server": "SQL Server",
    "android sdk": "Android SDK",
    "ios": "iOS",
    "flutter": "Flutter",
}

_NODE_CONTEXT_RE = re.compile(
    r"\b(?:javascript|typescript|react|express|next\.?js|npm|yarn|backend|api|apis|web|server|mongodb|postgresql|mysql|sql|docker|full[\s\-]*stack|vue|angular|html|css|rest)\b",
    re.IGNORECASE,
)

# Category B: Professional Qualities (extracted & displayed separately; NEVER scored as missing technical skills)
PROFESSIONAL_QUALITY_TAXONOMY: List[Dict[str, Any]] = [
    {
        "name": "Communication",
        "jd_patterns": [
            r"\b(?:good|strong|effective|excellent|clear)?\s*communication(?:\s+skills?)?\b",
            r"\bverbal\s+and\s+written\b",
            r"\bcommunicat(?:e|ing)\s+(?:with|clearly)\b",
        ],
        "direct_patterns": [
            r"\b(?:good|strong|effective|excellent|clear)?\s*communication(?:\s+skills?)?\b",
            r"\bverbal\s+and\s+written\b",
        ],
        "partial_patterns": [
            r"\b(?:presented|presentation|collaborated\s+with\s+stakeholders|documentation|client\s+calls|stakeholder)\b",
        ],
    },
    {
        "name": "Teamwork",
        "jd_patterns": [
            r"\bteam\s*work\b",
            r"\bability\s+to\s+work\s+in\s+a\s+team\b",
            r"\bteam\s+player\b",
            r"\bcollaborat(?:e|ing)\s+(?:closely\s+)?with\s+(?:designers|developers|engineers|teams)\b",
        ],
        "direct_patterns": [
            r"\bteam\s*work\b",
            r"\bteam\s+player\b",
            r"\bworked?\s+in\s+a\s+team\b",
        ],
        "partial_patterns": [
            r"\b(?:collaborat(?:ed|ing)|cross-functional|paired|with\s+(?:designers|backend\s+developers|team))\b",
        ],
    },
    {
        "name": "Time Management",
        "jd_patterns": [r"\btime[\s\-]+management\b", r"\bprioritiz(?:e|ation)\b"],
        "direct_patterns": [r"\btime[\s\-]+management\b"],
        "partial_patterns": [r"\b(?:meet(?:ing)?\s+deadlines|on\s+schedule|timely\s+delivery|sprint\s+deadlines)\b"],
    },
    {
        "name": "Punctuality",
        "jd_patterns": [r"\bpunctuality\b", r"\bpunctual\b"],
        "direct_patterns": [r"\bpunctuality\b", r"\bpunctual\b"],
        "partial_patterns": [r"\b(?:on[\s\-]+time|timely\s+attendance)\b"],
    },
    {
        "name": "Leadership",
        "jd_patterns": [r"\bleadership(?:\s+qualit(?:y|ies))?\b", r"\bmentoring\b"],
        "direct_patterns": [r"\bleadership\b", r"\bteam\s+lead\b"],
        "partial_patterns": [r"\b(?:led\s+(?:a|the)?\s*team|mentored|guided\s+junior|spearheaded)\b"],
    },
    {
        "name": "Problem Solving",
        "jd_patterns": [
            r"\b(?:strong\s+)?problem[\s\-]+solving(?:\s+attitude|\s+skills?)?\b",
            r"\banalytical\s+thinking\b",
        ],
        "direct_patterns": [
            r"\bproblem[\s\-]+solving\b",
            r"\banalytical\s+thinking\b",
        ],
        "partial_patterns": [r"\b(?:troubleshoot(?:ed|ing)|resolved\s+(?:complex\s+)?issues|root\s+cause)\b"],
    },
    {
        "name": "Adaptability",
        "jd_patterns": [r"\badaptability\b", r"\badaptable\b", r"\bwillingness\s+to\s+learn\b"],
        "direct_patterns": [r"\badaptability\b", r"\badaptable\b"],
        "partial_patterns": [r"\b(?:fast\s+learner|quick\s+learner|adapted\s+to)\b"],
    },
    {
        "name": "Decision-Making",
        "jd_patterns": [r"\bdecision[\s\-]+making\b"],
        "direct_patterns": [r"\bdecision[\s\-]+making\b"],
        "partial_patterns": [r"\b(?:evaluated\s+trade-?offs|architectural\s+decisions)\b"],
    },
    {
        "name": "Self-Motivation",
        "jd_patterns": [r"\bself[\s\-]+motiv(?:ated|ation)\b", r"\bself[\s\-]+starter\b"],
        "direct_patterns": [r"\bself[\s\-]+motiv(?:ated|ation)\b", r"\bself[\s\-]+starter\b"],
        "partial_patterns": [r"\b(?:independently|took\s+initiative|proactive(?:ly)?)\b"],
    },
    {
        "name": "Work Ethic",
        "jd_patterns": [r"\bwork\s+ethic\b", r"\bcommitment\s+to\s+(?:quality|excellence)\b"],
        "direct_patterns": [r"\bwork\s+ethic\b", r"\bdedication\b"],
        "partial_patterns": [r"\b(?:ownership|accountability)\b"],
    },
    {
        "name": "Attention to Detail",
        "jd_patterns": [r"\battention\s+to\s+detail\b", r"\bdetail[\s\-]+oriented\b"],
        "direct_patterns": [r"\battention\s+to\s+detail\b", r"\bdetail[\s\-]+oriented\b"],
        "partial_patterns": [r"\b(?:thorough\s+(?:testing|code\s+reviews))\b"],
    },
]

PROFESSIONAL_QUALITY_KEYS = {
    "communication",
    "communication skills",
    "good communication",
    "good communication skills",
    "teamwork",
    "team work",
    "team player",
    "ability to work in a team",
    "time management",
    "punctuality",
    "leadership",
    "leadership qualities",
    "problem solving",
    "problem-solving",
    "problem-solving attitude",
    "strong problem-solving attitude",
    "adaptability",
    "decision-making",
    "decision making",
    "self-motivation",
    "self-motivated",
    "self-starter",
    "work ethic",
    "attention to detail",
    "creativity",
}

# Category C: General Job Expectations (tracked separately; never counted as technical skills)
GENERAL_EXPECTATION_RULES: List[Tuple[str, str]] = [
    ("Deliver quality products", r"\b(?:deliver(?:ing)?\s+(?:high[\s\-]*)?quality\s+products?|commitment\s+to\s+delivering\s+quality)\b"),
    ("Meet project deadlines", r"\b(?:meet(?:ing)?\s+(?:project\s+)?deadlines|timely\s+delivery)\b"),
    ("Follow company standards and code quality", r"\b(?:follow\s+(?:company\s+standards|code\s+quality)|maintain\s+code\s+quality)\b"),
    ("Maintain productivity", r"\bmaintain(?:ing)?\s+productivity\b"),
    ("Collaborate across teams/departments", r"\bcollaborat(?:e|ing)\s+(?:across\s+)?(?:with\s+)?(?:different\s+departments|teams|designers\s+and\s+backend)\b"),
    ("Follow development methodologies", r"\bfollow\s+(?:agile\s+)?development\s+methodolog(?:y|ies)\b"),
]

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
    "restful service": "rest api",
    "restful services": "rest api",
    "rest service": "rest api",
    "rest services": "rest api",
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
    "vanilla js": "javascript",
    "vanilla javascript": "javascript",
    "ts": "typescript",
    "reactjs": "react",
    "react.js": "react",
    "react js": "react",
    "react-native": "react native",
    "vuejs": "vue",
    "vue.js": "vue",
    "vue js": "vue",
    "tailwind": "tailwind css",
    "tailwindcss": "tailwind css",
    "responsive web design": "responsive design",
    "responsive layouts": "responsive design",
    "responsive ui": "responsive design",
    "responsive interfaces": "responsive design",
    "troubleshooting": "debugging",
    "browser debugging": "debugging",
    "bug fixing": "debugging",
    "ui designs": "ui designs / wireframes",
    "ui design": "ui designs / wireframes",
    "wireframes": "ui designs / wireframes",
    "wireframe": "ui designs / wireframes",
    "wireframing": "ui designs / wireframes",
    "ui designs or wireframes": "ui designs / wireframes",
    "ui designs/wireframes": "ui designs / wireframes",
    "ui design / wireframe": "ui designs / wireframes",
    "design mockups": "ui designs / wireframes",
    "web accessibility": "accessibility",
    "wcag": "accessibility",
    "a11y": "accessibility",
    "nodejs": "node.js",
    "node js": "node.js",
    "expressjs": "express.js",
    "express": "express.js",
    "express js": "express.js",
    "angularjs": "angular",
    "angular.js": "angular",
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
    "ms excel": "excel",
    "microsoft excel": "excel",
    "data analytics": "data analysis",
    "statistical analysis": "statistics",
    "llm": "llms",
    "large language model": "llms",
    "large language models": "llms",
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
        if lower in _NON_SPLIT_COMPOUNDS or lower in SKILL_ALIAS_MAP or lower in CANONICAL_DISPLAY_NAMES:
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

    # Context-aware "Node" -> Node.js equivalence (only when web/backend tech context supports it)
    if key == "node.js" and _NODE_CONTEXT_RE.search(text):
        node_match = _compile_variant_pattern("node").search(text)
        if node_match:
            return node_match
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


def is_professional_quality_or_expectation(term: str) -> bool:
    """Return True if `term` belongs to Category B (Professional Qualities) or Category C (General Expectations)."""
    low = re.sub(r"\s+", " ", str(term or "").strip().lower())
    if not low:
        return False
    if low in PROFESSIONAL_QUALITY_KEYS:
        return True
    for entry in PROFESSIONAL_QUALITY_TAXONOMY:
        if any(re.search(pat, low, re.IGNORECASE) for pat in entry["jd_patterns"]):
            return True
    for _, exp_pat in GENERAL_EXPECTATION_RULES:
        if re.search(exp_pat, low, re.IGNORECASE):
            return True
    return False


def filter_technical_skills(skills: Sequence[str]) -> List[str]:
    """Keep only normalized Category A technical skills, removing Category B qualities and Category C expectations."""
    filtered: List[str] = []
    seen = set()
    for skill in normalize_skills(list(skills)):
        if is_professional_quality_or_expectation(skill):
            continue
        key = canonical_skill_key(skill)
        if key and key not in seen:
            seen.add(key)
            filtered.append(skill)
    return filtered


def extract_professional_qualities(text: str) -> List[str]:
    """Extract Category B Professional Qualities mentioned in JD or resume text without duplicates."""
    if not text:
        return []
    found: List[Tuple[int, str]] = []
    for entry in PROFESSIONAL_QUALITY_TAXONOMY:
        best_pos: Optional[int] = None
        for pat in entry["jd_patterns"]:
            m = re.search(pat, text, re.IGNORECASE)
            if m and (best_pos is None or m.start() < best_pos):
                best_pos = m.start()
        if best_pos is not None:
            found.append((best_pos, entry["name"]))
    found.sort(key=lambda item: item[0])
    return [name for _, name in found]


def evaluate_professional_qualities(
    required_qualities: Sequence[str], resume_text: str
) -> List[Dict[str, str]]:
    """
    Evaluate extracted JD Professional Qualities against resume text separately.
    Statuses: 'Found in Resume', 'Partially Supported', or 'Not Mentioned'.
    """
    text = resume_text or ""
    tax_by_name = {entry["name"].lower(): entry for entry in PROFESSIONAL_QUALITY_TAXONOMY}
    results: List[Dict[str, str]] = []
    seen = set()
    for q in required_qualities:
        q_clean = re.sub(r"\s+", " ", str(q or "").strip())
        q_low = q_clean.lower()
        if not q_low or q_low in seen:
            continue
        seen.add(q_low)
        entry = tax_by_name.get(q_low)
        if entry is None:
            m = re.search(rf"\b{re.escape(q_clean)}\b", text, re.IGNORECASE) if text else None
            if m:
                results.append(
                    {
                        "quality": q_clean,
                        "status": "Found in Resume",
                        "evidence": f"Mentioned in resume ('{m.group(0)}')",
                    }
                )
            else:
                results.append(
                    {
                        "quality": q_clean,
                        "status": "Not Mentioned",
                        "evidence": "Not explicitly mentioned in resume.",
                    }
                )
            continue

        direct_match = None
        for pat in entry["direct_patterns"]:
            m = re.search(pat, text, re.IGNORECASE)
            if m:
                direct_match = m.group(0).strip()
                break
        if direct_match:
            results.append(
                {
                    "quality": entry["name"],
                    "status": "Found in Resume",
                    "evidence": f"Mentioned in resume ('{direct_match}')",
                }
            )
            continue

        partial_match = None
        for pat in entry["partial_patterns"]:
            m = re.search(pat, text, re.IGNORECASE)
            if m:
                partial_match = m.group(0).strip()
                break
        if partial_match:
            results.append(
                {
                    "quality": entry["name"],
                    "status": "Partially Supported",
                    "evidence": f"Supported in experience/projects ('{partial_match}')",
                }
            )
        else:
            results.append(
                {
                    "quality": entry["name"],
                    "status": "Not Mentioned",
                    "evidence": "Not explicitly mentioned in resume.",
                }
            )
    return results


def extract_general_expectations(text: str) -> List[str]:
    """Extract Category C General Job Expectations separately from technical skills."""
    if not text:
        return []
    found: List[Tuple[int, str]] = []
    for label, pat in GENERAL_EXPECTATION_RULES:
        m = re.search(pat, text, re.IGNORECASE)
        if m:
            found.append((m.start(), label))
    found.sort(key=lambda item: item[0])
    return [label for _, label in found]


def match_candidate_skills(
    required_skills: Sequence[str],
    preferred_skills: Sequence[str],
    candidate_skills: Sequence[str],
    resume_text: str = "",
    allow_partial: bool = False,
) -> Dict[str, Any]:
    """
    Match candidate technical skills + direct resume evidence against normalized required and preferred JD skills.
    Excludes professional qualities and general expectations from technical scoring.
    Guarantees deduplication, case-insensitivity, alias equivalence, and exact token boundaries.
    """
    req_map: Dict[str, str] = {}
    for s in split_skill_phrases(list(required_skills)):
        if is_professional_quality_or_expectation(s):
            continue
        key = canonical_skill_key(s)
        if key and key not in req_map:
            # Preserve JD display spelling when known/clean, else canonical label
            req_map[key] = preferred_skill_label(s) if key in CANONICAL_DISPLAY_NAMES else re.sub(r"\s+", " ", s.strip())

    pref_map: Dict[str, str] = {}
    for s in split_skill_phrases(list(preferred_skills)):
        if is_professional_quality_or_expectation(s):
            continue
        key = canonical_skill_key(s)
        if key and key not in req_map and key not in pref_map:
            pref_map[key] = preferred_skill_label(s) if key in CANONICAL_DISPLAY_NAMES else re.sub(r"\s+", " ", s.strip())

    cand_map: Dict[str, str] = {}
    for s in split_skill_phrases(list(candidate_skills)):
        if is_professional_quality_or_expectation(s):
            continue
        key = canonical_skill_key(s)
        if key and key not in cand_map:
            cand_map[key] = preferred_skill_label(s)

    matched_required: List[str] = []
    partial_required: List[str] = []
    missing_required: List[str] = []
    matched_preferred: List[str] = []
    missing_preferred: List[str] = []
    requirement_statuses: Dict[str, str] = {}
    skill_evidence: Dict[str, str] = {}

    for key, label in req_map.items():
        if key in cand_map:
            matched_required.append(label)
            requirement_statuses[label] = "Matched"
            evidence_span = find_skill_evidence(resume_text, label) if resume_text else None
            skill_evidence[label] = (
                f"Matched: found '{evidence_span}' in resume" if evidence_span else f"Matched candidate skill '{cand_map[key]}'"
            )
        else:
            evidence_span = find_skill_evidence(resume_text, label) if resume_text else None
            if evidence_span:
                matched_required.append(label)
                requirement_statuses[label] = "Matched"
                cand_map[key] = label
                skill_evidence[label] = f"Matched: found '{evidence_span}' in resume text"
            else:
                partial_span = (
                    find_partial_skill_evidence(resume_text, label, list(cand_map.values()))
                    if (allow_partial and (resume_text or cand_map))
                    else None
                )
                if partial_span:
                    partial_required.append(label)
                    requirement_statuses[label] = "Partial"
                    skill_evidence[label] = f"Partial evidence: found '{partial_span}' in resume"
                else:
                    missing_required.append(label)
                    requirement_statuses[label] = "Missing"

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
        "partial_required": partial_required,
        "missing_required": missing_required,
        "matched_preferred": matched_preferred,
        "missing_preferred": missing_preferred,
        "additional_skills": additional_skills,
        "requirement_statuses": requirement_statuses,
        "skill_evidence": skill_evidence,
        "resolved_candidate_skills": list(cand_map.values()),
    }


# Functional supporting evidence cues (kept for optional advisory inspection)
PARTIAL_SKILL_CUES: Dict[str, List[str]] = {
    "responsive design": [
        "mobile-friendly", "mobile friendly", "media queries", "flexbox", "css grid",
        "cross-browser", "browser compatibility", "mobile and desktop", "tablet",
    ],
    "rest api": ["fetch api", "axios", "http endpoints", "http client", "api integration", "backend integration"],
    "debugging": ["devtools", "chrome devtools", "bug fixes", "fixed bugs", "bug fix", "troubleshoot"],
    "ui designs / wireframes": ["figma", "adobe xd", "sketch", "prototype", "prototyping", "mockups", "mockup"],
    "git": ["version control", "pull request", "pull requests"],
    "accessibility": ["aria", "screen reader", "keyboard navigation", "semantic html"],
    "ci/cd": ["github actions", "gitlab ci", "jenkins"],
}


def find_partial_skill_evidence(
    resume_text: str,
    required_skill: str,
    candidate_skills: Sequence[str] = (),
) -> Optional[str]:
    """Return supporting partial evidence in resume text/skills if the skill is only indirectly demonstrated."""
    key = canonical_skill_key(required_skill)
    cues = PARTIAL_SKILL_CUES.get(key)
    if not cues:
        return None
    haystack = " ".join(
        [str(resume_text or "")] + [str(s) for s in candidate_skills if s]
    )
    if not haystack.strip():
        return None
    for cue in cues:
        match = _compile_variant_pattern(cue).search(haystack)
        if match:
            return match.group(0)
    return None


def _format_pct_label(value: float) -> str:
    rounded = round(float(value), 2)
    if rounded.is_integer():
        return f"{int(rounded)}%"
    return f"{rounded:.2f}".rstrip("0").rstrip(".") + "%"


def calculate_weighted_job_match_score(
    required_weights: Dict[str, int],
    matched_skills: Sequence[str],
    partial_skills: Sequence[str],
    missing_skills: Sequence[str],
    equal_weights: bool = True,
) -> Dict[str, Any]:
    """
    Calculate Technical Job Match Score strictly from unique required technical skills:
      - Equal-weight mode (default): Technical Job Match Score = (Matched Technical Skills / Total Required Technical Skills) * 100
      - All matched -> exactly 100.0 ("100%"); any missing -> < 100.0 (e.g. 5/7 -> 71.43%)
      - Extra skills never inflate or penalize the score
      - Retains matched_critical_count (weight >= 3) for tie-breaking
      - No required technical skills -> status='unable_to_calculate'
    """
    weight_by_key: Dict[str, int] = {}
    for skill, w in required_weights.items():
        if is_professional_quality_or_expectation(skill):
            continue
        key = canonical_skill_key(skill)
        if key:
            weight_by_key[key] = max(weight_by_key.get(key, 0), int(w) if int(w) in {1, 2, 3} else 2)

    if not weight_by_key:
        return {
            "status": "unable_to_calculate",
            "display_score": None,
            "precise_score": None,
            "display_label": "Unable to calculate — no technical skills found.",
            "earned_points": 0.0,
            "possible_points": 0.0,
            "matched_critical_count": 0,
            "matched_count": 0,
            "partial_count": 0,
            "missing_count": 0,
            "total_required": 0,
        }

    matched_keys = {canonical_skill_key(s) for s in matched_skills if canonical_skill_key(s) in weight_by_key}
    partial_keys = (
        {canonical_skill_key(s) for s in partial_skills if canonical_skill_key(s) in weight_by_key} - matched_keys
        if not equal_weights
        else set()
    )
    missing_keys = set(weight_by_key.keys()) - matched_keys - partial_keys

    matched_critical_count = sum(1 for key in matched_keys if weight_by_key.get(key, 2) >= 3)
    if equal_weights:
        possible_points = float(len(weight_by_key))
        earned_points = float(len(matched_keys))
    else:
        possible_points = float(sum(weight_by_key.values()))
        earned_points = sum(weight_by_key[k] for k in matched_keys) + sum(0.5 * weight_by_key[k] for k in partial_keys)

    raw_pct = (earned_points / possible_points) * 100.0 if possible_points > 0 else 0.0
    precise_score = round(raw_pct, 2)

    all_matched = len(matched_keys) == len(weight_by_key) and not partial_keys and not missing_keys
    if all_matched:
        display_score = 100.0
        precise_score = 100.0
    else:
        precise_score = min(99.99, precise_score)
        display_score = precise_score

    return {
        "status": "scored",
        "display_score": display_score,
        "precise_score": precise_score,
        "display_label": _format_pct_label(display_score),
        "earned_points": round(earned_points, 2),
        "possible_points": round(possible_points, 2),
        "matched_critical_count": matched_critical_count,
        "matched_count": len(matched_keys),
        "partial_count": len(partial_keys),
        "missing_count": len(missing_keys),
        "total_required": len(weight_by_key),
    }
