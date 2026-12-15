"""Load the policy PDFs and split them into chunks that can be searched and cited.

Each chunk is a LangChain Document. Its id is the clause ID used in citations, and its
metadata holds clause_id, title, doc (file name) and page.

A PDF that numbers its own clauses (a line starting "LEAVE-4.1 Title") is split at those
lines and cited by those IDs. Text without one gets an ID from its file name and page.
"""
import re
import unicodedata
from collections import Counter
from pathlib import Path

from langchain_community.document_loaders import PyPDFLoader
from langchain_core.documents import Document
from langchain_text_splitters import RecursiveCharacterTextSplitter
from pypdf.errors import PyPdfError

POLICY_DIR = Path(__file__).resolve().parents[2] / "data" / "policies"

# Needs a dot in the number, so "COVID-19 Guidelines" is not taken for a clause.
CLAUSE_HEADING = re.compile(r"([A-Z]{2,}-\d+(?:\.\d+)+)\s+(\S.*)")
APPENDIX = re.compile(r"(?:Appendix|Annexure|Annex|Schedule)\s+[A-Z0-9]+\b")  # ends the last clause
TITLE_LENGTH = 120

# About 250 tokens: small enough to cite precisely and to fit the reranker's limit.
# The overlap keeps a sentence that crosses a boundary whole in one of the two chunks.
splitter = RecursiveCharacterTextSplitter(chunk_size=1000, chunk_overlap=150)


class PolicyError(ValueError):
    """A problem in the policy files that a person needs to fix."""


def normalise(text: str) -> str:
    """Compare quotes by their words only.

    PDF text has line breaks mid-sentence, words hyphenated across lines, and joined
    letters such as the single character for "fi".
    """
    text = unicodedata.normalize("NFKC", text).replace("­", "").replace("’", "'")
    text = re.sub(r"[-‐‑]\s*", "", text)
    return re.sub(r"\s+", " ", text).strip().lower()


def _id_prefix(path: Path) -> str:
    """leave_policy.pdf -> LEAVE"""
    def slug(text: str) -> str:
        return re.sub(r"[^A-Z0-9]+", "-", text.upper()).strip("-")[:40].strip("-")

    return slug(re.sub(r"(?i)policy", "", path.stem)) or slug(path.stem) or "DOC"


def _page_lines(pages: list[Document]) -> list[list[str]]:
    """The lines of each page, without headers and footers repeated on most pages."""
    lines = [[ln.strip() for ln in p.page_content.splitlines() if ln.strip()] for p in pages]

    def key(line: str) -> str:
        return re.sub(r"\d+", "#", line)  # the page number differs on every page

    edges = Counter(k for page in lines for k in {key(ln) for ln in page[:2] + page[-2:]})
    repeated = {k for k, count in edges.items() if count >= 3 and count > len(pages) / 2}
    return [
        [ln for i, ln in enumerate(page)
         if not (key(ln) in repeated and (i < 2 or i >= len(page) - 2))]
        for page in lines
    ]


def _sections(pages: list[Document], prefix: str, name: str) -> list[Document]:
    """Whole clauses, which may run over a page break, and the text outside any clause."""
    sections: list[Document] = []

    def begin(section_id: str, title: str, page: int, numbered: bool) -> None:
        sections.append(Document(page_content="", metadata={
            "clause_id": section_id, "title": title, "page": page, "numbered": numbered,
        }))

    for page, lines in enumerate(_page_lines(pages), start=1):
        if not sections or not sections[-1].metadata["numbered"]:
            begin(f"{prefix}-P{page}", f"{name}, page {page}", page, numbered=False)
        for line in lines:
            if heading := CLAUSE_HEADING.match(line):
                begin(heading[1], heading[2][:TITLE_LENGTH], page, numbered=True)
            elif APPENDIX.match(line):
                begin(f"{prefix}-P{page}", line[:TITLE_LENGTH], page, numbered=False)
            sections[-1].page_content += line + "\n"
    return [s for s in sections if s.page_content.strip()]


def load_pdf(path: Path) -> list[Document]:
    try:
        pages = PyPDFLoader(str(path)).load()
    except (PyPdfError, ValueError, OSError) as error:
        raise PolicyError(f"{path.name} could not be read: {error}") from error
    for page in pages:
        page.page_content = page.page_content.replace("\x00", "")  # PostgreSQL rejects these
    if not any(page.page_content.strip() for page in pages):
        raise PolicyError(f"{path.name} has no text. If it is a scan, run OCR on it first.")

    name = re.sub(r"[_\-\s]+", " ", path.stem).strip()
    seen: Counter[str] = Counter()
    clauses = []
    for chunk in splitter.split_documents(_sections(pages, _id_prefix(path), name)):
        section_id, numbered = chunk.metadata["clause_id"], chunk.metadata["numbered"]
        seen[section_id] += 1
        part = seen[section_id]
        # A long clause, or an ID also listed in a table of contents, has more than one part
        clause_id = f"{section_id}-{part}"
        if numbered:
            clause_id = section_id if part == 1 else f"{section_id}-part{part}"
        clauses.append(Document(
            id=clause_id,
            page_content=chunk.page_content,
            metadata={
                "clause_id": clause_id, "title": chunk.metadata["title"],
                "doc": path.name, "page": chunk.metadata["page"],
            },
        ))
    return clauses


def load_clauses(folder: Path | None = None) -> list[Document]:
    folder = folder or POLICY_DIR
    files = sorted(p for p in folder.rglob("*") if p.is_file()) if folder.exists() else []
    if other := [p.name for p in files if p.suffix.lower() != ".pdf"]:
        raise PolicyError(f"Only PDF files can be loaded. Convert or remove: {', '.join(other)}")

    clauses: list[Document] = []
    used: dict[str, str] = {}  # clause ID -> file
    for path in files:
        loaded = load_pdf(path)
        for clause in loaded:
            if clause.id in used:
                raise PolicyError(f"{path.name} and {used[clause.id]} both have a clause "
                                  f"{clause.id}. Remove or rename one of them.")
        used |= {clause.id: path.name for clause in loaded}
        clauses += loaded
    return clauses
