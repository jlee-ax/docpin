from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from html.parser import HTMLParser
from urllib.parse import urlparse

ATOM = "http://www.w3.org/2005/Atom"
ARXIV = "http://arxiv.org/schemas/atom"
OPEN_SEARCH = "http://a9.com/-/spec/opensearch/1.1/"


class ArxivSearchPage(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.tree = ET.TreeBuilder()
        self.tree.start("document", {})
        self.tags: list[str] = []
        self.nodes = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.nodes += 1
        if self.nodes > 25_000 or len(self.tags) > 64:
            raise ValueError("arXiv search markup exceeds its bound")
        self.tree.start(tag, {key: value or "" for key, value in attrs})
        if tag in {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "param", "source", "track", "wbr"}:
            self.tree.end(tag)
        else:
            self.tags.append(tag)

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.handle_starttag(tag, attrs)
        self.handle_endtag(tag)

    def handle_endtag(self, tag: str) -> None:
        if tag in self.tags:
            while self.tags:
                if self.tree.end(self.tags.pop()).tag == tag:
                    break

    def handle_data(self, data: str) -> None:
        self.tree.data(data)

    def document(self) -> ET.Element:
        while self.tags:
            self.tree.end(self.tags.pop())
        self.tree.end("document")
        return self.tree.close()


def _text(element: ET.Element) -> str:
    return " ".join("".join(element.itertext()).split())


def _class_elements(root: ET.Element, name: str) -> list[ET.Element]:
    return [element for element in root.iter() if name in element.get("class", "").split()]


def arxiv_page_feed(body: bytes, requested_id: str = "") -> bytes:
    parser = ArxivSearchPage()
    parser.feed(body.decode("utf-8"))
    root = parser.document()
    feed = ET.Element(f"{{{ATOM}}}feed")
    if requested_id:
        meta = {item.get("name"): item.get("content", "") for item in root.iter("meta")}
        title = root.find(".//title")
        match = re.match(r"^\[([^\]]+)\]", _text(title)) if title is not None else None
        identifier = match.group(1) if match else ""
        base = re.sub(r"v[1-9]\d*$", "", identifier)
        if identifier == base:
            pinned = {
                urlparse(link.get("href", "")).path.removeprefix("/pdf/")
                for link in _class_elements(root, "download-pdf")
                if urlparse(link.get("href", "")).path.startswith(f"/pdf/{base}v")
            }
            if len(pinned) == 1:
                identifier = pinned.pop()
        if (
            not identifier or base != meta.get("citation_arxiv_id")
            or (requested_id != identifier and requested_id != base)
            or not meta.get("citation_title")
        ):
            raise ValueError("arXiv paper identity could not be verified")
        entry = ET.SubElement(feed, f"{{{ATOM}}}entry")
        for name, value in (
            ("id", f"https://arxiv.org/abs/{identifier}"),
            ("title", meta["citation_title"]),
            ("summary", meta.get("citation_abstract", "")),
            ("published", meta.get("citation_date", "").replace("/", "-")),
        ):
            ET.SubElement(entry, f"{{{ATOM}}}{name}").text = value
        for item in root.iter("meta"):
            if item.get("name") == "citation_author":
                author = ET.SubElement(entry, f"{{{ATOM}}}author")
                ET.SubElement(author, f"{{{ATOM}}}name").text = item.get("content", "")
        total = 1
    else:
        heading = " ".join(_text(item) for item in root.iter("h1"))
        count = re.search(r"Showing\s+[\d,]+\D+[\d,]+\s+of\s+([\d,]+)\s+results?", heading)
        rows = _class_elements(root, "arxiv-result")
        if count is None:
            if rows or "Sorry, your query" not in _text(root) or "produced no results" not in _text(root):
                raise ValueError("arXiv returned unrecognized search markup")
            total = 0
        else:
            total = int(count.group(1).replace(",", ""))
            if total and not rows:
                raise ValueError("arXiv search results are missing")
        for row in rows[:10]:
            abstracts = _class_elements(row, "abstract-full")
            titles = _class_elements(row, "title")
            links = _class_elements(row, "list-title")
            if len(abstracts) != 1 or len(titles) != 1 or not links:
                raise ValueError("arXiv search result is incomplete")
            identifier = abstracts[0].get("id", "").removesuffix("-abstract-full")
            base = re.sub(r"v[1-9]\d*$", "", identifier)
            hrefs = [urlparse(link.get("href", "")) for link in links[0].iter("a")]
            if identifier == base or not any(
                url.scheme == "https" and url.netloc == "arxiv.org" and url.path == f"/abs/{base}"
                for url in hrefs
            ):
                raise ValueError("arXiv search result identity does not match")
            for parent in abstracts[0].iter():
                for child in list(parent):
                    if child.tag in {"a", "script", "style"}:
                        parent.remove(child)
            entry = ET.SubElement(feed, f"{{{ATOM}}}entry")
            announced = re.search(r"originally announced\s+\w+\s+(\d{4})", _text(row))
            for name, value in (
                ("id", f"https://arxiv.org/abs/{identifier}"),
                ("title", _text(titles[0])),
                ("summary", _text(abstracts[0])),
                ("published", announced.group(1) if announced else ""),
            ):
                ET.SubElement(entry, f"{{{ATOM}}}{name}").text = value
            for authors in _class_elements(row, "authors"):
                for link in authors.iter("a"):
                    author = ET.SubElement(entry, f"{{{ATOM}}}author")
                    ET.SubElement(author, f"{{{ATOM}}}name").text = _text(link)
            for category in _class_elements(row, "tag"):
                ET.SubElement(entry, f"{{{ATOM}}}category", {"term": _text(category)})
            categories = _class_elements(row, "tag")
            if categories:
                ET.SubElement(entry, f"{{{ARXIV}}}primary_category", {"term": _text(categories[0])})
    ET.SubElement(feed, f"{{{OPEN_SEARCH}}}totalResults").text = str(total)
    return ET.tostring(feed, encoding="utf-8")
