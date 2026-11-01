#!/usr/bin/env python3
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
from html.parser import HTMLParser
from pathlib import Path
from tempfile import NamedTemporaryFile, TemporaryDirectory
from typing import Final, TypedDict
from urllib.parse import quote, unquote, urljoin, urlsplit, urlunsplit

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from paper_agent.external_fragments import (
    ExternalFragment,
    MAX_EXTERNAL_FRAGMENTS,
    MAX_SELECTED_FRAGMENT_CHARS,
    MAX_SELECTED_FRAGMENTS,
    build_external_fragments,
    build_external_html_fragments,
    external_fragment_manifest,
    external_fragments_from_cache,
    external_fragments_to_cache,
    selected_external_fragment_excerpt,
    selected_external_fragment_spans,
)
from paper_agent.models import PageText, ParsedDocument, scrub_sensitive_text
from paper_agent.parsers.docling_adapter import DoclingAdapter
from server import AppConfig, AppError, SourceUrl, fetch_url, load_config
from scripts.windows_process import join_kill_on_close_job


MAX_INPUT_BYTES: Final = 8 * 1024
MAX_EXCERPT_CHARS: Final = MAX_SELECTED_FRAGMENT_CHARS
INTERSTITIAL_PATH_MARKERS: Final = (
    "/access-denied",
    "/captcha",
    "/challenge",
    "/consent",
    "/cookieabsent",
    "/login",
    "/sign-in",
    "/signin",
)
INTERSTITIAL_TITLE_MARKERS: Final = (
    "access denied",
    "cookies required",
    "just a moment",
    "log in",
    "login",
    "sign in",
    "verify you are human",
)
INTERSTITIAL_BODY_MARKERS: Final = (
    "cookies must be enabled",
    "enable cookies",
    "log in to continue",
    "sign in to continue",
    "verify you are human",
)
MAX_INTERSTITIAL_TEXT_CHARS: Final = 4_000
EXTERNAL_NETWORK_TIMEOUT_SECONDS: Final = 24.0
EXTERNAL_PDF_CACHE_VERSION: Final = b"docpin-external-pdf-v11\0"
PDFJS_TEXT_EXTRACTOR: Final = ROOT / "scripts" / "pdfjs_text_extract.mjs"
PDFJS_TEXT_TIMEOUT_SECONDS: Final = 15.0
MAX_PDFJS_OUTPUT_BYTES: Final = 768 * 1024
MAX_EXTERNAL_CACHE_ENTRIES: Final = 64
MAX_EXTERNAL_CACHE_BYTES: Final = 32 * 1024 * 1024
MAX_EXTERNAL_CACHE_ENTRY_BYTES: Final = 768 * 1024
MAX_FRAGMENT_SNAPSHOT_BYTES: Final = 16 * 1024 * 1024
MAX_LINKED_SOURCES: Final = 4
MAX_REPOSITORY_FILE_SOURCES: Final = 32
MAX_REPOSITORY_TREE_PAGES: Final = 8
REPOSITORY_SOURCE_SUFFIXES: Final = frozenset(
    {
        ".c",
        ".cc",
        ".cpp",
        ".go",
        ".h",
        ".hpp",
        ".java",
        ".js",
        ".jsx",
        ".md",
        ".mjs",
        ".py",
        ".rs",
        ".ts",
        ".tsx",
    }
)
SCHOLARLY_META_NAMES: Final = frozenset(
    {
        "citation_pdf_url",
        "citation_fulltext_html_url",
        "eprints.document_url",
    }
)
LINK_RELATION_LABELS: Final = {
    "canonical_pdf": "Canonical paper PDF",
    "paper_pdf": "Paper PDF",
    "publisher_fulltext": "Publisher full text",
    "supplementary_attachment": "Supplementary attachment",
}
LINK_RELATION_PRIORITY: Final = {
    "canonical_pdf": 0,
    "paper_pdf": 1,
    "publisher_fulltext": 2,
    "supplementary_attachment": 3,
}
SPACED_URL_HOST_RE: Final = re.compile(
    r"https?://(?:[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?\s*\.\s*)+"
    r"[A-Za-z](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?",
    flags=re.IGNORECASE,
)
PUBMED_RECORD_PATH_RE: Final = re.compile(r"^/(\d{1,12})/?$")

CURRENT_STAGE = "network"
STARTED_AT = time.monotonic()


def report_stage(stage: str) -> None:
    global CURRENT_STAGE
    CURRENT_STAGE = stage
    sys.stderr.write(json.dumps({"stage": stage}, separators=(",", ":")) + "\n")
    sys.stderr.flush()


class FetchRequest(TypedDict):
    url: str
    fragment_ids: tuple[str, ...]
    fragment_query: str


def decode_html(body: bytes, content_type: str) -> str:
    charset_match = re.search(r"charset=([A-Za-z0-9._-]+)", content_type, re.IGNORECASE)
    charset = charset_match.group(1) if charset_match else "utf-8"
    try:
        return body.decode(charset, errors="replace")
    except LookupError:
        return body.decode("utf-8", errors="replace")


class ExternalHTMLTextParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.skip_depth = 0
        self.in_title = False
        self.context_title_depth = 0
        self.title_parts: list[str] = []
        self.context_title_parts: list[str] = []
        self.text_parts: list[str] = []
        self.section_parts: list[tuple[str, str]] = []
        self.section_heading = ""
        self.section_body: list[str] = []
        self.section_stack: list[str] = []
        self.heading_parts: list[str] | None = None
        self.heading_pending = False

    def _finish_heading(self) -> None:
        if self.heading_parts is not None:
            self.section_heading = self.normalized(self.heading_parts)
            self.heading_parts = None
            self.heading_pending = bool(self.section_heading)

    def _flush_section(self) -> None:
        body = self.normalized(self.section_body)
        if body or self.heading_pending:
            self.section_parts.append((self.section_heading, body))
        self.section_body = []
        self.heading_pending = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        lowered = tag.casefold()
        values = {key.casefold(): value for key, value in attrs if value is not None}
        if self.context_title_depth > 0:
            self.context_title_depth += 1
        elif values.get("id") == "parentParentTitleHolder":
            self.context_title_depth = 1
        if lowered in {"script", "style", "noscript", "template", "svg"}:
            self.skip_depth += 1
        if lowered == "title":
            self.in_title = True
        if self.skip_depth > 0:
            return
        if lowered in {"h1", "h2", "h3", "h4", "h5", "h6"}:
            self._finish_heading()
            self._flush_section()
            self.section_heading = ""
            self.heading_parts = []
        elif lowered in {"section", "article"}:
            self._finish_heading()
            self._flush_section()
            self.section_stack.append(self.section_heading)
        if lowered in {"p", "br", "div", "section", "article", "li", "h1", "h2", "h3", "h4", "h5", "h6", "tr"}:
            self.text_parts.append("\n")
            self.section_body.append("\n")

    def handle_endtag(self, tag: str) -> None:
        lowered = tag.casefold()
        if self.context_title_depth > 0:
            self.context_title_depth -= 1
        if lowered in {"script", "style", "noscript", "template", "svg"} and self.skip_depth > 0:
            self.skip_depth -= 1
        if lowered == "title":
            self.in_title = False
        if self.skip_depth > 0:
            return
        if lowered in {"h1", "h2", "h3", "h4", "h5", "h6"}:
            self._finish_heading()
        elif lowered in {"section", "article"}:
            self._finish_heading()
            self._flush_section()
            self.section_heading = self.section_stack.pop() if self.section_stack else ""
        if lowered in {"p", "div", "section", "article", "li", "h1", "h2", "h3", "h4", "h5", "h6", "tr"}:
            self.text_parts.append("\n")
            self.section_body.append("\n")

    def handle_data(self, data: str) -> None:
        if self.skip_depth > 0:
            return
        if self.in_title:
            self.title_parts.append(data)
        if self.context_title_depth > 0:
            self.context_title_parts.append(data)
        self.text_parts.append(data)
        if self.heading_parts is not None:
            self.heading_parts.append(data)
        else:
            self.section_body.append(data)

    def close(self) -> None:
        super().close()
        self._finish_heading()

    @staticmethod
    def normalized(parts: list[str]) -> str:
        return " ".join(" ".join(parts).split())

    @property
    def title(self) -> str:
        return self.normalized(self.title_parts)[:160]

    @property
    def context_title(self) -> str:
        return self.normalized(self.context_title_parts)[:160]

    @property
    def text(self) -> str:
        return self.normalized(self.text_parts)

    @property
    def sections(self) -> tuple[tuple[str, str], ...]:
        body = self.normalized(self.section_body)
        tail = ((self.section_heading, body),) if body or self.heading_pending else ()
        return (*self.section_parts, *tail)


class ScholarlyLinkParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.links: list[tuple[str, str]] = []
        self.libretexts_chapters: list[tuple[str, str]] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        values = {key.casefold(): value for key, value in attrs if value is not None}
        match tag.casefold():
            case "meta":
                name = (values.get("name") or values.get("property") or "").casefold()
                content = values.get("content", "").strip()
                if name in SCHOLARLY_META_NAMES and content:
                    relation = "canonical_pdf" if name == "citation_pdf_url" else "publisher_fulltext"
                    self.links.append((relation, content))
            case "link":
                relations = {item.casefold() for item in values.get("rel", "").split()}
                media_type = values.get("type", "").casefold()
                href = values.get("href", "").strip()
                if href and (media_type == "application/pdf" or "fulltext" in relations):
                    self.links.append(("publisher_fulltext", href))
            case "a":
                href = values.get("href", "").strip()
                media_type = values.get("type", "").casefold()
                if href and (media_type == "application/pdf" or urlsplit(href).path.casefold().endswith(".pdf")):
                    path = unquote(urlsplit(href).path).casefold()
                    relation = (
                        "supplementary_attachment"
                        if "/attachments/" in path
                        or re.search(r"(?:^|[._/-])(?:attachment|supplement(?:ary)?|supporting)(?:[._/-]|$)", path)
                        else "paper_pdf"
                    )
                    self.links.append((relation, href))
                chapter_path = unquote(urlsplit(href).path) if href else ""
                chapter_leaf = chapter_path.rsplit("/", 1)[-1]
                if "/Bookshelves/" in chapter_path and re.fullmatch(r"0*[1-9]\d*(?:\.\d+)?:_.+", chapter_leaf):
                    self.libretexts_chapters.append((href, chapter_leaf.replace("_", " ").replace("+", " ")))
            case _:
                return


def safe_linked_sources(base_url: str, html: str) -> list[dict[str, str]]:
    parser = ScholarlyLinkParser()
    parser.feed(html)
    linked: dict[str, dict[str, str]] = {}
    base = urlsplit(base_url)
    libretexts_host = (base.hostname or "").casefold().endswith(".libretexts.org")
    for relation, raw in parser.links:
        absolute = urljoin(base_url, raw)
        parsed = urlsplit(absolute)
        if (
            parsed.scheme not in {"http", "https"}
            or not parsed.hostname
            or parsed.username is not None
            or parsed.password is not None
            or parsed.fragment
        ):
            continue
        normalized = urlunsplit((parsed.scheme, parsed.netloc, parsed.path or "/", parsed.query, ""))
        identity = urlunsplit((parsed.scheme, parsed.netloc, parsed.path or "/", "", ""))
        if normalized == base_url:
            continue
        if (
            libretexts_host
            and parser.libretexts_chapters
            and re.search(r"/@api/deki/pages/\d+/pdf/", parsed.path)
        ):
            continue
        previous = linked.get(identity)
        if previous and LINK_RELATION_PRIORITY.get(previous["relation"], 9) <= LINK_RELATION_PRIORITY.get(relation, 9):
            continue
        linked[identity] = {
            "url": normalized,
            "relation": relation,
            "label": LINK_RELATION_LABELS[relation],
        }
    if libretexts_host:
        for raw, label in parser.libretexts_chapters:
            absolute = urljoin(base_url, raw)
            parsed = urlsplit(absolute)
            if (
                parsed.scheme not in {"http", "https"}
                or (parsed.hostname or "").casefold() != (base.hostname or "").casefold()
                or parsed.username is not None
                or parsed.password is not None
                or parsed.fragment
            ):
                continue
            normalized = urlunsplit((parsed.scheme, parsed.netloc, parsed.path or "/", parsed.query, ""))
            identity = urlunsplit((parsed.scheme, parsed.netloc, parsed.path or "/", "", ""))
            linked.setdefault(identity, {
                "url": normalized,
                "relation": "publisher_fulltext",
                "label": " ".join(label.split())[:180],
            })
    return sorted(
        linked.values(),
        key=lambda item: LINK_RELATION_PRIORITY.get(item["relation"], 9),
    )[:MAX_LINKED_SOURCES]


def safe_text_linked_sources(text: str) -> list[dict[str, str]]:
    normalized = SPACED_URL_HOST_RE.sub(
        lambda match: re.sub(r"\s*\.\s*", ".", match.group(0)),
        text,
    )
    linked: list[dict[str, str]] = []
    observed: set[str] = set()
    for match in re.finditer(r"https?://[^\s<>\"'`]+", normalized, flags=re.IGNORECASE):
        raw = match.group(0).rstrip(".,;:!?)]}")
        parsed = urlsplit(raw)
        if (
            parsed.scheme not in {"http", "https"}
            or not parsed.hostname
            or parsed.username is not None
            or parsed.password is not None
            or parsed.fragment
        ):
            continue
        identity = urlunsplit((parsed.scheme, parsed.netloc, parsed.path or "/", "", ""))
        if identity in observed:
            continue
        observed.add(identity)
        linked.append({"url": raw, "relation": "cited_source", "label": parsed.hostname})
        if len(linked) >= MAX_LINKED_SOURCES:
            break
    return linked


def github_repository_identity(source_url: SourceUrl, html: str) -> tuple[str, str, str] | None:
    if source_url.host.casefold() != "github.com":
        return None
    path_parts = [part for part in urlsplit(source_url.raw_url).path.split("/") if part]
    if len(path_parts) != 2 or any(not re.fullmatch(r"[A-Za-z0-9_.-]{1,100}", part) for part in path_parts):
        return None
    owner, repository = path_parts
    prefix = re.escape(f"/{owner}/{repository}/tree/")
    branch_match = re.search(rf'href="{prefix}([^/\"?#]+)(?:/[^\"?#]+)?"', html)
    if branch_match is None or not re.fullmatch(r"[A-Za-z0-9_.-]{1,100}", branch_match.group(1)):
        return None
    return owner, repository, branch_match.group(1)


def github_page_paths(owner: str, repository: str, branch: str, html: str) -> tuple[list[str], list[str]]:
    prefix = re.escape(f"/{owner}/{repository}/")
    branch_pattern = re.escape(branch)
    trees: list[str] = []
    blobs: list[str] = []
    for kind, encoded_path in re.findall(
        rf'href="{prefix}(tree|blob)/{branch_pattern}/([^\"?#]+)"',
        html,
    ):
        path = unquote(encoded_path).strip("/")
        if (
            not path
            or "\\" in path
            or any(part in {"", ".", ".."} for part in path.split("/"))
            or any(ord(character) < 32 for character in path)
        ):
            continue
        target = trees if kind == "tree" else blobs
        if path not in target:
            target.append(path)
    return trees, blobs


def github_repository_file_sources(config: AppConfig, source_url: SourceUrl, html: str) -> list[dict[str, str]]:
    identity = github_repository_identity(source_url, html)
    if identity is None:
        return []
    owner, repository, branch = identity
    pending, files = github_page_paths(owner, repository, branch, html)
    visited: set[str] = set()
    page_count = 0
    while pending and page_count < MAX_REPOSITORY_TREE_PAGES and len(files) < MAX_REPOSITORY_FILE_SOURCES:
        path = pending.pop(0)
        if path in visited:
            continue
        visited.add(path)
        tree_url = f"https://github.com/{owner}/{repository}/tree/{branch}/{quote(path, safe='/')}"
        try:
            _source_type, _tree_source, content_type, body = fetch_url(
                config,
                tree_url,
                "html",
                total_timeout_seconds=4.0,
                allow_external_text=True,
            )
            tree_html = decode_html(body, content_type)
        except (AppError, UnicodeDecodeError):
            continue
        page_count += 1
        child_trees, child_files = github_page_paths(owner, repository, branch, tree_html)
        for child in child_trees:
            if child not in visited and child not in pending:
                pending.append(child)
        for child in child_files:
            if child not in files:
                files.append(child)
        if len(files) >= MAX_REPOSITORY_FILE_SOURCES:
            break
    linked: list[dict[str, str]] = []
    for path in files:
        suffix = Path(path).suffix.casefold()
        if suffix not in REPOSITORY_SOURCE_SUFFIXES:
            continue
        linked.append(
            {
                "url": f"https://raw.githubusercontent.com/{owner}/{repository}/{branch}/{quote(path, safe='/')}",
                "relation": "official_repository_file",
                "label": path[:180],
            }
        )
        if len(linked) >= MAX_REPOSITORY_FILE_SOURCES:
            break
    return linked


def request_from_stdin() -> FetchRequest:
    raw = sys.stdin.buffer.read(MAX_INPUT_BYTES + 1)
    if len(raw) > MAX_INPUT_BYTES:
        raise ValueError("external_source_request_too_large")
    value = json.loads(raw.decode("utf-8"))
    if (
        not isinstance(value, dict)
        or any(key not in {"url", "fragment_ids", "fragment_query"} for key in value)
        or not isinstance(value.get("url"), str)
    ):
        raise ValueError("external_source_request_invalid")
    raw_fragment_ids = value.get("fragment_ids", [])
    if (
        not isinstance(raw_fragment_ids, list)
        or len(raw_fragment_ids) > MAX_SELECTED_FRAGMENTS
        or len(set(raw_fragment_ids)) != len(raw_fragment_ids)
        or any(not isinstance(item, str) or re.fullmatch(r"fragment-[0-9a-f]{12}", item) is None for item in raw_fragment_ids)
    ):
        raise ValueError("external_source_fragment_selection_invalid")
    raw_fragment_query = value.get("fragment_query", "")
    if not isinstance(raw_fragment_query, str):
        raise ValueError("external_source_request_invalid")
    fragment_query = " ".join(raw_fragment_query.split())
    if len(fragment_query) > 120:
        raise ValueError("external_source_request_invalid")
    return {
        "url": value["url"],
        "fragment_ids": tuple(raw_fragment_ids),
        "fragment_query": fragment_query,
    }


def is_interstitial_page(source_url: str, title: str, text: str) -> bool:
    path = unquote(urlsplit(source_url).path).casefold()
    if any(marker in path for marker in INTERSTITIAL_PATH_MARKERS):
        return True
    if len(text) > MAX_INTERSTITIAL_TEXT_CHARS:
        return False
    normalized_title = " ".join(title.casefold().split())
    normalized_text = " ".join(text[:MAX_INTERSTITIAL_TEXT_CHARS].casefold().split())
    if any(marker in normalized_title for marker in INTERSTITIAL_TITLE_MARKERS):
        return True
    return sum(marker in normalized_text for marker in INTERSTITIAL_BODY_MARKERS) >= 2


def pubmed_plain_fallback(
    config: AppConfig,
    source_url: SourceUrl,
    content_type: str,
    body: bytes,
) -> tuple[str, bytes, str] | None:
    if source_url.host.casefold() != "pubmed.ncbi.nlm.nih.gov":
        return None
    match = PUBMED_RECORD_PATH_RE.fullmatch(urlsplit(source_url.raw_url).path)
    if match is None:
        return None
    parser = ExternalHTMLTextParser()
    parser.feed(decode_html(body, content_type))
    if not is_interstitial_page(source_url.raw_url, parser.title, parser.text):
        return None
    pmid = match.group(1)
    fallback_url = (
        "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/efetch.fcgi"
        f"?db=pubmed&id={pmid}&rettype=medline&retmode=text"
    )
    fallback_type, _fallback_source, fallback_content_type, fallback_body = fetch_url(
        config,
        fallback_url,
        "auto",
        total_timeout_seconds=EXTERNAL_NETWORK_TIMEOUT_SECONDS,
        allow_external_text=True,
    )
    fallback_text = fallback_body.decode("utf-8", errors="replace")
    if (
        fallback_type != "html"
        or fallback_content_type.partition(";")[0].strip().casefold() != "text/plain"
        or re.search(rf"(?m)^PMID-\s+{re.escape(pmid)}\s*$", fallback_text) is None
    ):
        raise ValueError("external_source_pubmed_record_missing")
    title_match = re.search(r"(?m)^TI  - (.*(?:\n      .*)*)", fallback_text)
    title = " ".join(title_match.group(1).split())[:240] if title_match else pmid
    return fallback_content_type, fallback_body, title


def bounded_pdf_excerpt(document: ParsedDocument) -> str:
    parts: list[str] = []
    remaining = MAX_EXCERPT_CHARS
    for page in document.pages:
        page_text = scrub_sensitive_text(page.text.strip())
        if not page_text:
            continue
        if parts:
            remaining -= 2
            if remaining <= 0:
                break
        piece = f"[Page {page.page}]\n{page_text}"
        if len(piece) > remaining:
            piece = piece[:remaining].rstrip()
        if piece:
            parts.append(piece)
            remaining -= len(piece)
        if remaining <= 0:
            break
    return "\n\n".join(parts)


def pdf_title(document: ParsedDocument, fallback: str) -> str:
    for block in document.blocks:
        if block.label == "title" and block.text.strip():
            return scrub_sensitive_text(block.text.strip())[:240]
    return fallback


def external_pdf_title(title: str, source_url: SourceUrl) -> str:
    cleaned = " ".join(scrub_sensitive_text(title).replace("\ufffd", " ").split()).rstrip(" .:·-")
    has_boilerplate = re.search(
        r"\b(?:copyright|all rights reserved|for information about citing|terms of use)\b|©",
        cleaned,
        re.IGNORECASE,
    ) is not None
    if has_boilerplate:
        cleaned = re.split(
            r"\s+(?:copyright\b|©|for information about citing|terms of use)",
            cleaned,
            maxsplit=1,
            flags=re.IGNORECASE,
        )[0].rstrip(" .·-")
    if source_url.host == "ocw.mit.edu":
        cleaned = re.sub(r"^MIT OpenCourseWare\s+https?://\S+\s*", "", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"\b((?:19|20)\d)\s+(\d)\b", r"\1\2", cleaned)

    filename = Path(unquote(urlsplit(source_url.display_url).path)).stem
    filename = re.sub(r"^[0-9a-f]{16,}[_-]+", "", filename, flags=re.IGNORECASE)
    filename = re.sub(r"^ch(\d+)", r"Chapter \1", filename, flags=re.IGNORECASE)
    filename = re.sub(r"[_-]+", " ", filename).strip()
    if filename.casefold() in {"", "article", "document", "download", "fulltext", "main", "paper"}:
        filename = ""
    if has_boilerplate and filename and filename.casefold() not in cleaned.casefold():
        cleaned = f"{cleaned} · {filename}" if cleaned else filename
    return (cleaned or filename or source_url.host)[:240]


def external_html_title(parser: ExternalHTMLTextParser, source_url: SourceUrl) -> str:
    title = scrub_sensitive_text(parser.title or source_url.host)
    context = scrub_sensitive_text(parser.context_title)
    if source_url.host.endswith(".libretexts.org") and context and context.casefold() not in title.casefold():
        title = f"{title} · {context}"
    return title[:240]


def pdfjs_external_document(path: Path, source_name: str = "") -> tuple[ParsedDocument, str] | None:
    node = shutil.which("node")
    if node is None or not PDFJS_TEXT_EXTRACTOR.is_file():
        return None
    try:
        completed = subprocess.run(
            [node, "--max-old-space-size=256", str(PDFJS_TEXT_EXTRACTOR), str(path), source_name],
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            timeout=PDFJS_TEXT_TIMEOUT_SECONDS,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    if completed.returncode != 0 or not completed.stdout or len(completed.stdout) > MAX_PDFJS_OUTPUT_BYTES:
        return None
    try:
        value = json.loads(completed.stdout)
    except (UnicodeDecodeError, json.JSONDecodeError):
        return None
    raw_pages = value.get("pages") if isinstance(value, dict) else None
    if not isinstance(raw_pages, list) or not raw_pages or len(raw_pages) > 1_000:
        return None
    pages: list[PageText] = []
    total_chars = 0
    for expected_page, item in enumerate(raw_pages, start=1):
        if not isinstance(item, dict) or item.get("page") != expected_page:
            return None
        text = item.get("text")
        text_truncated = item.get("text_truncated")
        if not isinstance(text, str) or not isinstance(text_truncated, bool) or len(text) > 12_000:
            return None
        total_chars += len(text)
        if total_chars > 600_000:
            return None
        pages.append(PageText(page=expected_page, text=scrub_sensitive_text(text), text_truncated=text_truncated))
    page_count = value.get("page_count")
    document_truncated = value.get("document_text_truncated")
    title = value.get("title")
    if (
        not isinstance(page_count, int)
        or page_count < len(pages)
        or not isinstance(document_truncated, bool)
        or not isinstance(title, str)
    ):
        return None
    return (
        ParsedDocument(
            parser="pdfjs_external",
            pages=tuple(pages),
            document_text_truncated=document_truncated,
        ),
        scrub_sensitive_text(title)[:240],
    )


def external_pdf_cache_path(config: AppConfig, body: bytes) -> Path:
    digest = hashlib.sha256(EXTERNAL_PDF_CACHE_VERSION + body).hexdigest()
    return config.sources_dir / "external-cache" / f"{digest}.json"


def read_external_pdf_cache(config: AppConfig, body: bytes) -> dict[str, object] | None:
    path = external_pdf_cache_path(config, body)
    try:
        raw = path.read_bytes()
    except OSError:
        return None
    if len(raw) > MAX_EXTERNAL_CACHE_ENTRY_BYTES:
        return None
    try:
        value = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return None
    if not isinstance(value, dict):
        return None
    title = value.get("title")
    excerpt = value.get("excerpt")
    page_count = value.get("page_count")
    excerpt_truncated = value.get("excerpt_truncated")
    fragments = external_fragments_from_cache(value.get("fragments"))
    if (
        not isinstance(title, str)
        or not isinstance(excerpt, str)
        or not excerpt
        or not isinstance(page_count, int)
        or page_count < 1
        or len(excerpt) > MAX_EXCERPT_CHARS + (2 * max(0, page_count - 1))
        or not isinstance(excerpt_truncated, bool)
        or not fragments
    ):
        return None
    return {
        "title": scrub_sensitive_text(title)[:240],
        "excerpt": scrub_sensitive_text(excerpt)[:MAX_EXCERPT_CHARS],
        "page_count": page_count,
        "excerpt_truncated": excerpt_truncated,
        "fragments": fragments,
    }


def write_external_pdf_cache(config: AppConfig, body: bytes, result: dict[str, object]) -> None:
    path = external_pdf_cache_path(config, body)
    path.parent.mkdir(parents=True, exist_ok=True)
    cached = {
        "title": result.get("title"),
        "excerpt": result.get("excerpt"),
        "page_count": result.get("page_count"),
        "excerpt_truncated": result.get("excerpt_truncated"),
        "fragments": result.get("fragments"),
    }
    encoded = json.dumps(cached, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    if len(encoded) > MAX_EXTERNAL_CACHE_ENTRY_BYTES:
        return
    temporary_path: Path | None = None
    try:
        with NamedTemporaryFile("wb", prefix=".external-cache-", dir=path.parent, delete=False) as temporary:
            temporary_path = Path(temporary.name)
            temporary.write(encoded)
        temporary_path.chmod(0o600)
        temporary_path.replace(path)
    finally:
        if temporary_path is not None and temporary_path.exists():
            temporary_path.unlink()
    trim_external_pdf_cache(path.parent)


def trim_external_pdf_cache(directory: Path) -> None:
    entries: list[tuple[float, int, Path]] = []
    for path in directory.glob("*.json"):
        try:
            stat = path.stat()
        except OSError:
            continue
        entries.append((stat.st_mtime, stat.st_size, path))
    entries.sort(reverse=True)
    retained_bytes = 0
    for index, (_modified, size, path) in enumerate(entries):
        retained_bytes += size
        if index < MAX_EXTERNAL_CACHE_ENTRIES and retained_bytes <= MAX_EXTERNAL_CACHE_BYTES:
            continue
        try:
            path.unlink()
        except OSError:
            pass


def fetched_pdf_source(
    config: AppConfig,
    source_url: SourceUrl,
    body: bytes,
    source_id: str,
    fragment_ids: tuple[str, ...],
    fragment_query: str = "",
    fragment_snapshot: list[ExternalFragment] | None = None,
) -> dict[str, object]:
    cached = read_external_pdf_cache(config, body)
    if cached is not None:
        fragments = cached["fragments"]
        if fragment_snapshot is not None:
            fragment_snapshot.extend(fragments)
        excerpt = selected_external_fragment_excerpt(fragments, fragment_ids) if fragment_ids else str(cached["excerpt"])
        cached_result: dict[str, object] = {
            "ok": True,
            "source_id": source_id,
            "source_format": "pdf",
            "source_content_sha256": hashlib.sha256(body).hexdigest(),
            "title": str(cached["title"]),
            "display_url": source_url.display_url,
            "page_count": int(cached["page_count"]),
            "excerpt": excerpt,
            "excerpt_truncated": bool(cached["excerpt_truncated"]),
            "cache_hit": True,
            "untrusted_external_content": True,
        }
        if fragment_ids:
            cached_result["fragment_selection_applied"] = True
            cached_result["selected_fragment_count"] = len(fragment_ids)
            cached_result["fragment_spans"] = selected_external_fragment_spans(fragments, fragment_ids)
        elif cached_result["excerpt_truncated"] is True:
            cached_result["fragment_manifest"] = external_fragment_manifest(fragments, fragment_query)
        cached_links = safe_text_linked_sources(excerpt)
        if cached_links:
            cached_result["linked_sources"] = cached_links
        return cached_result
    with TemporaryDirectory(prefix="docpin-external-") as temporary_directory:
        temporary_pdf = Path(temporary_directory) / "source.pdf"
        temporary_pdf.write_bytes(body)
        fast_document = pdfjs_external_document(
            temporary_pdf, Path(unquote(urlsplit(source_url.display_url).path)).name,
        )
        if fast_document is not None:
            document, extracted_title = fast_document
        else:
            if config.docling_config is None:
                raise ValueError("external_source_pdf_parser_unavailable")
            parsed = DoclingAdapter(config.docling_config).parse_external_pdf(temporary_pdf, source_id)
            if parsed.document is None:
                code = parsed.error_code or "docling_conversion_failed"
                raise ValueError(f"external_source_pdf_{code}")
            document = parsed.document
            extracted_title = pdf_title(document, source_url.host)
    extracted_title = external_pdf_title(extracted_title, source_url)
    excerpt = bounded_pdf_excerpt(document)
    if not excerpt:
        raise ValueError("external_source_text_missing")
    fragments = build_external_fragments(document.pages)
    if fragment_snapshot is not None:
        fragment_snapshot.extend(fragments)
    if not fragments:
        raise ValueError("external_source_text_missing")
    selected_excerpt = selected_external_fragment_excerpt(fragments, fragment_ids) if fragment_ids else excerpt
    result: dict[str, object] = {
        "ok": True,
        "source_id": source_id,
        "source_format": "pdf",
        "source_content_sha256": hashlib.sha256(body).hexdigest(),
        "title": extracted_title or source_url.host,
        "display_url": source_url.display_url,
        "page_count": len(document.pages),
        "excerpt": selected_excerpt,
        "excerpt_truncated": document.document_text_truncated
        or sum(len(page.text) for page in document.pages) > len(excerpt),
        "cache_hit": False,
        "untrusted_external_content": True,
    }
    if fragment_ids:
        result["fragment_selection_applied"] = True
        result["selected_fragment_count"] = len(fragment_ids)
        result["fragment_spans"] = selected_external_fragment_spans(fragments, fragment_ids)
    elif result["excerpt_truncated"] is True:
        result["fragment_manifest"] = external_fragment_manifest(fragments, fragment_query)
    linked_sources = safe_text_linked_sources(selected_excerpt)
    if linked_sources:
        result["linked_sources"] = linked_sources
    cache_result = {
        **result,
        "excerpt": excerpt,
        "fragments": external_fragments_to_cache(fragments),
    }
    cache_result.pop("fragment_manifest", None)
    cache_result.pop("fragment_selection_applied", None)
    cache_result.pop("selected_fragment_count", None)
    cache_result.pop("fragment_spans", None)
    write_external_pdf_cache(config, body, cache_result)
    return result


def fetched_html_source(
    config: AppConfig,
    source_url: SourceUrl,
    content_type: str,
    body: bytes,
    source_id: str,
    fragment_ids: tuple[str, ...],
    fragment_query: str = "",
    fragment_snapshot: list[ExternalFragment] | None = None,
) -> dict[str, object]:
    html = decode_html(body, content_type)
    parser = ExternalHTMLTextParser()
    parser.feed(html)
    parser.close()
    if is_interstitial_page(source_url.raw_url, parser.title, parser.text):
        raise ValueError("external_source_interstitial")
    fragments = build_external_html_fragments(parser.sections)
    if not fragments:
        raise ValueError("external_source_text_missing")
    if fragment_snapshot is not None:
        fragment_snapshot.extend(fragments)
    # Select section-local groups; their internal reading-unit boundaries survive exact replay.
    selected_ids = fragment_ids or tuple(fragment.fragment_id for fragment in fragments[:MAX_SELECTED_FRAGMENTS])
    selected_excerpt = selected_external_fragment_excerpt(fragments, selected_ids)
    result: dict[str, object] = {
        "ok": True,
        "source_id": source_id,
        "source_format": "html",
        "source_content_sha256": hashlib.sha256(body).hexdigest(),
        "title": external_html_title(parser, source_url),
        "display_url": source_url.display_url,
        "excerpt": selected_excerpt,
        "excerpt_truncated": len(selected_ids) < len(fragments) or len(fragments) == MAX_EXTERNAL_FRAGMENTS,
        "fragment_spans": selected_external_fragment_spans(fragments, selected_ids),
        "untrusted_external_content": True,
    }
    if fragment_ids:
        result["fragment_selection_applied"] = True
        result["selected_fragment_count"] = len(fragment_ids)
    elif result["excerpt_truncated"] is True:
        result["fragment_manifest"] = external_fragment_manifest(fragments, fragment_query)
    linked_sources = safe_linked_sources(source_url.raw_url, html)
    repository_sources = github_repository_file_sources(config, source_url, html)
    if repository_sources:
        observed = {item["url"] for item in linked_sources}
        linked_sources.extend(item for item in repository_sources if item["url"] not in observed)
    if linked_sources:
        result["linked_sources"] = linked_sources
    return result


def fetched_plain_source(
    source_url: SourceUrl,
    content_type: str,
    body: bytes,
    source_id: str,
    fragment_ids: tuple[str, ...],
    fragment_query: str = "",
    fragment_snapshot: list[ExternalFragment] | None = None,
) -> dict[str, object]:
    charset = "utf-8"
    for parameter in content_type.split(";")[1:]:
        name, separator, value = parameter.partition("=")
        if separator and name.strip().casefold() == "charset" and value.strip():
            charset = value.strip().strip('"')
            break
    try:
        text = body.decode(charset, errors="strict")
    except (LookupError, UnicodeDecodeError):
        text = body.decode("utf-8", errors="replace")
    safe_text = scrub_sensitive_text(text)
    excerpt = safe_text[:MAX_EXCERPT_CHARS]
    if not excerpt.strip():
        raise ValueError("external_source_text_missing")
    path = unquote(urlsplit(source_url.raw_url).path).strip("/")
    fragments = build_external_fragments((PageText(page=1, text=safe_text, text_truncated=False),))
    if fragment_snapshot is not None:
        fragment_snapshot.extend(fragments)
    selected_excerpt = selected_external_fragment_excerpt(fragments, fragment_ids) if fragment_ids else excerpt
    result: dict[str, object] = {
        "ok": True,
        "source_id": source_id,
        "source_format": "text",
        "source_content_sha256": hashlib.sha256(body).hexdigest(),
        "title": scrub_sensitive_text(path or source_url.host)[:240],
        "display_url": source_url.display_url,
        "excerpt": selected_excerpt,
        "excerpt_truncated": len(text) > len(excerpt),
        "untrusted_external_content": True,
    }
    if fragment_ids:
        result["fragment_selection_applied"] = True
        result["selected_fragment_count"] = len(fragment_ids)
        result["fragment_spans"] = selected_external_fragment_spans(fragments, fragment_ids)
    elif result["excerpt_truncated"] is True:
        result["fragment_manifest"] = external_fragment_manifest(fragments, fragment_query)
    linked_sources = safe_text_linked_sources(selected_excerpt)
    if linked_sources:
        result["linked_sources"] = linked_sources
    return result


def fetched_source(request: FetchRequest) -> dict[str, object]:
    snapshot_path = Path(os.environ["DOCPIN_EXTERNAL_SNAPSHOT"]) if os.environ.get("DOCPIN_EXTERNAL_SNAPSHOT") else None
    request_digest = hashlib.sha256(request["url"].encode("utf-8")).hexdigest()
    if snapshot_path is not None and request["fragment_ids"]:
        report_stage("extract")
        with snapshot_path.open("rb") as snapshot_file:
            encoded = snapshot_file.read(MAX_FRAGMENT_SNAPSHOT_BYTES + 1)
        if (
            len(encoded) > MAX_FRAGMENT_SNAPSHOT_BYTES
            or hashlib.sha256(encoded).hexdigest() != os.environ.get("DOCPIN_EXTERNAL_SNAPSHOT_SHA256")
        ):
            raise ValueError("external_source_fragment_snapshot_invalid")
        snapshot = json.loads(encoded)
        if not isinstance(snapshot, dict) or snapshot.get("request_sha256") != request_digest:
            raise ValueError("external_source_fragment_snapshot_invalid")
        fragments = external_fragments_from_cache(snapshot.get("fragments"))
        result = snapshot.get("result")
        if not fragments or not isinstance(result, dict) or result.get("ok") is not True:
            raise ValueError("external_source_fragment_snapshot_invalid")
        result["excerpt"] = selected_external_fragment_excerpt(fragments, request["fragment_ids"])
        result.pop("fragment_manifest", None)
        result["fragment_selection_applied"] = True
        result["selected_fragment_count"] = len(request["fragment_ids"])
        result["fragment_spans"] = selected_external_fragment_spans(fragments, request["fragment_ids"])
        if result.get("source_format") == "html":
            result["excerpt_truncated"] = (len(request["fragment_ids"]) < len(fragments)
                                           or len(fragments) == MAX_EXTERNAL_FRAGMENTS)
        if result.get("source_format") != "html":
            result["linked_sources"] = safe_text_linked_sources(result["excerpt"])
        result["timing"] = {"network_ms": 0, "processing_ms": round((time.monotonic() - STARTED_AT) * 1000),
                            "total_ms": round((time.monotonic() - STARTED_AT) * 1000)}
        report_stage("complete")
        return result
    fragment_snapshot: list[ExternalFragment] | None = [] if snapshot_path is not None else None
    config = load_config(load_history=False)
    report_stage("network")
    network_started = time.monotonic()
    source_type, source_url, content_type, body = fetch_url(
        config,
        request["url"],
        "auto",
        total_timeout_seconds=EXTERNAL_NETWORK_TIMEOUT_SECONDS,
        allow_external_text=True,
    )
    plain_title = ""
    if source_type == "html":
        fallback = pubmed_plain_fallback(config, source_url, content_type, body)
        if fallback is not None:
            content_type, body, plain_title = fallback
    network_ms = round((time.monotonic() - network_started) * 1000)
    source_id = "web-" + hashlib.sha256(source_url.raw_url.encode("utf-8")).hexdigest()[:12]
    fragment_query = request.get("fragment_query", "")
    processing_started = time.monotonic()
    match source_type:
        case "html":
            report_stage("extract")
            if content_type.partition(";")[0].strip().casefold() in {"text/plain", "text/x-python", "text/x-script.python"}:
                result: dict[str, object] = fetched_plain_source(
                    source_url,
                    content_type,
                    body,
                    source_id,
                    request["fragment_ids"],
                    fragment_query,
                    fragment_snapshot,
                )
                if plain_title:
                    result["title"] = plain_title
            else:
                result = fetched_html_source(
                    config,
                    source_url,
                    content_type,
                    body,
                    source_id,
                    request["fragment_ids"],
                    fragment_query,
                    fragment_snapshot,
                )
        case "pdf":
            report_stage("parse")
            result = fetched_pdf_source(
                config,
                source_url,
                body,
                source_id,
                request["fragment_ids"],
                fragment_query,
                fragment_snapshot,
            )
        case _:
            raise ValueError("external_source_type_unsupported")
    result["timing"] = {
        "network_ms": network_ms,
        "processing_ms": round((time.monotonic() - processing_started) * 1000),
        "total_ms": round((time.monotonic() - STARTED_AT) * 1000),
    }
    if snapshot_path is not None and fragment_snapshot and result.get("fragment_manifest"):
        encoded = json.dumps({"request_sha256": request_digest, "result": result,
                              "fragments": external_fragments_to_cache(tuple(fragment_snapshot))},
                             ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        if len(encoded) > MAX_FRAGMENT_SNAPSHOT_BYTES:
            raise ValueError("external_source_fragment_snapshot_too_large")
        descriptor = os.open(snapshot_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(descriptor, "wb") as snapshot_file:
            snapshot_file.write(encoded)
        result["_snapshot_sha256"] = hashlib.sha256(encoded).hexdigest()
    report_stage("complete")
    return result


def main() -> int:
    try:
        if os.name == "nt":
            join_kill_on_close_job()
        result = fetched_source(request_from_stdin())
    except AppError as error:
        code = "external_source_fetch_timeout" if error.message == "URL fetch timed out" else "external_source_fetch_rejected"
        result = {
            "ok": False,
            "error": code,
            "stage": CURRENT_STAGE,
            "duration_ms": round((time.monotonic() - STARTED_AT) * 1000),
        }
    except ValueError as error:
        candidate = str(error)
        code = candidate if candidate.startswith("external_source_") and candidate.replace("_", "").isalnum() and len(candidate) <= 96 else "external_source_fetch_failed"
        result = {
            "ok": False,
            "error": code,
            "stage": CURRENT_STAGE,
            "duration_ms": round((time.monotonic() - STARTED_AT) * 1000),
        }
    except (json.JSONDecodeError, UnicodeDecodeError, RuntimeError, OSError):
        result = {
            "ok": False,
            "error": "external_source_fetch_failed",
            "stage": CURRENT_STAGE,
            "duration_ms": round((time.monotonic() - STARTED_AT) * 1000),
        }
    sys.stdout.write(json.dumps(result, ensure_ascii=False))
    return 0 if result.get("ok") is True else 1


if __name__ == "__main__":
    raise SystemExit(main())
