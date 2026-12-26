"""Exact section, line, and character span citation indexing and verification."""

from __future__ import annotations

import re

from opsworkbench.models import CitedSpan, DocumentSection

_SECTION_RE = re.compile(r"^\[SECTION:\s*([A-Z0-9_]+)\s*-\s*([^\]]+)\]\s*$")


def parse_sections(document_text: str) -> list[DocumentSection]:
    """Parse [SECTION: KEY - Title] blocks with exact 1-indexed line ranges."""
    lines = document_text.splitlines()
    headers: list[tuple[int, str, str]] = []
    for idx, line in enumerate(lines):
        match = _SECTION_RE.match(line.strip())
        if match:
            headers.append((idx + 1, match.group(1).strip(), match.group(2).strip()))

    if not headers:
        return [
            DocumentSection(
                key="DOCUMENT",
                title="Document",
                line_start=1,
                line_end=max(1, len(lines)),
                text=document_text,
            )
        ]

    sections: list[DocumentSection] = []
    for i, (line_start, key, title) in enumerate(headers):
        line_end = headers[i + 1][0] - 1 if i + 1 < len(headers) else len(lines)
        while line_end > line_start and not lines[line_end - 1].strip():
            line_end -= 1
        text = "\n".join(lines[line_start - 1 : line_end])
        sections.append(
            DocumentSection(
                key=key,
                title=title,
                line_start=line_start,
                line_end=line_end,
                text=text,
            )
        )
    return sections


class CitationIndex:
    """Computes exact line and character spans inside a frozen source document."""

    def __init__(self, document_text: str) -> None:
        self.document_text = document_text
        self.sections = parse_sections(document_text)
        self._line_starts: list[int] = [0]
        for idx, ch in enumerate(document_text):
            if ch == "\n":
                self._line_starts.append(idx + 1)

    def char_to_line(self, char_offset: int) -> int:
        """Convert 0-indexed character offset to 1-indexed line number."""
        low = 0
        high = len(self._line_starts) - 1
        while low <= high:
            mid = (low + high) // 2
            if self._line_starts[mid] <= char_offset:
                low = mid + 1
            else:
                high = mid - 1
        return max(1, high + 1)

    def section_for_line(self, line_num: int) -> str:
        for sec in self.sections:
            if sec.line_start <= line_num <= sec.line_end:
                return sec.key
        return self.sections[-1].key if self.sections else "DOCUMENT"

    def cite_match(self, start: int, end: int) -> CitedSpan:
        """Construct a verified CitedSpan for character slice [start:end]."""
        quote = self.document_text[start:end]
        line_start = self.char_to_line(start)
        line_end = self.char_to_line(max(start, end - 1))
        section = self.section_for_line(line_start)
        return CitedSpan(
            section=section,
            line_start=line_start,
            line_end=line_end,
            char_start=start,
            char_end=end,
            quote=quote,
            verified=True,
        )

    def cite_quote(self, quote: str, preferred_section: str | None = None) -> CitedSpan | None:
        """Locate an exact quote string in the document and return its verified span."""
        needle = quote.strip()
        if not needle:
            return None

        if preferred_section:
            for sec in self.sections:
                if sec.key == preferred_section:
                    sec_start = self._line_starts[sec.line_start - 1]
                    pos = self.document_text.find(needle, sec_start, sec_start + len(sec.text))
                    if pos != -1:
                        return self.cite_match(pos, pos + len(needle))

        pos = self.document_text.find(needle)
        if pos != -1:
            return self.cite_match(pos, pos + len(needle))

        # Case-insensitive fallback if spacing is intact
        match = re.search(re.escape(needle), self.document_text, re.IGNORECASE)
        if match:
            return self.cite_match(match.start(), match.end())
        return None


def verify_span(document_text: str, span: CitedSpan) -> bool:
    """Return True iff the span coordinates match the exact quote substring."""
    if span.char_start < 0 or span.char_end > len(document_text):
        return False
    if span.char_start >= span.char_end:
        return False
    return document_text[span.char_start : span.char_end] == span.quote
