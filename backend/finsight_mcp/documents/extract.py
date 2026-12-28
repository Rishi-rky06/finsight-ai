"""All PDF access lives here, so the library can be swapped in one place."""

import re
import threading
from typing import Any

import pymupdf

EMPTY_PAGE_CHARS = 40
MAX_PAGES = 900
_lock = threading.Lock()  # PyMuPDF is not thread-safe
_NUMBER = re.compile(r"^\(?-?\d{1,3}(?:,\d{2,3})*(?:\.\d+)?\)?$|^\(?\d+(?:\.\d+)?\)?$")
_DASHES = {"-", "–", "—", "-*"}


def is_number(token: str) -> bool:
    return token in _DASHES or bool(_NUMBER.match(token))


def trailing_numbers(row: str) -> list[str]:
    tokens = row.split()
    out: list[str] = []
    while tokens and is_number(tokens[-1]):
        out.insert(0, tokens.pop())
    return out


def extract_pdf(data: bytes) -> dict[str, Any]:
    """Text and visual rows per page, with PDF page number, printed page number and section."""
    if not data.startswith(b"%PDF-"):
        raise ValueError("The file is not a PDF")
    with _lock:
        try:
            pdf = pymupdf.open(stream=data, filetype="pdf")
        except Exception as e:
            raise ValueError(f"The PDF cannot be opened: {type(e).__name__}") from e
        with pdf:
            if pdf.needs_pass or len(pdf) > MAX_PAGES:
                raise ValueError("The PDF is encrypted or too long")
            outline = [(page, title.strip()) for _, title, page in pdf.get_toc()]
            pages: list[dict[str, Any]] = []
            for n in range(1, len(pdf) + 1):
                page: Any = pdf[n - 1]
                blocks = page.get_text("dict", flags=pymupdf.TEXT_PRESERVE_WHITESPACE)["blocks"]
                rows = _rows(blocks)
                pages.append({"n": n, "rows": rows, "printed": _printed_page(rows),
                              "text": _block_text(blocks), "section": _section(n, rows, outline)})
    return {"pages": pages, "unreadable": [p["n"] for p in pages if sum(map(len, p["rows"])) < EMPTY_PAGE_CHARS]}


def _rows(blocks: list[dict[str, Any]]) -> list[str]:
    """Text grouped by baseline, which keeps labels and figures on one line.

    Baselines are used instead of boxes because a substitute glyph can have a taller box than its
    neighbours. Sideways margin text comes first: some reports print the statement title there.
    """
    margin: list[str] = []
    placed: list[tuple[float, float, str]] = []  # baseline, left edge, text
    for block in blocks:
        for line in block.get("lines", []):
            text = join_split_figure(" ".join("".join(s["text"] for s in line["spans"]).split()))
            if not text:
                continue
            if abs(line["dir"][0] - 1) > 0.01:
                if len(text) > 15:
                    margin.append(text)
            else:
                placed.append((line["spans"][0]["origin"][1], line["bbox"][0], text))
    return margin + _join_lines(placed)


def _join_lines(placed: list[tuple[float, float, str]]) -> list[str]:
    rows: list[tuple[float, list[tuple[float, str]]]] = []
    for baseline, left, text in sorted(placed):
        if rows and abs(rows[-1][0] - baseline) < 3:
            rows[-1][1].append((left, text))
        else:
            rows.append((baseline, [(left, text)]))
    return [" ".join(t for _, t in sorted(parts)) for _, parts in rows]


def _block_text(blocks: list[dict[str, Any]]) -> str:
    """Natural reading order, block by block, so columns stay apart. Lines are joined only inside a block."""
    out: list[str] = []
    for block in blocks:
        placed = [(line["spans"][0]["origin"][1], line["bbox"][0], " ".join("".join(s["text"] for s in line["spans"]).split()))
                  for line in block.get("lines", []) if line["spans"]]
        out += _join_lines([p for p in placed if p[2]])
    return "\n".join(out)


def join_split_figure(text: str) -> str:
    """`1, 35, 7 05` is how some fonts come out for 1,35,705. Only a well-formed figure is joined."""
    if ", " in text:
        joined = text.replace(" ", "")
        if re.fullmatch(r"\(?\d{1,3}(,\d{2,3})*,\d{3}\)?", joined):
            return joined
    return text


def _printed_page(rows: list[str]) -> str | None:
    for row in [*rows[-2:], *rows[:2]]:
        m = re.search(r"^(\d{1,3})$|annual report.*\D(\d{1,3})$|^(\d{1,3})\s.*annual report", row.strip(), re.I)
        if m:
            return next(g for g in m.groups() if g)
    return None


def _section(n: int, rows: list[str], outline: list[tuple[int, str]]) -> str | None:
    before = [title for page, title in outline if page <= n]
    if before:
        return before[-1][:120]
    return next((r.strip()[:120] for r in rows[:4] if len(r) > 8 and not trailing_numbers(r)), None)


def readable_text(page: dict[str, Any]) -> str:
    """Blocks keep columns apart. Whole-page rows are used only where blocks would tear a table's labels from its figures."""
    def table_rows(rows: list[str]) -> int:
        return sum(len(trailing_numbers(r)) >= 2 and not is_number(r.split()[0]) for r in rows)
    in_rows, in_blocks = table_rows(page["rows"]), table_rows(page["text"].splitlines())
    return page["text"] if page["text"] and in_blocks >= 0.8 * in_rows else "\n".join(page["rows"])
