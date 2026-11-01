from __future__ import annotations

import base64
import binascii
import http.client
import ipaddress
import json
import mimetypes
import socket
import ssl
import threading
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass, replace
from contextlib import nullcontext
from pathlib import Path
from urllib.parse import urlparse

from paper_agent.models import MAX_PDF_PAGES, ParsedDocument, PreparePhase
from paper_agent.parsers.docling_document import parsed_document_from_docling
from paper_agent.parsers.docling_windows import MAX_DOCUMENT_BYTES, WINDOW_PAGES, merge_window_documents, read_window, window_document, write_window
from paper_agent.storage import atomic_write_bytes

MAX_DOCLING_INPUT_BYTES = 80 * 1024 * 1024
MAX_DOCLING_RESPONSE_BYTES = 16 * 1024 * 1024
MAX_DOCLING_PAGE_RESPONSE_BYTES = 4 * 1024 * 1024
MAX_VISUAL_IMAGE_BYTES = 2 * 1024 * 1024
MAX_VISUAL_IMAGE_PIXELS = 4_000_000
DOCLING_SEMAPHORE = threading.BoundedSemaphore(1)
DoclingProgress = Callable[[PreparePhase], None]


class DoclingResponseTooLargeError(Exception):
    pass


@dataclass(frozen=True, slots=True)
class DoclingConfig:
    base_url: str
    api_key: str
    timeout_seconds: float
    formula_enrichment: bool = False
    visual_enrichment: bool = False
    require_enrichments: bool = False
    chart_extraction: bool = False
    visual_evidence: bool = False
    visual_scale: float = 2.0
    code_formula_preset: str = "default"
    picture_description_preset: str = "default"

    @property
    def parser_id(self) -> str:
        features: list[str] = []
        if self.formula_enrichment:
            features.append("formula")
        if self.visual_enrichment:
            features.append("picture")
        if self.chart_extraction:
            features.append("chart")
        base = "docling_visual_v2" if self.visual_evidence else "docling_v1"
        return base if not features else base + "_" + "_".join(features)


@dataclass(frozen=True, slots=True)
class DoclingParseResult:
    document: ParsedDocument | None
    error_code: str | None


@dataclass(frozen=True, slots=True)
class DoclingVisualResult:
    image: bytes | None
    width: int
    height: int
    error_code: str | None
    pixel_scale: float | None = None


@dataclass(frozen=True, slots=True)
class ValidatedDoclingUrl:
    scheme: str
    host: str
    port: int
    connect_host: str

    @property
    def endpoint_path(self) -> str:
        return "/v1/convert/file/async"

    def status_path(self, task_id: str) -> str:
        return f"/v1/status/poll/{task_id}"

    def result_path(self, task_id: str) -> str:
        return f"/v1/result/{task_id}"


class PinnedHTTPConnection(http.client.HTTPConnection):
    def __init__(self, host: str, port: int, connect_host: str, timeout: float) -> None:
        super().__init__(host, port, timeout=timeout)
        self._connect_host = connect_host

    def connect(self) -> None:
        self.sock = socket.create_connection((self._connect_host, self.port), self.timeout)


class PinnedHTTPSConnection(http.client.HTTPSConnection):
    def __init__(self, host: str, port: int, connect_host: str, timeout: float) -> None:
        super().__init__(host, port, timeout=timeout, context=ssl.create_default_context())
        self._connect_host = connect_host

    def connect(self) -> None:
        raw_sock = socket.create_connection((self._connect_host, self.port), self.timeout)
        self.sock = self._context.wrap_socket(raw_sock, server_hostname=self.host)


class DoclingAdapter:
    name = "docling_unavailable"

    def __init__(self, config: DoclingConfig | None = None) -> None:
        self.config = config

    def parse(self, cache_path: Path) -> ParsedDocument | None:
        return None

    def parse_pdf(self, pdf_path: Path, source_id: str, progress: DoclingProgress | None = None, *, page_count: int = 0, checkpoint_dir: Path | None = None, still_current: Callable[[], bool] | None = None, reserve_storage=None) -> DoclingParseResult:
        if self.config is None:
            return DoclingParseResult(None, "docling_unavailable")
        if page_count > 200 and checkpoint_dir is not None:
            return self._parse_windowed_pdf(pdf_path, source_id, page_count, checkpoint_dir, progress, still_current, reserve_storage)
        if not DOCLING_SEMAPHORE.acquire(blocking=False):
            return DoclingParseResult(None, "docling_busy")
        try:
            return self._parse_pdf_locked(pdf_path, source_id, progress)
        finally:
            DOCLING_SEMAPHORE.release()

    def _parse_windowed_pdf(self, pdf_path, source_id, page_count, checkpoint_dir, progress, still_current, reserve_storage):
        if type(page_count) is not int or not 1 <= page_count <= MAX_PDF_PAGES:
            return DoclingParseResult(None, "docling_page_count_invalid")
        try:
            endpoint = validate_docling_base_url(self.config.base_url)
            if not 0 < pdf_path.stat().st_size <= MAX_DOCLING_INPUT_BYTES:
                return DoclingParseResult(None, "docling_input_too_large")
            parts = []
            total_bytes = 0
            for start in range(1, page_count + 1, WINDOW_PAGES):
                if still_current and not still_current():
                    return DoclingParseResult(None, "docling_source_stale")
                end = min(page_count, start + WINDOW_PAGES - 1)
                final_window = end == page_count
                path = checkpoint_dir / f"{start:05d}-{end:05d}{'-tail' if final_window else ''}.json"
                raw = read_window(path, start, end)
                if raw is None:
                    if not DOCLING_SEMAPHORE.acquire(blocking=False):
                        return DoclingParseResult(None, "docling_busy")
                    try:
                        raw = read_window(path, start, end)
                        if raw is None:
                            emit_docling_progress(progress, "parser_submitted")
                            bounded = replace(self.config, timeout_seconds=min(180, self.config.timeout_seconds))
                            body, content_type = multipart_body(pdf_path, safe_pdf_name(source_id), bounded, (start, MAX_PDF_PAGES + 1 if final_window else end))
                            raw = DoclingAdapter(bounded).fetch_docling_task(body, content_type, endpoint, MAX_DOCLING_RESPONSE_BYTES, progress, task_path=path.with_suffix(".task"))
                            if isinstance(raw, DoclingParseResult):
                                return raw
                            with reserve_storage(len(raw)) if reserve_storage else nullcontext():
                                write_window(path, raw, start, end)
                            path.with_suffix(".task").unlink(missing_ok=True)
                    finally:
                        DOCLING_SEMAPHORE.release()
                    time.sleep(0.05)
                total_bytes += len(raw)
                if total_bytes > MAX_DOCUMENT_BYTES:
                    return DoclingParseResult(None, "docling_response_too_large")
                parts.append(window_document(raw, start, end))
            document = parsed_document_from_docling(merge_window_documents(parts), self.config.parser_id)
            if document is None:
                return DoclingParseResult(None, "docling_no_text")
            if document.full_structure is not None:
                document.full_structure["page_count"] = page_count
                document.full_structure["coverage"] = {"complete": True, "page_count": page_count, "window_pages": WINDOW_PAGES}
            emit_docling_progress(progress, "structure_normalized")
            return DoclingParseResult(document, None)
        except (OSError, ValueError, TypeError, AttributeError):
            return DoclingParseResult(None, "docling_response_invalid")

    def parse_external_pdf(self, pdf_path: Path, source_id: str) -> DoclingParseResult:
        if self.config is None:
            return DoclingParseResult(None, "docling_unavailable")
        if not DOCLING_SEMAPHORE.acquire(blocking=False):
            return DoclingParseResult(None, "docling_busy")
        try:
            result = self._parse_external_pdf_locked(pdf_path, source_id)
            if result.document is not None:
                return result
            if result.error_code not in {
                "docling_conversion_failed",
                "docling_no_text",
                "docling_response_invalid",
            }:
                return result
            return self._parse_pdf_locked(pdf_path, source_id, None)
        finally:
            DOCLING_SEMAPHORE.release()

    def _parse_external_pdf_locked(self, pdf_path: Path, source_id: str) -> DoclingParseResult:
        try:
            endpoint = validate_docling_base_url(self.config.base_url)
            size = pdf_path.stat().st_size
        except ValueError:
            return DoclingParseResult(None, "docling_host_not_private")
        except OSError:
            return DoclingParseResult(None, "docling_source_not_app_owned")
        if size <= 0 or size > MAX_DOCLING_INPUT_BYTES:
            return DoclingParseResult(None, "docling_input_too_large")
        body, content_type = external_text_multipart_body(pdf_path, safe_pdf_name(source_id))
        raw = self.fetch_docling_task(body, content_type, endpoint, MAX_DOCLING_RESPONSE_BYTES)
        if isinstance(raw, DoclingParseResult):
            return raw
        return parse_docling_response(raw, "docling_external_text_v1")

    def _parse_pdf_locked(self, pdf_path: Path, source_id: str, progress: DoclingProgress | None) -> DoclingParseResult:
        try:
            endpoint = validate_docling_base_url(self.config.base_url)
        except ValueError:
            return DoclingParseResult(None, "docling_host_not_private")
        try:
            size = pdf_path.stat().st_size
        except OSError:
            return DoclingParseResult(None, "docling_source_not_app_owned")
        if size <= 0 or size > MAX_DOCLING_INPUT_BYTES:
            return DoclingParseResult(None, "docling_input_too_large")
        emit_docling_progress(progress, "parser_submitted")
        raw = self.fetch_docling_json(pdf_path, source_id, endpoint, progress)
        if isinstance(raw, DoclingParseResult):
            return raw
        result = parse_docling_response(raw, self.config.parser_id)
        if result.document is not None:
            emit_docling_progress(progress, "structure_normalized")
        return result

    def fetch_docling_json(
        self,
        pdf_path: Path,
        source_id: str,
        endpoint: ValidatedDoclingUrl,
        progress: DoclingProgress | None = None,
    ) -> bytes | DoclingParseResult:
        body, content_type = multipart_body(pdf_path, safe_pdf_name(source_id), self.config)
        return self.fetch_docling_task(body, content_type, endpoint, MAX_DOCLING_RESPONSE_BYTES, progress)

    def render_page_image(self, pdf_path: Path, source_id: str, page: int, *, still_current: Callable[[], bool] | None = None) -> DoclingVisualResult:
        if self.config is None or not self.config.visual_evidence:
            return DoclingVisualResult(None, 0, 0, "docling_visual_unavailable")
        if type(page) is not int or page < 1 or page > MAX_PDF_PAGES:
            return DoclingVisualResult(None, 0, 0, "docling_visual_page_invalid")
        if not DOCLING_SEMAPHORE.acquire(timeout=self.config.timeout_seconds):
            return DoclingVisualResult(None, 0, 0, "docling_busy")
        try:
            endpoint = validate_docling_base_url(self.config.base_url)
            size = pdf_path.stat().st_size
            if size <= 0 or size > MAX_DOCLING_INPUT_BYTES:
                return DoclingVisualResult(None, 0, 0, "docling_input_too_large")
            scales = (2.0, 1.5) if self.config.visual_scale == 2.0 else (self.config.visual_scale,)
            for scale in scales:
                if still_current is not None and not still_current():
                    return DoclingVisualResult(None, 0, 0, "docling_source_stale")
                body, content_type = page_image_multipart_body(pdf_path, safe_pdf_name(source_id), page, scale)
                raw = self.fetch_docling_task(body, content_type, endpoint, MAX_DOCLING_PAGE_RESPONSE_BYTES)
                result = (DoclingVisualResult(None, 0, 0, raw.error_code)
                          if isinstance(raw, DoclingParseResult) else page_image_from_response(raw, page))
                if result.image is not None:
                    return replace(result, pixel_scale=scale)
                if result.error_code not in {"docling_visual_too_large", "docling_response_too_large"}:
                    return result
            return result
        except (OSError, ValueError):
            return DoclingVisualResult(None, 0, 0, "docling_visual_unavailable")
        finally:
            DOCLING_SEMAPHORE.release()

    def fetch_docling_task(
        self,
        body: bytes,
        content_type: str,
        endpoint: ValidatedDoclingUrl,
        result_cap: int,
        progress: DoclingProgress | None = None,
        *,
        task_path: Path | None = None,
    ) -> bytes | DoclingParseResult:
        try:
            task_id = ""
            if task_path is not None and task_path.exists():
                task_id = task_id_from_response(task_path.read_bytes()[:16384])
            if not task_id:
                submit_status, submit_body = request_docling(
                    endpoint,
                    self.config.timeout_seconds,
                    "POST",
                    endpoint.endpoint_path,
                    body,
                    self.headers(content_type),
                    16 * 1024,
                )
                submit_error = docling_http_error(submit_status)
                if submit_error:
                    return DoclingParseResult(None, submit_error)
                task_id = task_id_from_response(submit_body)
                if not task_id:
                    return DoclingParseResult(None, "docling_response_invalid")
                if task_path is not None:
                    atomic_write_bytes(task_path, json.dumps({"task_id": task_id}).encode())
            emit_docling_progress(progress, "parser_running")
            deadline = time.monotonic() + self.config.timeout_seconds
            while time.monotonic() < deadline:
                status_code, status_body = request_docling(
                    endpoint,
                    self.config.timeout_seconds,
                    "GET",
                    endpoint.status_path(task_id),
                    None,
                    self.headers(""),
                    16 * 1024,
                )
                status_error = docling_http_error(status_code)
                if status_error:
                    if status_code == 404 and task_path is not None:
                        task_path.unlink(missing_ok=True)
                    return DoclingParseResult(None, status_error)
                task_status = task_status_from_response(status_body)
                if task_status == "success":
                    result_status, result_body = request_docling(
                        endpoint,
                        self.config.timeout_seconds,
                        "GET",
                        endpoint.result_path(task_id),
                        None,
                        self.headers(""),
                        result_cap,
                    )
                    result_error = docling_http_error(result_status)
                    return DoclingParseResult(None, result_error) if result_error else result_body
                if task_status == "failure":
                    if task_path is not None:
                        task_path.unlink(missing_ok=True)
                    error_code = "docling_enrichment_failed" if self.config.require_enrichments else "docling_conversion_failed"
                    return DoclingParseResult(None, error_code)
                if task_status not in {"pending", "started"}:
                    return DoclingParseResult(None, "docling_response_invalid")
                time.sleep(min(0.25, max(0.0, deadline - time.monotonic())))
            return DoclingParseResult(None, "docling_timeout")
        except DoclingResponseTooLargeError:
            return DoclingParseResult(None, "docling_response_too_large")
        except TimeoutError:
            return DoclingParseResult(None, "docling_timeout")
        except (OSError, http.client.HTTPException):
            return DoclingParseResult(None, "docling_unavailable")

    def headers(self, content_type: str) -> dict[str, str]:
        headers = {"Accept": "application/json"}
        if content_type:
            headers["Content-Type"] = content_type
        if self.config and self.config.api_key:
            headers["X-Api-Key"] = self.config.api_key
        return headers


def emit_docling_progress(progress: DoclingProgress | None, phase: PreparePhase) -> None:
    if progress is not None:
        progress(phase)


def parse_docling_response(raw: bytes, parser_id: str = "docling_v1") -> DoclingParseResult:
    try:
        value = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return DoclingParseResult(None, "docling_response_invalid")
    if not isinstance(value, dict):
        return DoclingParseResult(None, "docling_response_invalid")
    status = value.get("status")
    if isinstance(status, str) and status.lower() == "failure":
        return DoclingParseResult(None, "docling_conversion_failed")
    document = parsed_document_from_docling(value, parser_id)
    if document is None:
        return DoclingParseResult(None, "docling_no_text")
    return DoclingParseResult(document, None)


def docling_connection(endpoint: ValidatedDoclingUrl, timeout: float) -> http.client.HTTPConnection:
    if endpoint.scheme == "https":
        return PinnedHTTPSConnection(endpoint.host, endpoint.port, endpoint.connect_host, timeout)
    return PinnedHTTPConnection(endpoint.host, endpoint.port, endpoint.connect_host, timeout)


def request_docling(
    endpoint: ValidatedDoclingUrl,
    timeout: float,
    method: str,
    path: str,
    body: bytes | None,
    headers: dict[str, str],
    cap: int,
) -> tuple[int, bytes]:
    connection = docling_connection(endpoint, timeout)
    try:
        connection.request(method, path, body=body, headers=headers)
        response = connection.getresponse()
        try:
            return response.status, read_capped(response, cap)
        except DoclingResponseTooLargeError:
            if docling_http_error(response.status):
                return response.status, b""
            raise
    finally:
        connection.close()


def docling_http_error(status: int) -> str | None:
    if status in {301, 302, 303, 307, 308}:
        return "docling_redirect_blocked"
    if status < 200 or status >= 300:
        return "docling_http_error"
    return None


def task_id_from_response(raw: bytes) -> str:
    value = bounded_json_object(raw)
    task_id = value.get("task_id") if value else None
    if not isinstance(task_id, str):
        return ""
    try:
        return str(uuid.UUID(task_id))
    except ValueError:
        return ""


def task_status_from_response(raw: bytes) -> str:
    value = bounded_json_object(raw)
    status = value.get("task_status") if value else None
    return status.lower() if isinstance(status, str) else ""


def bounded_json_object(raw: bytes) -> dict[str, object] | None:
    try:
        value = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return None
    return value if isinstance(value, dict) else None


def validate_docling_base_url(raw_url: str) -> ValidatedDoclingUrl:
    parsed = urlparse(raw_url)
    if parsed.scheme not in {"http", "https"}:
        raise ValueError("Docling URL must use http or https")
    if not parsed.hostname or parsed.username or parsed.password or parsed.path not in {"", "/"} or parsed.query or parsed.fragment:
        raise ValueError("Docling URL must be an origin without credentials, path, query, or fragment")
    port = parsed.port or (443 if parsed.scheme == "https" else 80)
    connect_hosts = private_docling_connect_hosts(parsed.hostname, port)
    if not connect_hosts:
        raise ValueError("Docling host must resolve privately")
    return ValidatedDoclingUrl(scheme=parsed.scheme, host=parsed.hostname, port=port, connect_host=connect_hosts[0])


def private_docling_connect_hosts(host: str, port: int) -> tuple[str, ...]:
    try:
        addresses = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except socket.gaierror:
        return ()
    candidates = {item[4][0] for item in addresses}
    if not candidates:
        return ()
    for address in candidates:
        ip = ipaddress.ip_address(address)
        if not (ip.is_loopback or ip.is_private or ip.is_link_local):
            return ()
    return tuple(sorted(candidates))


def read_capped(response: http.client.HTTPResponse, cap: int) -> bytes:
    data = response.read(cap + 1)
    if len(data) > cap:
        raise DoclingResponseTooLargeError
    return data


def safe_pdf_name(source_id: str) -> str:
    cleaned = "".join(char if char.isalnum() or char in "._-" else "-" for char in source_id).strip(".-")
    return f"{cleaned or 'source'}.pdf"


def multipart_body(pdf_path: Path, filename: str, config: DoclingConfig | None = None, page_range: tuple[int, int] | None = None) -> tuple[bytes, str]:
    fields = [
        ("to_formats", "json"),
        ("image_export_mode", "placeholder"),
        ("include_images", "false"),
        ("include_page_images", "false"),
    ]
    if config is not None:
        fields.extend(
            [
                ("do_formula_enrichment", bool_text(config.formula_enrichment)),
                ("do_picture_description", bool_text(config.visual_enrichment)),
                ("do_chart_extraction", bool_text(config.chart_extraction)),
            ]
        )
        if config.formula_enrichment:
            fields.append(("code_formula_preset", config.code_formula_preset))
        if config.visual_enrichment:
            fields.append(("picture_description_preset", config.picture_description_preset))
    if page_range is not None:
        if config is None or not 1 <= page_range[0] <= MAX_PDF_PAGES or not page_range[0] <= page_range[1] <= MAX_PDF_PAGES + 1:
            raise ValueError("document page range is invalid")
        fields.extend([("page_range", str(page_range[0])), ("page_range", str(page_range[1])), ("document_timeout", str(max(1, config.timeout_seconds - 10)))])
    return multipart_form_body(pdf_path, filename, fields)


def external_text_multipart_body(pdf_path: Path, filename: str) -> tuple[bytes, str]:
    return multipart_form_body(
        pdf_path,
        filename,
        [
            ("to_formats", "json"),
            ("image_export_mode", "placeholder"),
            ("include_images", "false"),
            ("include_page_images", "false"),
            ("do_ocr", "false"),
            ("do_table_structure", "false"),
            ("do_formula_enrichment", "false"),
            ("do_picture_description", "false"),
            ("do_chart_extraction", "false"),
        ],
    )


def page_image_multipart_body(pdf_path: Path, filename: str, page: int, scale: float) -> tuple[bytes, str]:
    if (type(page) is not int or page < 1 or page > MAX_PDF_PAGES
            or type(scale) not in (int, float) or not 0.5 <= scale <= 2.0):
        raise ValueError("visual page request is invalid")
    return multipart_form_body(
        pdf_path,
        filename,
        [
            ("to_formats", "json"),
            ("image_export_mode", "embedded"),
            ("include_images", "false"),
            ("include_page_images", "true"),
            ("images_scale", f"{scale:.17g}"),
            ("page_range", str(page)),
            ("page_range", str(page)),
            ("do_ocr", "false"),
            ("do_table_structure", "false"),
            ("do_formula_enrichment", "false"),
            ("do_picture_description", "false"),
            ("do_chart_extraction", "false"),
        ],
    )


def multipart_form_body(pdf_path: Path, filename: str, fields: list[tuple[str, str]]) -> tuple[bytes, str]:
    boundary = f"----pdf-annotation-{uuid.uuid4().hex}"
    content_type = mimetypes.guess_type(filename)[0] or "application/pdf"
    with pdf_path.open("rb") as file:
        pdf_bytes = file.read(MAX_DOCLING_INPUT_BYTES + 1)
    if len(pdf_bytes) > MAX_DOCLING_INPUT_BYTES:
        return b"", f"multipart/form-data; boundary={boundary}"
    parts: list[bytes] = [
        f"--{boundary}\r\n".encode("ascii"),
        f'Content-Disposition: form-data; name="files"; filename="{filename}"\r\n'.encode("ascii"),
        f"Content-Type: {content_type}\r\n\r\n".encode("ascii"),
        pdf_bytes,
        b"\r\n",
    ]
    for name, value in fields:
        parts.extend(
            [
                f"--{boundary}\r\n".encode("ascii"),
                f'Content-Disposition: form-data; name="{name}"\r\n\r\n'.encode("ascii"),
                value.encode("ascii"),
                b"\r\n",
            ]
        )
    parts.append(f"--{boundary}--\r\n".encode("ascii"))
    return b"".join(parts), f"multipart/form-data; boundary={boundary}"


def bool_text(value: bool) -> str:
    return "true" if value else "false"


def page_image_from_response(raw: bytes, page: int) -> DoclingVisualResult:
    value = bounded_json_object(raw)
    document = value.get("document") if value else None
    json_content = document.get("json_content") if isinstance(document, dict) else None
    pages = json_content.get("pages") if isinstance(json_content, dict) else None
    page_data = pages.get(str(page)) if isinstance(pages, dict) else None
    image = page_data.get("image") if isinstance(page_data, dict) else None
    uri = image.get("uri") if isinstance(image, dict) else None
    prefix = "data:image/png;base64,"
    if not isinstance(uri, str) or not uri.startswith(prefix):
        return DoclingVisualResult(None, 0, 0, "docling_visual_response_invalid")
    encoded = uri[len(prefix) :]
    if len(encoded) > (MAX_VISUAL_IMAGE_BYTES * 4 // 3) + 8:
        return DoclingVisualResult(None, 0, 0, "docling_visual_too_large")
    try:
        body = base64.b64decode(encoded, validate=True)
    except (ValueError, binascii.Error):
        return DoclingVisualResult(None, 0, 0, "docling_visual_response_invalid")
    if not body or len(body) > MAX_VISUAL_IMAGE_BYTES:
        return DoclingVisualResult(None, 0, 0, "docling_visual_too_large")
    dimensions = png_dimensions(body)
    if dimensions is None:
        return DoclingVisualResult(None, 0, 0, "docling_visual_response_invalid")
    width, height = dimensions
    if width * height > MAX_VISUAL_IMAGE_PIXELS:
        return DoclingVisualResult(None, 0, 0, "docling_visual_too_large")
    return DoclingVisualResult(body, width, height, None)


def png_dimensions(body: bytes) -> tuple[int, int] | None:
    if (
        len(body) < 45
        or body[:8] != b"\x89PNG\r\n\x1a\n"
        or body[8:12] != b"\x00\x00\x00\r"
        or body[12:16] != b"IHDR"
        or body[-12:] != b"\x00\x00\x00\x00IEND\xaeB`\x82"
    ):
        return None
    width = int.from_bytes(body[16:20], "big")
    height = int.from_bytes(body[20:24], "big")
    if width < 1 or height < 1:
        return None
    return width, height
