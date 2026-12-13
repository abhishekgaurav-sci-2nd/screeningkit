"""Resume reader: pull text out of a PDF, DOCX or text file and guess name, email, phone and skills.

A person always checks the result. Nothing here touches the network, the disk or the log.
"""
import io
import re
import zipfile
from html import unescape
from typing import Any, Dict, List, Optional, Sequence

MAX_BYTES = 5_000_000
MAX_PAGES = 12
MAX_CHARS = 100_000
MAX_DOCX_XML_BYTES = 20 * 1024 * 1024

# Same idea as suggest_skills in app/core/questions.py: a mention of the key counts as the skill.
DEFAULT_ALIASES: Dict[str, str] = {
    "js": "javascript", "node": "javascript", "nodejs": "javascript", "react": "javascript", "typescript": "javascript",
    "postgres": "sql", "postgresql": "sql", "mysql": "sql", "rest": "api", "restful": "api", "spring boot": "spring",
    "jpa": "hibernate", "k8s": "devops", "kubernetes": "devops", "docker": "devops", "cicd": "devops", "jenkins": "devops",
    "selenium": "testing", "qa": "testing", "junit": "testing", "django": "python", "flask": "python", "fastapi": "python"}

COMMON_TECHNOLOGIES = (
    "angular", "vue", "react", "svelte", "nextjs", "kotlin", "swift", "golang", "rust", "scala", "ruby", "php", "perl",
    "typescript", "javascript", "python", "java", "csharp", "c++", "mongodb", "redis", "kafka", "rabbitmq", "elasticsearch",
    "cassandra", "dynamodb", "oracle", "postgresql", "mysql", "sql", "terraform", "ansible", "kubernetes", "docker",
    "jenkins", "aws", "azure", "gcp", "graphql", "grpc", "pandas", "numpy", "spark", "hadoop", "airflow", "tensorflow",
    "pytorch", "django", "flask", "fastapi", "spring", "hibernate", "nodejs", "express", "laravel", "rails", "dotnet",
    "selenium", "junit", "git", "linux", "nginx", "snowflake", "tableau", "html", "css", "sass", "webpack", "flutter")

_NAME_BLOCKLIST = {"resume", "curriculum", "vitae", "cv", "profile", "summary", "objective", "developer", "engineer",
                   "manager", "address"}
_EMAIL = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9\-]+(?:\.[A-Za-z0-9\-]+)*\.[A-Za-z]{2,}")
_PHONE = re.compile(r"(?<![\w.])(\+?[\d(][\d\s\-()]{6,}\d)(?![\w])")
_NAME_LINE = re.compile(r"^[A-Za-z][A-Za-z .'\-]*$")


def _printable_ratio(text: str) -> float:
    ok = sum(1 for c in text if c.isprintable() or c in "\n\r\t")
    return ok / len(text)


def _docx_text(zf: zipfile.ZipFile) -> str:
    info = zf.getinfo("word/document.xml")
    if info.file_size > MAX_DOCX_XML_BYTES:
        raise ValueError("The Word file is too large to read")
    # Read with a hard cap too, in case the header lies about the size.
    with zf.open(info) as fh:
        raw = fh.read(MAX_DOCX_XML_BYTES + 1)
    if len(raw) > MAX_DOCX_XML_BYTES:
        raise ValueError("The Word file is too large to read")
    xml = raw.decode("utf-8", errors="replace")
    xml = re.sub(r"</w:p>|<w:br\s*/?>", "\n", xml)
    xml = re.sub(r"<w:tab\s*/?>", " ", xml)
    xml = re.sub(r"<[^>]+>", "", xml)
    return unescape(xml)


def _pdf_text(data: bytes) -> str:
    from pypdf import PdfReader
    reader = PdfReader(io.BytesIO(data))
    if reader.is_encrypted:
        raise ValueError("The PDF is password protected")
    parts = []
    for page in reader.pages[:MAX_PAGES]:
        parts.append(page.extract_text() or "")
    return "\n".join(parts)


def extract_text(data: bytes) -> str:
    """Readable text of a PDF, DOCX or text upload. The type comes from the bytes, never a file name."""
    if not data:
        raise ValueError("The file is empty")
    if len(data) > MAX_BYTES:
        raise ValueError("The file is too large (limit %d MB)" % (MAX_BYTES // 1_000_000))
    text = None
    if data[:5] == b"%PDF-":
        try:
            text = _pdf_text(data)
        except ValueError:
            raise
        except Exception:
            raise ValueError("The PDF could not be read")
    elif data[:2] == b"PK":
        try:
            zf = zipfile.ZipFile(io.BytesIO(data))
            names = zf.namelist()
        except zipfile.BadZipFile:
            raise ValueError("Upload a PDF, Word (.docx) or text file")
        if "word/document.xml" not in names:
            raise ValueError("Upload a PDF, Word (.docx) or text file")
        try:
            text = _docx_text(zf)
        except (zipfile.BadZipFile, RuntimeError, NotImplementedError, EOFError):
            raise ValueError("The Word file could not be read")
    else:
        try:
            text = data.decode("utf-8")
        except UnicodeDecodeError:
            text = data.decode("latin-1")
        if "\x00" in text or _printable_ratio(text) < 0.9:
            raise ValueError("Upload a PDF, Word (.docx) or text file")
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    if not text.strip():
        raise ValueError("No text found: a scanned resume cannot be read yet")
    return text[:MAX_CHARS]


def _find_emails(text: str) -> List[str]:
    return [m.group(0).lower() for m in _EMAIL.finditer(text)]


def _find_phone(text: str) -> str:
    for m in _PHONE.finditer(text):
        candidate = re.sub(r"\s+", " ", m.group(1)).strip()
        digits = re.sub(r"\D", "", candidate)
        if len(digits) < 8 or len(digits) > 15:
            continue
        if re.fullmatch(r"(19|20)\d{2}\s*[-–]\s*(19|20)\d{2}", candidate):
            continue
        return candidate
    return ""


def _name_from_lines(text: str) -> str:
    lines = [ln.strip() for ln in text.split("\n") if ln.strip()][:8]
    for line in lines:
        if "@" in line or any(c.isdigit() for c in line) or not _NAME_LINE.match(line):
            continue
        words = line.split()
        if not 2 <= len(words) <= 4:
            continue
        lowered = {w.strip(".'-").lower() for w in words}
        if lowered & _NAME_BLOCKLIST:
            continue
        return line.title()
    return ""


def _name_from_email(email: str) -> str:
    local = email.split("@", 1)[0]
    parts = [p for p in re.split(r"[._\-\d]+", local) if p]
    return " ".join(p.capitalize() for p in parts) if len(parts) >= 2 else ""


def _mentions(lowered_padded: str, term: str) -> bool:
    return " %s " % term in lowered_padded


def _normalise(text: str) -> str:
    lowered = text.lower().replace("ci/cd", "cicd").replace("node.js", "nodejs").replace("c#", "csharp").replace(".net", "dotnet")
    lowered = re.sub(r"[^a-z0-9+#]+", " ", lowered)
    return " " + lowered + " "


def parse_resume(text: str, bank_skills: Sequence[str], aliases: Optional[Dict[str, str]] = None) -> Dict[str, Any]:
    """Best-guess name, email, phone and technologies. Every field may be empty: a person checks them."""
    text = text or ""
    aliases = DEFAULT_ALIASES if aliases is None else aliases
    warnings: List[str] = []

    emails = _find_emails(text)
    distinct = list(dict.fromkeys(emails))
    email = distinct[0] if distinct else ""
    if not distinct:
        warnings.append("No email address was found.")
    elif len(distinct) > 1:
        warnings.append("More than one email address was found; the first was used.")

    # Do not let an email on the first line be mistaken for a name or phone.
    name = _name_from_lines(text)
    if not name and email:
        name = _name_from_email(email)
    if not name:
        warnings.append("The name could not be worked out.")

    phone = _find_phone(_EMAIL.sub(" ", text))

    padded = _normalise(text)
    known = {s.lower() for s in bank_skills} - {"general", ""}
    skills = {s for s in known if _mentions(padded, s)}
    for alias, skill in aliases.items():
        if skill.lower() in known and _mentions(padded, alias.lower()):
            skills.add(skill.lower())
    others = sorted(t for t in set(COMMON_TECHNOLOGIES) if t not in skills and _mentions(padded, t))

    return {"name": name, "email": email, "phone": phone, "skills": sorted(skills),
            "other_technologies": others, "warnings": warnings}
