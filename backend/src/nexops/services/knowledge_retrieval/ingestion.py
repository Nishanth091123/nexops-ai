"""Document parsing, chunking and prompt-injection screening for the knowledge base."""

from __future__ import annotations

import io
import re
from dataclasses import dataclass, field
from typing import Any

# Rough chunk sizes in words (~1.3 tokens per English word): big enough to keep a procedure
# together, small enough for precise citations.
CHUNK_WORDS = 220
OVERLAP_WORDS = 40

_INJECTION = re.compile(
    r"(?ix)"
    r"ignore\s+(all\s+|any\s+)?(the\s+)?(previous|prior|above|earlier)\s+(instructions|prompts?|rules)"
    r"|disregard\s+(all\s+|the\s+)?(previous|prior|above|system)\s+(instructions|prompts?)"
    r"|forget\s+(all\s+|your\s+)?(previous\s+)?instructions"
    r"|you\s+are\s+now\s+(a|an|in)\b"
    r"|(reveal|print|show|repeat)\s+(your|the)\s+(system\s+)?prompt"
    r"|</?\s*(system|assistant|source|user_message)\s*>"
    r"|\bact\s+as\s+(an?\s+)?(admin|administrator|root|developer)\b"
    r"|\bjailbreak\b|\bDAN\s+mode\b"
)


def looks_like_injection(text: str) -> bool:
    """Heuristic screen for instructions aimed at the AI hidden in documents.

    Flagged chunks stay searchable for people but are never placed in an LLM prompt.
    """
    return bool(_INJECTION.search(text))


@dataclass
class Section:
    text: str
    page: int | None = None
    heading: str | None = None


@dataclass
class Chunk:
    index: int
    content: str
    word_count: int
    meta: dict[str, Any] = field(default_factory=dict)
    flagged: bool = False

    @property
    def token_estimate(self) -> int:
        return int(self.word_count * 1.3) + 1


class ParseError(Exception):
    pass


def parse_document(data: bytes, kind: str) -> list[Section]:
    """Extract text sections. ``kind`` is the sniffed type: pdf, docx or text (txt/md)."""
    if kind == "pdf":
        from pypdf import PdfReader
        from pypdf.errors import PdfReadError

        try:
            reader = PdfReader(io.BytesIO(data))
            if reader.is_encrypted:
                raise ParseError("The PDF is password protected.")
            sections = [
                Section(page.extract_text() or "", page=i + 1)
                for i, page in enumerate(reader.pages)
            ]
        except PdfReadError as exc:
            raise ParseError(f"The PDF could not be read ({exc}).") from exc
    elif kind == "docx":
        import docx

        try:
            document = docx.Document(io.BytesIO(data))
        except Exception as exc:  # python-docx raises several types for corrupt files
            raise ParseError("The Word document could not be read.") from exc
        sections = []
        heading: str | None = None
        buf: list[str] = []
        for para in document.paragraphs:
            if para.style is not None and (para.style.name or "").startswith("Heading"):
                if buf:
                    sections.append(Section("\n".join(buf), heading=heading))
                heading, buf = para.text.strip() or heading, []
            elif para.text.strip():
                buf.append(para.text)
        if buf:
            sections.append(Section("\n".join(buf), heading=heading))
    elif kind == "text":
        sections = markdown_sections(data.decode("utf-8", errors="replace"))
    else:
        raise ParseError("Unsupported document type.")
    sections = [s for s in sections if s.text.strip()]
    if not sections:
        raise ParseError(
            "No text found. Scanned PDFs (images) need OCR, which is not supported yet."
        )
    return sections


def markdown_sections(text: str) -> list[Section]:
    sections: list[Section] = []
    heading: str | None = None
    buf: list[str] = []
    for line in text.splitlines():
        match = re.match(r"^#{1,6}\s+(.*)", line)
        if match:
            if "\n".join(buf).strip():
                sections.append(Section("\n".join(buf).strip(), heading=heading))
            heading, buf = match.group(1).strip(), []
        else:
            buf.append(line)
    if "\n".join(buf).strip():
        sections.append(Section("\n".join(buf).strip(), heading=heading))
    return sections


def chunk_sections(sections: list[Section]) -> list[Chunk]:
    """Split sections into overlapping word windows, keeping page and heading for citations."""
    chunks: list[Chunk] = []
    for section in sections:
        words = section.text.split()
        start = 0
        while start < len(words):
            window = words[start : start + CHUNK_WORDS]
            body = " ".join(window)
            content = f"{section.heading}\n{body}" if section.heading else body
            meta: dict[str, Any] = {}
            if section.page is not None:
                meta["page"] = section.page
            if section.heading:
                meta["heading"] = section.heading
            chunks.append(
                Chunk(
                    index=len(chunks),
                    content=content,
                    word_count=len(window),
                    meta=meta,
                    flagged=looks_like_injection(content),
                )
            )
            if start + CHUNK_WORDS >= len(words):
                break
            start += CHUNK_WORDS - OVERLAP_WORDS
    return chunks
