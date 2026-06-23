#!/usr/bin/env python3
"""
Reading Log — tiny stdlib HTTP server.

- Serves index.html at /
- /api/papers       -> list of {slug, ...frontmatter} for every .md in papers/
- /api/paper/<slug> -> {frontmatter, body} for one paper

Usage:
    python3 server.py            # default port 8000
    python3 server.py --port 8765
"""

import argparse
import datetime as _dt
import json
import logging
import re
import socket
import sys
import threading
import time
import traceback
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
import webbrowser
import xml.etree.ElementTree as ET
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote

# Quiet pypdf's "Ignoring wrong pointing object" / "Multiple definitions in dictionary"
# style warnings — they're informational, not errors, and just clutter the terminal.
logging.getLogger("pypdf").setLevel(logging.ERROR)
logging.getLogger("pypdf._reader").setLevel(logging.ERROR)
logging.getLogger("pypdf.generic._data_structures").setLevel(logging.ERROR)

ROOT = Path(__file__).parent.resolve()
PAPERS_DIR = ROOT / "papers"


# ---- Minimal YAML frontmatter parser ----------------------------------------
# Handles the subset the template uses: scalars, lists (- item), simple strings.
# Avoids a PyYAML dependency so the server runs on a bare Python install.

FRONTMATTER_RE = re.compile(r"^---\s*\n(.*?)\n---\s*\n(.*)$", re.DOTALL)


def _coerce(value: str):
    v = value.strip()
    if v == "" or v.lower() in ("null", "~"):
        return None
    if v == "[]":
        return []
    if v == "{}":
        return {}
    if v.lower() == "true":
        return True
    if v.lower() == "false":
        return False
    # strip wrapping quotes
    if (v.startswith('"') and v.endswith('"')) or (v.startswith("'") and v.endswith("'")):
        return v[1:-1]
    # int
    try:
        return int(v)
    except ValueError:
        pass
    # float
    try:
        return float(v)
    except ValueError:
        pass
    return v


def parse_frontmatter(text: str):
    """Return (frontmatter_dict, body_str). If no frontmatter, fm is empty."""
    m = FRONTMATTER_RE.match(text)
    if not m:
        return {}, text
    raw_fm, body = m.group(1), m.group(2)

    fm: dict = {}
    current_key = None
    current_list = None

    for raw_line in raw_fm.splitlines():
        line = raw_line.rstrip()
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        # list item under the most recent key
        if line.lstrip().startswith("- ") and current_list is not None:
            current_list.append(_coerce(line.lstrip()[2:]))
            continue
        # key: value  OR  key:
        if ":" in line:
            key, _, value = line.partition(":")
            key = key.strip()
            value = value.strip()
            if value == "":
                # start a list (we'll detect when next line is "- ...")
                current_list = []
                fm[key] = current_list
                current_key = key
            else:
                fm[key] = _coerce(value)
                current_list = None
                current_key = key

    # Drop empty lists if no items collected (e.g. trailing key:)
    return fm, body


def slug_for(path: Path) -> str:
    return path.stem


def load_all_papers():
    """Return list of dicts for the sidebar, sorted by date_read desc by default."""
    papers = []
    if not PAPERS_DIR.exists():
        return papers
    for p in sorted(PAPERS_DIR.glob("*.md")):
        if p.name.startswith("_"):  # treat _template.md etc. as hidden
            continue
        try:
            text = p.read_text(encoding="utf-8")
        except Exception:
            continue
        fm, _body = parse_frontmatter(text)
        slug = slug_for(p)
        entry = {
            "slug": slug,
            "title": fm.get("title") or p.stem,
            "authors": fm.get("authors") or [],
            "year": fm.get("year"),
            "venue": fm.get("venue"),
            "tags": fm.get("tags") or [],
            "status": fm.get("status") or "to-read",
            "rating": fm.get("rating") or 0,
            "date_added": fm.get("date_added"),
            "date_read": fm.get("date_read"),
            "url": fm.get("url"),
            "doi": fm.get("doi"),
            "has_pdf": pdf_path_for(slug).exists(),
        }
        papers.append(entry)
    return papers


def load_paper(slug: str):
    path = PAPERS_DIR / f"{slug}.md"
    if not path.exists() or not path.is_file():
        return None
    text = path.read_text(encoding="utf-8")
    fm, body = parse_frontmatter(text)
    return {"frontmatter": fm, "body": body, "has_pdf": pdf_path_for(slug).exists()}


# ---- Create paper -----------------------------------------------------------

def slugify(value: str) -> str:
    """Make a filesystem-safe, URL-safe slug from a title."""
    value = unicodedata.normalize("NFKD", value)
    value = value.encode("ascii", "ignore").decode("ascii")
    value = value.lower().strip()
    value = re.sub(r"[^a-z0-9]+", "-", value)
    value = re.sub(r"-+", "-", value).strip("-")
    return value or "paper"


def _yaml_escape(s: str) -> str:
    """Quote a YAML scalar so colons / # / quotes / leading specials don't break parsing."""
    s = str(s)
    if s == "":
        return '""'
    needs_quote = (
        any(c in s for c in ':#"\n') or
        s[0] in "-?:,[]{}#&*!|>%@`'\"" or
        s.lower() in ("true", "false", "null", "~", "yes", "no")
    )
    if needs_quote:
        # use double quotes; escape backslashes and double-quotes
        escaped = s.replace("\\", "\\\\").replace('"', '\\"')
        return f'"{escaped}"'
    return s


def build_markdown(data: dict, body_override: str = None, date_added_override: str = None) -> str:
    """Turn a JSON dict from the form into a markdown file with frontmatter.

    If body_override is provided, use it verbatim as the body (for edits where
    we want to preserve any hand-written markdown the user added).
    Otherwise, build a simple body from summary + notes (for new papers).

    If date_added_override is provided, use it instead of today's date.
    """
    title    = (data.get("title") or "Untitled").strip()
    authors  = [a.strip() for a in (data.get("authors") or []) if a and a.strip()]
    tags     = [t.strip() for t in (data.get("tags") or []) if t and t.strip()]
    year     = data.get("year") or ""
    venue    = (data.get("venue") or "").strip()
    doi      = (data.get("doi") or "").strip()
    url      = (data.get("url") or "").strip()
    status   = (data.get("status") or "to-read").strip()
    rating   = data.get("rating") or 0
    today    = _dt.date.today().isoformat()
    date_added = (date_added_override or today)
    date_read = (data.get("date_read") or "").strip()
    if status in ("read", "deep-read") and not date_read:
        date_read = today

    lines = ["---", f"title: {_yaml_escape(title)}"]
    if authors:
        lines.append("authors:")
        for a in authors:
            lines.append(f"  - {_yaml_escape(a)}")
    else:
        lines.append("authors: []")
    if year != "":
        lines.append(f"year: {year}")
    lines.append(f"venue: {_yaml_escape(venue)}")
    lines.append(f"doi: {_yaml_escape(doi)}")
    lines.append(f"url: {_yaml_escape(url)}")
    lines.append("pdf: \"\"")
    if tags:
        lines.append("tags:")
        for t in tags:
            lines.append(f"  - {_yaml_escape(t)}")
    else:
        lines.append("tags: []")
    lines.append(f"status: {status}")
    lines.append(f"rating: {int(rating) if str(rating).strip() else 0}")
    lines.append(f"date_added: {date_added}")
    lines.append(f"date_read: {date_read}")
    lines.append("---")
    lines.append("")

    if body_override is not None:
        # Preserve the user's full markdown body, but make sure it ends with one newline.
        body = body_override.rstrip() + "\n"
        lines.append(body)
    else:
        summary = (data.get("summary") or "").strip()
        notes   = (data.get("notes") or "").strip()
        lines.append(f"# {title}")
        lines.append("")
        if summary:
            lines.append("## TL;DR")
            lines.append(summary)
            lines.append("")
        if notes:
            lines.append("## Notes")
            lines.append(notes)
            lines.append("")
    return "\n".join(lines)


def create_paper(data: dict):
    """Write a new paper file. Returns ({slug, path} | {error}, status_code)."""
    title = (data.get("title") or "").strip()
    if not title:
        return {"error": "title is required"}, 400

    year = data.get("year")
    slug_base = slugify(title)
    if year and str(year).strip().isdigit():
        slug_base = f"{year}-{slug_base}"

    slug = slug_base
    n = 2
    while (PAPERS_DIR / f"{slug}.md").exists():
        slug = f"{slug_base}-{n}"
        n += 1

    path = PAPERS_DIR / f"{slug}.md"
    path.write_text(build_markdown(data), encoding="utf-8")
    return {"slug": slug, "path": str(path)}, 201


def update_paper(slug: str, data: dict):
    """Overwrite an existing paper file. Preserves original date_added.

    Accepts the same fields as create_paper. If `body` is provided in `data`,
    it replaces the entire markdown body; otherwise, falls back to
    summary + notes (rare for edits, but supported).
    """
    title = (data.get("title") or "").strip()
    if not title:
        return {"error": "title is required"}, 400

    path = PAPERS_DIR / f"{slug}.md"
    if not path.exists() or not path.is_file():
        return {"error": "paper not found"}, 404

    # Read the original to preserve date_added
    existing_fm, _existing_body = parse_frontmatter(path.read_text(encoding="utf-8"))
    original_date_added = existing_fm.get("date_added")

    body_override = data.get("body")
    md = build_markdown(
        data,
        body_override=body_override if isinstance(body_override, str) else None,
        date_added_override=original_date_added,
    )
    path.write_text(md, encoding="utf-8")
    return {"slug": slug, "path": str(path)}, 200


# ---- Delete paper -----------------------------------------------------------

def delete_paper(slug: str):
    """Remove a paper's markdown file. Returns ({deleted: slug} | {error}, status)."""
    path = PAPERS_DIR / f"{slug}.md"
    if not path.exists() or not path.is_file():
        return {"error": "paper not found"}, 404
    try:
        path.unlink()
    except OSError as e:
        return {"error": f"could not delete: {e}"}, 500
    return {"deleted": slug}, 200


# ---- Metadata fetcher (arXiv + Crossref) -----------------------------------

_ARXIV_RE = re.compile(
    r"(?:arxiv\.org/(?:abs|pdf)/|^|/)((?:\d{4}\.\d{4,5}|[a-z\-]+(?:\.[A-Z]{2})?/\d{7}))(?:v\d+)?",
    re.IGNORECASE,
)
_DOI_RE = re.compile(r"\b(10\.\d{4,9}/[-._;()/:A-Z0-9]+)", re.IGNORECASE)


def _http_get(url: str, timeout: float = 10.0) -> bytes:
    """Plain GET with a User-Agent so APIs don't reject us."""
    req = urllib.request.Request(url, headers={
        "User-Agent": "reading-log/1.0 (personal use)",
        "Accept": "application/json, application/xml, */*",
    })
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def _classify_input(s: str) -> tuple:
    """Detect what the user pasted. Returns (kind, value) or (None, None)."""
    s = s.strip()
    if not s:
        return None, None
    # Try arXiv first (the URL pattern is very specific)
    m = _ARXIV_RE.search(s)
    if m:
        return "arxiv", m.group(1)
    # Then DOI (anywhere in the string, e.g. "doi.org/10.x/y" or "10.x/y")
    m = _DOI_RE.search(s)
    if m:
        return "doi", m.group(1)
    return None, None


def fetch_arxiv(arxiv_id: str) -> dict:
    """Hit the arXiv API and parse the Atom XML response."""
    url = f"http://export.arxiv.org/api/query?id_list={urllib.parse.quote(arxiv_id)}"
    raw = _http_get(url)
    root = ET.fromstring(raw)
    ns = {"a": "http://www.w3.org/2005/Atom", "ax": "http://arxiv.org/schemas/atom"}
    entry = root.find("a:entry", ns)
    if entry is None:
        raise ValueError("arXiv returned no entries for that ID")
    # arxiv sometimes returns a single "error" entry with the title "Error"
    title_el = entry.find("a:title", ns)
    title = (title_el.text or "").strip().replace("\n", " ").replace("  ", " ") if title_el is not None else ""
    if title.lower() == "error":
        raise ValueError("arXiv could not find that ID")
    authors = [
        (a.find("a:name", ns).text or "").strip()
        for a in entry.findall("a:author", ns)
        if a.find("a:name", ns) is not None
    ]
    published = entry.find("a:published", ns)
    year = int(published.text[:4]) if published is not None and published.text else None
    # arxiv DOI (sometimes set if published in a journal)
    doi_el = entry.find("ax:doi", ns)
    doi = (doi_el.text or "").strip() if doi_el is not None else ""
    journal_el = entry.find("ax:journal_ref", ns)
    venue = (journal_el.text or "").strip() if journal_el is not None else "arXiv"
    abs_url = f"https://arxiv.org/abs/{arxiv_id}"
    summary_el = entry.find("a:summary", ns)
    abstract = (summary_el.text or "").strip().replace("\n", " ") if summary_el is not None else ""
    return {
        "title":   title,
        "authors": authors,
        "year":    year,
        "venue":   venue,
        "doi":     doi,
        "url":     abs_url,
        "summary": abstract[:280] + ("…" if len(abstract) > 280 else ""),
        "source":  "arxiv",
    }


def fetch_crossref(doi: str) -> dict:
    """Hit Crossref's JSON API. Covers most journal/conference papers with a DOI."""
    url = f"https://api.crossref.org/works/{urllib.parse.quote(doi, safe='/')}"
    raw = _http_get(url)
    data = json.loads(raw)
    work = data.get("message", {})
    title = (work.get("title") or [""])[0]
    authors = []
    for a in work.get("author", []):
        name = " ".join(p for p in [a.get("given", ""), a.get("family", "")] if p).strip()
        if name:
            authors.append(name)
    issued = work.get("issued", {}).get("date-parts", [[None]])
    year = issued[0][0] if issued and issued[0] else None
    venue = (work.get("container-title") or [""])[0]
    abstract = work.get("abstract", "")
    # Crossref abstracts are wrapped in JATS-XML tags — strip them rough-and-ready.
    abstract = re.sub(r"<[^>]+>", "", abstract).strip()
    landing = work.get("URL") or (f"https://doi.org/{doi}")
    return {
        "title":   title,
        "authors": authors,
        "year":    year,
        "venue":   venue,
        "doi":     doi,
        "url":     landing,
        "summary": abstract[:280] + ("…" if len(abstract) > 280 else ""),
        "source":  "crossref",
    }


def fetch_metadata(query: str) -> tuple:
    """Dispatch to the right fetcher based on what the user pasted."""
    kind, value = _classify_input(query)
    if kind is None:
        return {"error": "Could not recognize the URL or ID. "
                         "Try a full arXiv link (https://arxiv.org/abs/2203.15556) "
                         "or a DOI (10.xxxx/xxxxx)."}, 400
    try:
        if kind == "arxiv":
            return fetch_arxiv(value), 200
        if kind == "doi":
            return fetch_crossref(value), 200
    except urllib.error.URLError as e:
        return {"error": f"Could not reach the metadata service ({e.reason}). "
                         "Check your internet connection."}, 502
    except (ET.ParseError, ValueError, json.JSONDecodeError) as e:
        return {"error": f"Could not parse the response from the metadata service: {e}"}, 502
    except Exception as e:
        return {"error": f"Unexpected error fetching metadata: {type(e).__name__}: {e}"}, 500
    return {"error": "unsupported source"}, 400


# ---- AI summarize (local Ollama) -------------------------------------------

OLLAMA_URL = "http://127.0.0.1:11434/api/generate"
DEFAULT_MODEL = "llama3.2:3b"

SUMMARIZE_PROMPT = (
    "Summarize the following academic paper text in ONE plain-English sentence "
    "(no more than 30 words). State the main finding or argument directly. "
    "Do NOT begin with 'This paper' or 'The authors'. Do not use jargon unless "
    "necessary. Return only the sentence, nothing else.\n\n"
    "PAPER TEXT:\n{text}"
)

DEEP_SUMMARY_PROMPT = (
    "Summarize the following academic paper in roughly {target_words} words "
    "(give or take 30). Cover, in order: what problem it tackles, the approach "
    "used, the main results, and why those results matter. Use plain English, "
    "short sentences, no jargon unless it's central. Do NOT begin with "
    "'This paper' or 'The authors'. Do not use markdown headers. Return only "
    "the summary text — no preamble.\n\n"
    "PAPER TEXT:\n{text}"
)


def summarize_with_ollama(text: str, model: str = None) -> tuple:
    """Call a local Ollama server. Returns ({summary} | {error}, status_code)."""
    text = (text or "").strip()
    if not text:
        return {"error": "no text to summarize"}, 400
    # Be reasonable about prompt length
    if len(text) > 8000:
        text = text[:8000]

    payload = {
        "model": model or DEFAULT_MODEL,
        "prompt": SUMMARIZE_PROMPT.format(text=text),
        "stream": False,
        "options": {"temperature": 0.2, "num_predict": 120},
    }
    body = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        OLLAMA_URL,
        data=body,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            data = json.loads(r.read())
    except urllib.error.URLError as e:
        # Most common case: Ollama isn't installed or isn't running.
        reason = getattr(e, "reason", e)
        return {
            "error": (
                "Could not reach Ollama on localhost:11434. "
                "Install it from https://ollama.com and run it, "
                f"then pull a model with: ollama pull {DEFAULT_MODEL}"
            ),
            "detail": str(reason),
        }, 503
    except Exception as e:
        return {"error": f"Unexpected Ollama error: {type(e).__name__}: {e}"}, 500

    summary = (data.get("response") or "").strip()
    if not summary:
        return {"error": "Ollama returned an empty response"}, 502
    # Clean up: take only the first non-empty line, strip trailing quotes/spaces
    first_line = summary.splitlines()[0].strip().strip('"').strip()
    return {"summary": first_line, "model": payload["model"]}, 200


# ---- PDF storage + extraction ----------------------------------------------

MAX_PDF_BYTES = 100 * 1024 * 1024  # 100 MB upload cap


def pdf_path_for(slug: str) -> Path:
    return PAPERS_DIR / f"{slug}.pdf"


def txt_path_for(slug: str) -> Path:
    """Where we cache the PDF-extracted text for inspection / reuse."""
    return PAPERS_DIR / f"{slug}.txt"


def save_pdf(slug: str, data: bytes) -> tuple:
    if not data:
        return {"error": "no data"}, 400
    if len(data) > MAX_PDF_BYTES:
        return {"error": f"file too large (>{MAX_PDF_BYTES // (1024*1024)} MB)"}, 413
    if not data[:5] == b"%PDF-":
        return {"error": "not a PDF (missing %PDF- header)"}, 400
    md_path = PAPERS_DIR / f"{slug}.md"
    if not md_path.exists():
        return {"error": "paper not found"}, 404
    path = pdf_path_for(slug)
    path.write_bytes(data)
    # Invalidate the cached .txt so we re-extract from the new PDF on next summary.
    delete_txt_cache(slug)
    return {"slug": slug, "size": len(data)}, 200


def delete_pdf(slug: str) -> tuple:
    path = pdf_path_for(slug)
    if not path.exists():
        return {"error": "no pdf attached"}, 404
    try:
        path.unlink()
    except OSError as e:
        return {"error": f"could not delete: {e}"}, 500
    delete_txt_cache(slug)
    return {"deleted": slug}, 200


def extract_pdf_text(slug: str, use_cache: bool = True) -> tuple:
    """
    Extract text from a paper's PDF and cache it to <slug>.txt.
    Returns (text, error_dict_or_None). Requires the pypdf package.

    If use_cache=True and a <slug>.txt newer than the .pdf exists, we read
    the .txt directly (instant, and shows the user exactly what the LLM sees).
    """
    pdf = pdf_path_for(slug)
    if not pdf.exists():
        return "", {"error": "no pdf attached", "status": 404}

    txt = txt_path_for(slug)
    if use_cache and txt.exists() and txt.stat().st_mtime >= pdf.stat().st_mtime:
        try:
            cached = txt.read_text(encoding="utf-8")
            if cached.strip():
                return cached, None
        except Exception:
            pass  # fall through and re-extract

    try:
        from pypdf import PdfReader  # lazy import so the server still runs without it
    except ImportError:
        return "", {
            "error": ("pypdf is not installed. Run:  pip3 install pypdf  "
                      "(or:  pip3 install --break-system-packages pypdf  on newer macOS)"),
            "status": 503,
        }
    try:
        reader = PdfReader(str(pdf))
        pages = []
        for i, p in enumerate(reader.pages, start=1):
            try:
                page_text = p.extract_text() or ""
            except Exception:
                page_text = ""
            # Annotate page boundaries so you can find your way around the .txt later
            if page_text.strip():
                pages.append(f"=== page {i} ===\n{page_text.strip()}")
        text = "\n\n".join(pages).strip()
        if not text:
            return "", {"error": "Could not extract any text from the PDF — it may be scanned images. Try OCR.", "status": 422}
        # Cache to disk for transparency / reuse
        try:
            txt.write_text(text, encoding="utf-8")
        except Exception:
            pass  # caching is best-effort; not fatal
        return text, None
    except Exception as e:
        return "", {"error": f"PDF parse error: {type(e).__name__}: {e}", "status": 500}


def delete_txt_cache(slug: str):
    """Remove the cached .txt — used when the PDF changes or is deleted."""
    t = txt_path_for(slug)
    if t.exists():
        try:
            t.unlink()
        except OSError:
            pass


# Section names worth keeping for a deep summary. Order roughly matches what
# carries the most signal: what the paper IS, what it FOUND, what it MEANS.
HIGH_SIGNAL_SECTIONS = [
    "abstract",
    "introduction",
    "background",
    "results",
    "findings",
    "discussion",
    "conclusion",
    "conclusions",
    "summary",
    "concluding remarks",
]

# Match a heading line like:
#   "Abstract"
#   "1. Introduction"
#   "1 Introduction"
#   "I. INTRODUCTION"
#   "=== page 3 ===" (our own page markers — ignore them as headings)
_HEADING_RE = re.compile(
    r"^\s*"
    r"(?:[\divxlcm]+[\.\)]?\s+|\d+\.\d+\s+)?"   # optional numbering
    r"([A-Z][A-Za-z][A-Za-z\s\-:&]{2,60})\s*$"
)


def extract_key_sections(text: str, max_chars: int = 10000) -> tuple:
    """
    Pull just the high-signal sections of a paper (abstract, intro, discussion,
    conclusion) instead of the whole document. Massively reduces tokens sent to
    the LLM while keeping the parts that actually matter for a summary.

    Falls back to head+tail of the text if no clear section headings are found.
    Returns (extracted_text, [section_names_used]).
    """
    if not text:
        return "", []

    lines = text.splitlines()
    # First pass: find ALL plausible section headings (whitelisted or not),
    # because we need them as boundaries — otherwise a "1. Introduction"
    # section runs all the way to "4. Results" and swallows Methods + Related Work.
    all_headings = []  # list of (line_index, key_or_None)
    for i, raw in enumerate(lines):
        line = raw.strip()
        if line.startswith("=== page "):
            continue
        if not (2 < len(line) < 80):
            continue
        m = _HEADING_RE.match(line)
        if not m:
            continue
        name = m.group(1).strip().lower().rstrip(":").strip()
        # Identify which whitelisted section this matches (if any)
        matched_key = None
        for key in HIGH_SIGNAL_SECTIONS:
            if name == key or name.startswith(key + " ") or name.startswith(key + ":"):
                matched_key = key
                break
        all_headings.append((i, matched_key))

    # If we found no whitelisted headings at all, fall back to head + tail.
    if not any(k for _, k in all_headings):
        head_n = int(max_chars * 0.65)
        tail_n = max_chars - head_n
        if len(text) <= max_chars:
            return text, ["full-text (short paper)"]
        head = text[:head_n]
        tail = text[-tail_n:]
        return head + "\n\n[...middle of paper omitted...]\n\n" + tail, \
               ["head+tail (no section headings found)"]

    # Add a sentinel so the last heading still has an end-line
    all_headings.append((len(lines), None))

    # For each whitelisted heading, the section ENDS at the very next heading
    # (whitelisted or not). That keeps Methods, Related Work, References out.
    sections_text = {}
    for idx in range(len(all_headings) - 1):
        line_no, key = all_headings[idx]
        end_line, _ = all_headings[idx + 1]
        if not key:
            continue
        body = "\n".join(lines[line_no:end_line]).strip()
        if key not in sections_text:  # keep first occurrence
            sections_text[key] = body

    # Preserve the priority order
    keepers = []
    found = []
    for key in HIGH_SIGNAL_SECTIONS:
        if key in sections_text:
            keepers.append(sections_text[key])
            found.append(key)

    result = "\n\n".join(keepers)
    if len(result) > max_chars:
        # Prefer to keep the start (abstract+intro) over the end if cutting
        result = result[:max_chars] + "\n[...truncated...]"
    return result, found


def _call_ollama_for_summary(text: str, target_words: int, model: str) -> tuple:
    """Synchronously call Ollama. Returns (summary_str, error_str)."""
    # Rough estimate: ~4 chars per token. Keep context window snug so we don't
    # ask Ollama to allocate gigabytes of RAM for KV cache we won't use.
    approx_tokens = max(2048, len(text) // 3 + 1000)
    payload = {
        "model": model or DEFAULT_MODEL,
        "prompt": DEEP_SUMMARY_PROMPT.format(text=text, target_words=target_words),
        "stream": False,
        "options": {
            "temperature": 0.3,
            "num_predict": max(400, target_words * 4),
            "num_ctx": approx_tokens,
        },
    }
    body = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        OLLAMA_URL, data=body,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=600) as r:
            data = json.loads(r.read())
    except urllib.error.URLError as e:
        reason = getattr(e, "reason", e)
        return None, f"Could not reach Ollama on localhost:11434 ({reason}). Make sure it's running."
    except Exception as e:
        return None, f"Unexpected Ollama error: {type(e).__name__}: {e}"
    s = (data.get("response") or "").strip()
    if not s:
        return None, "Ollama returned an empty response"
    return s, None


def _insert_deep_summary_into_file(slug: str, summary: str,
                                    original_chars: int, used_chars: int,
                                    sections_used: list) -> tuple:
    """
    Re-read the markdown file fresh (in case the user edited it while summary ran),
    insert/replace the "## Deep summary (AI)" section, and save via update_paper
    (which preserves date_added).
    """
    md_path = PAPERS_DIR / f"{slug}.md"
    if not md_path.exists():
        return False, "paper file disappeared while summarizing"
    text = md_path.read_text(encoding="utf-8")
    fm, body = parse_frontmatter(text)

    sec_label = ", ".join(sections_used) if sections_used else "full text"
    pct = (used_chars / original_chars * 100) if original_chars else 100
    source_note = (
        f"*Generated from sections: **{sec_label}**. "
        f"Used {used_chars/1000:.1f}k of {original_chars/1000:.1f}k chars "
        f"({pct:.0f}% of paper).*"
    )
    new_section = f"## Deep summary (AI)\n{source_note}\n\n{summary}\n\n"

    # Strip an existing deep-summary section if present
    body = re.sub(
        r"^## Deep summary \(AI\)\s*\n[\s\S]*?(?=\n##|\n#|$)",
        "", body, flags=re.MULTILINE,
    ).lstrip()

    # Insert after the first H1 if present, otherwise at the top
    h1 = re.match(r"^# .*\n", body)
    if h1:
        idx = h1.end()
        new_body = body[:idx] + "\n" + new_section + body[idx:].lstrip()
    else:
        new_body = new_section + body

    data = {
        "title":   fm.get("title", ""),
        "year":    fm.get("year"),
        "venue":   fm.get("venue", "") or "",
        "authors": fm.get("authors") or [],
        "url":     fm.get("url", "") or "",
        "doi":     fm.get("doi", "") or "",
        "tags":    fm.get("tags") or [],
        "status":  fm.get("status", "to-read") or "to-read",
        "rating":  fm.get("rating", 0) or 0,
        "body":    new_body,
    }
    result, status = update_paper(slug, data)
    if status >= 300:
        return False, str(result.get("error", "save failed"))
    return True, None


# ---- Background job tracking for deep summaries ----------------------------

_summary_jobs = {}      # slug -> {"status": ..., "started": ts, "ended": ts|None, "error": str|None, "model": str|None}
_summary_lock = threading.Lock()


def _run_deep_summary_job(slug: str, target_words: int, model: str):
    """Daemon-thread worker. Runs entirely on the server; client may disconnect."""
    try:
        full_text, err = extract_pdf_text(slug)
        if err:
            with _summary_lock:
                _summary_jobs[slug] = {"status": "error", "error": err["error"],
                                       "ended": time.time(), "model": model}
            return

        original_chars = len(full_text)
        # SECTION-AWARE extraction: keep only the high-signal sections (abstract,
        # intro, results, discussion, conclusion). For a typical 20-page paper this
        # drops ~30k tokens of input down to ~2-3k, while keeping the parts that
        # actually matter for a summary.
        condensed, sections_used = extract_key_sections(full_text, max_chars=10000)
        used_chars = len(condensed)

        summary, oerr = _call_ollama_for_summary(condensed, target_words, model)
        if oerr:
            with _summary_lock:
                _summary_jobs[slug] = {"status": "error", "error": oerr,
                                       "ended": time.time(), "model": model}
            return

        ok, save_err = _insert_deep_summary_into_file(
            slug, summary,
            original_chars=original_chars,
            used_chars=used_chars,
            sections_used=sections_used,
        )
        if not ok:
            with _summary_lock:
                _summary_jobs[slug] = {"status": "error", "error": save_err,
                                       "ended": time.time(), "model": model}
            return

        with _summary_lock:
            _summary_jobs[slug] = {"status": "done", "ended": time.time(),
                                   "model": model, "error": None}
    except Exception as e:
        traceback.print_exc(file=sys.stderr)
        with _summary_lock:
            _summary_jobs[slug] = {"status": "error",
                                   "error": f"{type(e).__name__}: {e}",
                                   "ended": time.time(), "model": model}


def start_deep_summary_job(slug: str, target_words: int = 150,
                            model: str = None) -> tuple:
    """Kick off a background summary job. Returns immediately."""
    if not slug:
        return {"error": "missing slug"}, 400
    if not (PAPERS_DIR / f"{slug}.md").exists():
        return {"error": "paper not found"}, 404
    if not pdf_path_for(slug).exists():
        return {"error": "no pdf attached"}, 400

    with _summary_lock:
        existing = _summary_jobs.get(slug)
        if existing and existing.get("status") == "running":
            return {"status": "running",
                    "started": existing.get("started"),
                    "message": "already summarizing this paper"}, 200
        _summary_jobs[slug] = {"status": "running", "started": time.time(),
                               "ended": None, "model": model, "error": None}

    t = threading.Thread(target=_run_deep_summary_job,
                         args=(slug, target_words, model), daemon=True)
    t.start()
    return {"status": "started", "started": time.time()}, 202


def get_deep_summary_status(slug: str) -> tuple:
    """Return the current job status for a slug, if any."""
    with _summary_lock:
        job = _summary_jobs.get(slug)
    if not job:
        return {"status": "idle"}, 200
    return {**job, "slug": slug}, 200


# ---- BibTeX export ----------------------------------------------------------

# Keywords that suggest the venue is a conference vs a journal vs arXiv.
_CONF_HINTS = {
    "conf", "conference", "proceedings", "workshop", "symposium",
    "neurips", "nips", "icml", "iclr", "cvpr", "iccv", "eccv", "wacv",
    "acl", "emnlp", "naacl", "aaai", "ijcai", "kdd", "icra", "iros",
    "sigir", "sigmod", "vldb", "www", "chi", "uist", "stoc", "focs",
    "asplos", "sosp", "osdi", "isca", "micro", "hpca", "ieee", "acm",
}
_PREPRINT_HINTS = {"arxiv", "preprint", "biorxiv", "medrxiv", "ssrn"}


def _bib_escape(s: str) -> str:
    """Minimal BibTeX special-char escaping."""
    if not s:
        return ""
    s = str(s).replace("\\", "\\\\")
    # We can't escape outer { } because we use them as delimiters,
    # but we do need to escape inner ones.
    s = s.replace("{", "\\{").replace("}", "\\}")
    return s


def _last_name(author: str) -> str:
    """Pull a likely last name from 'First Middle Last' or 'Last, First'."""
    author = (author or "").strip()
    if "," in author:
        return author.split(",", 1)[0].strip()
    parts = author.split()
    return parts[-1] if parts else author


def _citekey(fm: dict) -> str:
    """Generate a stable citation key: lastname + year + firstmeaningfulword."""
    authors = fm.get("authors") or []
    last = _last_name(authors[0]) if authors else "anon"
    last = re.sub(r"[^A-Za-z]", "", last).lower() or "anon"
    year = str(fm.get("year") or "").strip()
    # First non-stopword from the title
    SKIP = {"the", "a", "an", "of", "on", "in", "and", "or", "for", "to", "with"}
    first_word = "paper"
    for w in (fm.get("title") or "").split():
        wc = re.sub(r"[^A-Za-z]", "", w).lower()
        if wc and wc not in SKIP:
            first_word = wc
            break
    return f"{last}{year}{first_word}" if year else f"{last}{first_word}"


def _entry_type(fm: dict) -> str:
    venue = (fm.get("venue") or "").lower()
    doi = (fm.get("doi") or "").lower()
    if not venue and not doi:
        return "misc"
    if any(h in venue for h in _PREPRINT_HINTS) or "arxiv" in doi:
        return "misc"
    if any(h in venue for h in _CONF_HINTS):
        return "inproceedings"
    return "article"


def paper_to_bibtex(fm: dict) -> str:
    """Render a frontmatter dict into a BibTeX entry."""
    entry_type = _entry_type(fm)
    key = _citekey(fm)
    fields = []  # list of (name, value_string)

    title = (fm.get("title") or "").strip()
    if title:
        # Wrap in extra braces so BibTeX preserves the original case
        fields.append(("title", "{" + _bib_escape(title) + "}"))

    authors = [a for a in (fm.get("authors") or []) if a and a.strip()]
    if authors:
        fields.append(("author", " and ".join(_bib_escape(a) for a in authors)))

    year = fm.get("year")
    if year:
        fields.append(("year", str(year)))

    venue = (fm.get("venue") or "").strip()
    if venue:
        if entry_type == "article":
            fields.append(("journal", _bib_escape(venue)))
        elif entry_type == "inproceedings":
            fields.append(("booktitle", _bib_escape(venue)))
        else:  # misc
            fields.append(("howpublished", _bib_escape(venue)))

    doi = (fm.get("doi") or "").strip()
    if doi:
        fields.append(("doi", _bib_escape(doi)))

    url = (fm.get("url") or "").strip()
    if url:
        fields.append(("url", _bib_escape(url)))

    # arXiv extras: emit eprint+archivePrefix if we can find an arxiv ID
    src_blob = f"{url} {doi} {venue}".lower()
    if "arxiv" in src_blob:
        m = re.search(r"(\d{4}\.\d{4,5})", url + " " + doi)
        if m:
            fields.append(("eprint", m.group(1)))
            fields.append(("archivePrefix", "arXiv"))

    lines = [f"@{entry_type}{{{key},"]
    for name, value in fields:
        lines.append(f"  {name} = {{{value}}},")
    lines.append("}")
    return "\n".join(lines)


def all_papers_bibtex() -> str:
    """Concatenate BibTeX entries for every paper in the log."""
    entries = []
    if not PAPERS_DIR.exists():
        return ""
    for p in sorted(PAPERS_DIR.glob("*.md")):
        if p.name.startswith("_"):
            continue
        try:
            fm, _body = parse_frontmatter(p.read_text(encoding="utf-8"))
        except Exception:
            continue
        entries.append(paper_to_bibtex(fm))
    return "\n\n".join(entries) + ("\n" if entries else "")


# ---- Stats ------------------------------------------------------------------

def compute_stats():
    papers = load_all_papers()
    by_status: dict = {}
    for p in papers:
        s = p.get("status") or "to-read"
        by_status[s] = by_status.get(s, 0) + 1
    rated = [p["rating"] for p in papers if isinstance(p.get("rating"), (int, float)) and p["rating"]]
    return {
        "total": len(papers),
        "by_status": by_status,
        "avg_rating": (sum(rated) / len(rated)) if rated else 0,
    }


# ---- HTTP handler -----------------------------------------------------------


class Handler(BaseHTTPRequestHandler):
    def _send_json(self, payload, status=200):
        data = json.dumps(payload, default=str).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def _send_file(self, path: Path, content_type: str):
        data = path.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _handle_get(self):
        path = unquote(self.path.split("?", 1)[0])

        if path in ("/", "/index.html"):
            f = ROOT / "index.html"
            if f.exists():
                return self._send_file(f, "text/html; charset=utf-8")
            return self._send_json({"error": "index.html missing"}, status=500)

        # Serve any top-level .html file in the project folder (e.g. "OLLAMA SETUP.html",
        # "READ ME FIRST.html"). Strictly limited to .html, no subpaths, no ../ tricks.
        if path.endswith(".html") and "/" not in path[1:]:
            name = path.lstrip("/")
            candidate = (ROOT / name).resolve()
            try:
                candidate.relative_to(ROOT.resolve())
            except ValueError:
                return self._send_json({"error": "forbidden"}, status=403)
            if candidate.exists() and candidate.is_file():
                return self._send_file(candidate, "text/html; charset=utf-8")
            return self._send_json({"error": "not found"}, status=404)

        if path == "/api/papers":
            return self._send_json(load_all_papers())

        if path == "/api/stats":
            return self._send_json(compute_stats())

        # BibTeX: whole-collection .bib download
        if path == "/api/bibtex":
            body = all_papers_bibtex().encode("utf-8")
            try:
                self.send_response(200)
                self.send_header("Content-Type", "application/x-bibtex; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Content-Disposition", 'attachment; filename="reading-log.bib"')
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(body)
            except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                pass
            return

        # BibTeX: single paper, returned as plain text for easy clipboard copy
        if path.startswith("/api/paper/") and path.endswith("/bibtex"):
            slug = path[len("/api/paper/"):-len("/bibtex")]
            paper = load_paper(slug)
            if paper is None:
                return self._send_json({"error": "not found"}, status=404)
            entry = paper_to_bibtex(paper.get("frontmatter") or {})
            payload = entry.encode("utf-8")
            try:
                self.send_response(200)
                self.send_header("Content-Type", "text/plain; charset=utf-8")
                self.send_header("Content-Length", str(len(payload)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(payload)
            except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                pass
            return

        if path.startswith("/api/paper/") and path.endswith("/pdf"):
            slug = path[len("/api/paper/"):-len("/pdf")]
            pdf_path = pdf_path_for(slug)
            if not pdf_path.exists():
                return self._send_json({"error": "no pdf attached"}, status=404)
            data = pdf_path.read_bytes()
            try:
                self.send_response(200)
                self.send_header("Content-Type", "application/pdf")
                self.send_header("Content-Length", str(len(data)))
                self.send_header("Content-Disposition", f'inline; filename="{slug}.pdf"')
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(data)
            except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                # Browser canceled / refreshed mid-fetch. Harmless, ignore.
                pass
            return

        # GET deep-summary job status for a slug
        if path == "/api/summarize-pdf/status":
            qs = self.path.split("?", 1)[1] if "?" in self.path else ""
            params = dict(p.split("=", 1) for p in qs.split("&") if "=" in p)
            slug = unquote(params.get("slug", ""))
            if not slug:
                return self._send_json({"error": "missing slug"}, status=400)
            result, status = get_deep_summary_status(slug)
            return self._send_json(result, status=status)

        if path.startswith("/api/paper/"):
            slug = path[len("/api/paper/"):]
            paper = load_paper(slug)
            if paper is None:
                return self._send_json({"error": "not found"}, status=404)
            return self._send_json(paper)

        self.send_response(404)
        self.end_headers()

    def do_GET(self):
        try:
            self._handle_get()
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            # Client closed the connection mid-response. Normal during refresh.
            pass
        except Exception as e:
            traceback.print_exc(file=sys.stderr)
            try:
                self._send_json(
                    {"error": "server exception", "detail": f"{type(e).__name__}: {e}"},
                    status=500,
                )
            except Exception:
                pass

    def _read_json_body(self):
        length = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(length) if length else b""
        try:
            return json.loads(raw.decode("utf-8") or "{}"), None
        except json.JSONDecodeError as e:
            return None, f"invalid JSON: {e}"

    def _handle_post(self):
        path = unquote(self.path.split("?", 1)[0])
        if path == "/api/paper":
            data, err = self._read_json_body()
            if err:
                return self._send_json({"error": err}, status=400)
            result, status = create_paper(data)
            return self._send_json(result, status=status)
        if path == "/api/fetch-metadata":
            data, err = self._read_json_body()
            if err:
                return self._send_json({"error": err}, status=400)
            query = (data.get("query") or data.get("url") or "").strip()
            result, status = fetch_metadata(query)
            return self._send_json(result, status=status)
        if path == "/api/summarize":
            data, err = self._read_json_body()
            if err:
                return self._send_json({"error": err}, status=400)
            text = (data.get("text") or "").strip()
            model = (data.get("model") or "").strip() or None
            result, status = summarize_with_ollama(text, model=model)
            return self._send_json(result, status=status)
        if path == "/api/summarize-pdf":
            data, err = self._read_json_body()
            if err:
                return self._send_json({"error": err}, status=400)
            slug = (data.get("slug") or "").strip()
            target_words = int(data.get("target_words") or 150)
            model = (data.get("model") or "").strip() or None
            result, status = start_deep_summary_job(slug, target_words=target_words, model=model)
            return self._send_json(result, status=status)
        self.send_response(404)
        self.end_headers()

    def _handle_put(self):
        path = unquote(self.path.split("?", 1)[0])
        # PDF upload: PUT /api/paper/<slug>/pdf with raw application/pdf body
        if path.startswith("/api/paper/") and path.endswith("/pdf"):
            slug = path[len("/api/paper/"):-len("/pdf")]
            if not slug:
                return self._send_json({"error": "missing slug"}, status=400)
            length = int(self.headers.get("Content-Length") or 0)
            if length <= 0:
                return self._send_json({"error": "no data"}, status=400)
            if length > MAX_PDF_BYTES:
                return self._send_json({"error": "file too large"}, status=413)
            data = self.rfile.read(length)
            result, status = save_pdf(slug, data)
            return self._send_json(result, status=status)
        if not path.startswith("/api/paper/"):
            self.send_response(404)
            self.end_headers()
            return
        slug = path[len("/api/paper/"):]
        if not slug:
            return self._send_json({"error": "missing slug"}, status=400)
        data, err = self._read_json_body()
        if err:
            return self._send_json({"error": err}, status=400)
        result, status = update_paper(slug, data)
        return self._send_json(result, status=status)

    def do_POST(self):
        try:
            self._handle_post()
        except Exception as e:
            traceback.print_exc(file=sys.stderr)
            try:
                self._send_json(
                    {"error": "server exception", "detail": f"{type(e).__name__}: {e}"},
                    status=500,
                )
            except Exception:
                pass

    def do_PUT(self):
        try:
            self._handle_put()
        except Exception as e:
            traceback.print_exc(file=sys.stderr)
            try:
                self._send_json(
                    {"error": "server exception", "detail": f"{type(e).__name__}: {e}"},
                    status=500,
                )
            except Exception:
                pass

    def _handle_delete(self):
        path = unquote(self.path.split("?", 1)[0])
        # PDF delete: DELETE /api/paper/<slug>/pdf
        if path.startswith("/api/paper/") and path.endswith("/pdf"):
            slug = path[len("/api/paper/"):-len("/pdf")]
            if not slug:
                return self._send_json({"error": "missing slug"}, status=400)
            result, status = delete_pdf(slug)
            return self._send_json(result, status=status)
        if not path.startswith("/api/paper/"):
            self.send_response(404)
            self.end_headers()
            return
        slug = path[len("/api/paper/"):]
        if not slug:
            return self._send_json({"error": "missing slug"}, status=400)
        result, status = delete_paper(slug)
        return self._send_json(result, status=status)

    def do_DELETE(self):
        try:
            self._handle_delete()
        except Exception as e:
            traceback.print_exc(file=sys.stderr)
            try:
                self._send_json(
                    {"error": "server exception", "detail": f"{type(e).__name__}: {e}"},
                    status=500,
                )
            except Exception:
                pass

    def log_message(self, format, *args):  # quieter default logging
        return


def _port_is_free(host: str, port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        try:
            s.bind((host, port))
            return True
        except OSError:
            return False


def _find_open_port(host: str, preferred: int) -> int:
    """Use preferred port if free; otherwise scan a small range upward."""
    if _port_is_free(host, preferred):
        return preferred
    for p in range(preferred + 1, preferred + 50):
        if _port_is_free(host, p):
            return p
    raise RuntimeError(f"No free port found near {preferred}.")


def _open_browser_after(url: str, delay: float = 0.6):
    def _go():
        time.sleep(delay)
        try:
            webbrowser.open(url)
        except Exception as e:
            print(f"(Could not auto-open browser: {e})", file=sys.stderr)
    threading.Thread(target=_go, daemon=True).start()


def _detect_lan_ip() -> str:
    """Best-effort LAN IP detection — works without an internet connection."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        # Doesn't actually connect; just tells the OS which interface it would use.
        s.connect(("8.8.8.8", 80))
        return s.getsockname()[0]
    except Exception:
        try:
            return socket.gethostbyname(socket.gethostname())
        except Exception:
            return "127.0.0.1"
    finally:
        s.close()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8000,
                    help="Port to listen on. Falls back to the next free port if busy.")
    ap.add_argument("--host", default=None,
                    help="Bind host (defaults to 127.0.0.1; use 0.0.0.0 with --lan).")
    ap.add_argument("--lan", action="store_true",
                    help="Make the server accessible from other devices on your local network "
                         "(phone, tablet). Binds to 0.0.0.0.")
    ap.add_argument("--open", dest="open_browser", action="store_true",
                    help="Automatically open the reading log in your default browser on startup.")
    args = ap.parse_args()

    host = args.host or ("0.0.0.0" if args.lan else "127.0.0.1")

    PAPERS_DIR.mkdir(exist_ok=True)
    # When binding to 0.0.0.0, the port-free check still needs to bind somewhere.
    port = _find_open_port(host, args.port)
    if port != args.port:
        print(f"(Port {args.port} was busy — using {port} instead.)")

    server = ThreadingHTTPServer((host, port), Handler)

    local_url = f"http://127.0.0.1:{port}"
    print(f"Reading Log running at {local_url}")
    print(f"Papers directory: {PAPERS_DIR}")
    if args.lan or host == "0.0.0.0":
        lan_ip = _detect_lan_ip()
        lan_url = f"http://{lan_ip}:{port}"
        print()
        print(f"  Phone / tablet on the same Wi-Fi: {lan_url}")
        print("  (Anyone on your network can reach this URL while the server is running.)")
        print()
    print("Press Ctrl-C to stop.")

    if args.open_browser:
        _open_browser_after(local_url)

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down.")
        server.server_close()


if __name__ == "__main__":
    main()
