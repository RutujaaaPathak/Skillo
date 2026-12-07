"""Turn a syllabus as teachers have it (pasted text, a .txt, a Word file or
a PDF) into a list of topics, grouped under their unit and chapter.

It reads the usual shapes of a syllabus:
    Unit 1: Algebra                -> starts a unit
    Chapter 2 - Linear equations   -> starts a chapter
    - Solving for x                -> a topic
    Quadratics: roots, the formula -> a topic with a description
    Sets, relations, functions     -> three topics
and skips the parts that are not topics (textbooks, references, marks...).
The teacher checks and edits the list before anything is saved.
"""
import io
import re
import zipfile
from xml.etree import ElementTree

MAX_TOPICS = 300
MAX_FILE_BYTES = 10 * 1024 * 1024

_UNIT = re.compile(r"^(unit|module|part|section|block)\b\s*[-:.]?\s*([0-9]+|[ivxlc]+\b|[a-z]\b)?\s*[-:.–—)]*\s*(.*)$", re.I)
_CHAPTER = re.compile(r"^(chapter|ch\.|lesson)\s*[-:.]?\s*([0-9]+|[ivxlc]+\b)?\s*[-:.–—)]*\s*(.*)$", re.I)
_SKIP_SECTION = re.compile(
    r"^(text\s*books?|reference(s| books?)?|suggested readings?|further readings?|course outcomes?|"
    r"learning outcomes?|course objectives?|objectives?|evaluation|assessment|scheme of (examination|evaluation)|"
    r"marks distribution|credits?|prerequisites?|pre-requisites?|web ?resources|online resources)\b",
    re.I,
)
_BULLET = re.compile(r"^\s*(?:[-*•·▪◦‣>]+|\(?\d+(?:\.\d+)*[.)]|\(?[a-z][.)]|\(?[ivx]+[.)])\s+", re.I)
# The document's own title and course details, not topics.
_TITLE_LINE = re.compile(r"\b(syllabus|course code|course title|semester|credits?\s*[:=]|l\s*-\s*t\s*-\s*p)\b", re.I)
_HOURS = re.compile(r"\s*[\[(]?\s*\d+\s*(hours?|hrs?|periods?|lectures?|L)\s*[\])]?\s*$", re.I)


class SyllabusFileError(ValueError):
    """A file that cannot be read; the message is shown to the teacher."""


def _clean(text: str) -> str:
    text = _HOURS.sub("", text.strip())
    return re.sub(r"\s+", " ", text).strip(" .;,-–—:")


def normalize(text: str | None) -> str:
    """For matching topics: case, spacing, punctuation and a plural 's' do not matter."""
    words = re.sub(r"[^a-z0-9]+", " ", (text or "").lower()).split()
    return " ".join(w[:-1] if len(w) > 3 and w.endswith("s") and not w.endswith("ss") else w for w in words)


def _heading(match: re.Match, word: str) -> tuple[str, str]:
    """('Unit 1: Algebra', 'rest of the line after the title, if any')."""
    number = (match.group(2) or "").upper() if (match.group(2) or "").isalpha() else (match.group(2) or "")
    rest = match.group(3) or ""
    title, _, more = rest.partition(":") if ":" in rest else (rest, "", "")
    if len(title.split()) > 8:  # a long run-on line: keep the first words as the title
        title, more = "", rest
    label = f"{word.capitalize()} {number}".strip()
    title = _clean(title)
    return (f"{label}: {title}" if title else label)[:255], more


def _topics_from(line: str) -> list[tuple[str, str | None]]:
    """One line of a unit's body into topics (name, description)."""
    line = _clean(_BULLET.sub("", line))
    if len(line) < 2 or line.replace(" ", "").isdigit():
        return []
    if ":" in line:
        name, _, desc = line.partition(":")
        if 0 < len(name.split()) <= 8:
            return [(_clean(name)[:255], _clean(desc) or None)]
    parts = [p for p in re.split(r"\s*[;,]\s*|\s+[–—]\s+", line) if p.strip()]
    if len(parts) >= 2 and all(len(p.split()) <= 8 for p in parts):
        return [(_clean(p)[:255], None) for p in parts if len(_clean(p)) >= 2]
    return [(line[:255], None)]


def parse_syllabus(text: str) -> list[dict]:
    entries: list[dict] = []
    seen: set[tuple[str, str]] = set()
    unit = chapter = None
    skipping = False

    def add(items, unit, chapter):
        for name, desc in items:
            key = (normalize(unit), normalize(name))
            if not normalize(name) or key in seen or len(entries) >= MAX_TOPICS:
                continue
            seen.add(key)
            entries.append({"unit": unit, "chapter": chapter, "topic": name, "description": desc})

    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            continue
        bare = _BULLET.sub("", line)
        m = _UNIT.match(bare)
        if m and (m.group(2) or m.group(3)):
            unit, more = _heading(m, m.group(1))
            chapter, skipping = None, False
            add(_topics_from(more) if more.strip() else [], unit, chapter)
            continue
        m = _CHAPTER.match(bare)
        if m and (m.group(2) or m.group(3)):
            chapter, more = _heading(m, "Chapter")
            skipping = False
            add(_topics_from(more) if more.strip() else [], unit, chapter)
            continue
        if _SKIP_SECTION.match(bare):
            skipping = True
            continue
        if skipping or _TITLE_LINE.search(bare):
            continue
        add(_topics_from(line), unit, chapter)
    return entries


def _docx_text(content: bytes) -> str:
    try:
        with zipfile.ZipFile(io.BytesIO(content)) as z:
            xml = z.read("word/document.xml")
    except (zipfile.BadZipFile, KeyError):
        raise SyllabusFileError("This Word file could not be opened. Save it again as .docx, or paste the text.")
    ns = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
    lines = []
    for para in ElementTree.fromstring(xml).iter(f"{ns}p"):
        lines.append("".join(t.text or "" for t in para.iter(f"{ns}t")))
    return "\n".join(lines)


def _pdf_text(content: bytes) -> str:
    try:
        import fitz  # PyMuPDF, only if the server has it
    except ImportError:
        raise SyllabusFileError("This server cannot read PDF files. Copy the syllabus text from the PDF and paste it instead.")
    try:
        doc = fitz.open(stream=content, filetype="pdf")
    except Exception:
        raise SyllabusFileError("This PDF could not be opened. Paste the syllabus text instead.")
    text = "\n".join(page.get_text() for page in doc)
    doc.close()
    if not text.strip():
        raise SyllabusFileError("This PDF has no text to read (it may be a scanned image). Paste the syllabus text instead.")
    return text


def file_text(filename: str, content: bytes) -> str:
    if len(content) > MAX_FILE_BYTES:
        raise SyllabusFileError("The file is larger than 10 MB.")
    ext = (filename or "").rsplit(".", 1)[-1].lower()
    if ext in ("txt", "md", "csv"):
        for enc in ("utf-8-sig", "cp1252", "latin-1"):
            try:
                return content.decode(enc)
            except UnicodeDecodeError:
                continue
    if ext == "docx":
        return _docx_text(content)
    if ext == "pdf":
        return _pdf_text(content)
    raise SyllabusFileError("Use a .txt, .docx or .pdf file, or paste the text.")
