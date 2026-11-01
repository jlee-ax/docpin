from __future__ import annotations

from paper_agent.models import Chunk, DocumentBlock, MAX_CHUNK_CHARS, MAX_CHUNKS, MAX_PREVIEW_CHARS, PageText


SECTION_LABELS = {"title", "section_header"}
STRUCTURAL_SINGLETON_LABELS = {"title", "section_header", "caption", "table", "picture", "formula", "equation"}


def chunk_document(pages: tuple[PageText, ...], blocks: tuple[DocumentBlock, ...]) -> tuple[Chunk, ...]:
    if not blocks:
        return chunk_pages(pages)
    chunks: list[Chunk] = []
    section_title = ""
    for block in bounded_blocks(blocks):
        if len(chunks) >= MAX_CHUNKS:
            break
        if block.label in SECTION_LABELS and block.text_preview:
            section_title = block.text_preview
        if not block.text.strip():
            continue
        chunks.append(chunk_for_block(len(chunks) + 1, block, section_title))
    return tuple(chunks) if chunks else chunk_pages(pages)


def bounded_blocks(blocks: tuple[DocumentBlock, ...]) -> tuple[DocumentBlock, ...]:
    if len(blocks) <= MAX_CHUNKS:
        return blocks
    priority_indexes = {
        index
        for index, block in enumerate(blocks)
        if block.label in STRUCTURAL_SINGLETON_LABELS
    }
    priority_indexes = set(sorted(priority_indexes)[:MAX_CHUNKS])
    remaining = MAX_CHUNKS - len(priority_indexes)
    selected_indexes: list[int] = []
    for index, _block in enumerate(blocks):
        if index in priority_indexes:
            continue
        if len(selected_indexes) >= remaining:
            break
        selected_indexes.append(index)
    return tuple(blocks[index] for index in sorted(priority_indexes | set(selected_indexes)))


def chunk_pages(pages: tuple[PageText, ...]) -> tuple[Chunk, ...]:
    chunks: list[Chunk] = []
    current: list[PageText] = []
    current_chars = 0
    for page in pages:
        page_chars = len(page.text)
        if current and current_chars + page_chars > MAX_CHUNK_CHARS:
            chunks.append(chunk_for(len(chunks) + 1, tuple(current)))
            current = []
            current_chars = 0
        current.append(page)
        current_chars += page_chars
        if len(chunks) >= MAX_CHUNKS:
            return tuple(chunks)
    if current and len(chunks) < MAX_CHUNKS:
        chunks.append(chunk_for(len(chunks) + 1, tuple(current)))
    return tuple(chunks)


def chunk_for(index: int, pages: tuple[PageText, ...]) -> Chunk:
    text = "\n\n".join(page.text for page in pages).strip()
    return Chunk(
        chunk_id=f"chunk-{index:04d}",
        page_start=pages[0].page,
        page_end=pages[-1].page,
        char_count=len(text),
        text_preview=text[:MAX_PREVIEW_CHARS],
        text=text,
    )


def chunk_for_block(index: int, block: DocumentBlock, section_title: str) -> Chunk:
    text = block.text.strip()
    if len(text) > MAX_CHUNK_CHARS:
        text = text[:MAX_CHUNK_CHARS].rstrip()
    label = block.label if block.label in STRUCTURAL_SINGLETON_LABELS else block.label or "text"
    return Chunk(
        chunk_id=f"chunk-{index:04d}",
        page_start=block.page,
        page_end=block.page,
        char_count=len(text),
        text_preview=(block.text_preview or text)[:MAX_PREVIEW_CHARS],
        text=text,
        label=label,
        section_title=section_title if label not in {"title", "section_header"} else "",
        bbox=block.bbox,
        source_ref=block.self_ref,
    )
