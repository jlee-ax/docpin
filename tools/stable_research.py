"""Synthetic research via the real local queue; only for stable_upgrade_qa.py."""
from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import threading
import urllib.request


def require(test, reason):
    if not test:
        raise RuntimeError(reason)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def read(path):
    return json.loads(path.read_bytes())


def paper():
    content = b"BT /F1 16 Tf 60 700 Td (Study A: 8 of 20.) Tj ET"
    objects = [b"<< /Type /Catalog /Pages 2 0 R >>",
               b"<< /Type /Pages /Count 1 /Kids [3 0 R] >>",
               b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R "
               b"/Resources << /Font << /F1 5 0 R >> >> >>",
               b"<< /Length %d >>\nstream\n" % len(content) + content + b"\nendstream",
               b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    result = b"%PDF-1.4\n"
    offsets = []
    for index, item in enumerate(objects, 1):
        offsets.append(len(result))
        result += b"%d 0 obj\n" % index + item + b"\nendobj\n"
    index = len(result)
    result += b"xref\n0 6\n0000000000 65535 f \n"
    for offset in offsets:
        result += b"%010d 00000 n \n" % offset
    return result + b"trailer\n<< /Size 6 /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % index


class Research:
    """A real claim and receipt, without an account or external inference."""

    ANSWER = r"Study A: \(8/20=2/5\)."

    def __init__(self, home: Path, owner: str):
        self.home = home
        self.data = home / "data"
        self.owner = owner
        self.state = read(home / "installation.json")
        port = self.state["ports"]["app"]
        require(self.state["installation_id"] == owner and port > 18000, "Unexpected QA installation")
        self.url = f"http://127.0.0.1:{port}"
        self.live()

    def call(self, path, body=None):
        file = isinstance(body, bytes)
        headers = {"Origin": self.url, "Content-Type": "application/pdf" if file else "application/json"}
        if body is not None and not file:
            body = json.dumps(body).encode()
        request = urllib.request.Request(self.url + path, data=body, headers=headers)
        with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(request, timeout=15) as response:
            return json.load(response)

    def live(self):
        runtime = self.call("/healthz")["runtime"]
        record = read(self.home / "run/runtime.json")
        require(runtime["installation_id"] == self.owner and runtime["instance_id"] == record["instance_id"]
                and runtime["version"] == record["version"], "Not the isolated app")
        return runtime

    def submit(self, *, followup=False):
        self.live()
        source = self.call("/api/state")["source"]
        if not followup:
            require(source["source_type"] == "empty", "QA must begin with empty research")
            source = self.call("/api/paper?filename=Study-A.pdf", paper())["source"]
        task = "Express this share as a percent." if followup else "What share is reported?"
        body = dict(version=1, created_at=datetime.now(timezone.utc).isoformat(), task=task,
                    selected_text="Study A: 8 of 20.", selection_kind="text", selected_pages=[1], selected_rects=[],
                    page_context=[], document_text="", document_text_truncated=False, source_type="pdf",
                    source_id=source["source_id"], source_name=source["name"], source_url=None,
                    source_url_redacted=False, include_image=False, selected_images=[],
                    image_unavailable_reason=None, chat_mode="quick")
        self.call("/api/request", body)
        claim = self.call("/api/request-claim", {"worker": "docpin-stable-test", "chat_mode": "quick"})
        require(claim["claim_id"] and claim["request"]["payload"]["task"] == body["task"], "Claim was not acquired")
        return {"request_id": claim["request"]["request_id"], "claim_id": claim["claim_id"]}

    def protect(self, claim, attempt):
        finished = threading.Event()
        errors = []

        def keep():
            while not finished.wait(5):
                try:
                    self.call("/api/request-heartbeat", claim)
                except Exception as error:
                    errors.append(type(error).__name__)
                    return

        instance = self.live()
        before = read(self.home / "installation.json")
        thread = threading.Thread(target=keep)
        thread.start()
        try:
            attempt()
        finally:
            finished.set()
            thread.join()
        require(not errors and instance == self.live() and before == read(self.home / "installation.json"),
                "The update interrupted a live claim")
        current = read(self.data / "requests/latest_request.json")
        require(current["status"] == "claimed" and current["claim_id"] == claim["claim_id"], "Claim lost")
        self.call("/api/request-result", {**claim, "status": "processed", "message": self.ANSWER})
        return self.snapshot(claim["request_id"])

    def snapshot(self, rid, *, followup_id=None):
        self.live()
        record = read(self.data / "requests" / (rid + ".json"))
        turn = self.call("/api/chat-turn?request_id=" + rid)
        require(record["status"] == "processed" and turn["status"] == "complete"
                and record["result_message"] == self.ANSWER and turn["assistant_message"] == self.ANSWER,
                "Stored and displayed answers differ")
        requests = list((self.data / "requests").glob("????????T??????Z-????????????.json"))
        expected = {rid}
        if followup_id:
            expected.add(followup_id)
            followup = self.call("/api/chat-turn?request_id=" + followup_id)
            require(followup_id != rid and followup["status"] == "complete"
                    and followup["assistant_message"] == "Study A: 40%.", "Follow-up was lost")
        require({p.stem for p in requests} == expected, "Unexpected duplicate submission")
        require(not self.call("/api/request-claim", {"worker": "duplicate-probe"})["claim_id"],
                "A completed request was dispatched again")
        source = self.call("/api/state")["source"]
        require(source["source_id"] == record["payload"]["source_id"], "PDF source changed")
        state = read(self.data / "state.json")
        upload = self.data / state["file_name"]
        require(upload.is_relative_to(self.data / "uploads") and upload.read_bytes() == paper()
                and state["source_fingerprint"] == sha(paper()), "PDF did not survive")
        aliases = [p for p in (self.data / "uploads").rglob("*") if p.is_file() and p != upload]
        require(any(upload.samefile(p) and p.name == sha(paper()) for p in aliases), "Shared PDF identity changed")
        with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(self.url + "/api/paper", timeout=10) as pdf:
            require(pdf.read() == paper(), "Displayed PDF changed")
        settings = self.call("/api/agent-settings")
        saved = self.data / ".pi-agent-settings.json"
        require(settings["revision"] == 7 and settings["settings"] == read(saved)["settings"]
                and settings["settings"]["modes"]["quick"]["parent"] == "low", "Custom settings changed")
        archive = self.data / "requests" / (rid + ".json")
        return {"request_id": rid, "answer_sha256": sha(self.ANSWER.encode()), "archive_sha256": sha(archive.read_bytes()),
                "pdf_sha256": sha(upload.read_bytes()), "source": source["source_id"], "research_scope": state["research_scope_id"],
                "reclaimable": False, "shared_pdf": True,
                "settings_sha256": sha(saved.read_bytes()), "pi_pin_sha256": sha((self.data / ".pi-agent-runtime.json").read_bytes())}
