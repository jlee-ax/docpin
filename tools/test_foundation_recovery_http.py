"""Owner, foreground, and persistence checks for the legacy Foundation retry."""
import json
from http.client import HTTPConnection
from urllib.parse import urlsplit

import server


class LegacyRetryHTTP:
    """Uses the same temporary HTTP server and v0.1.39 fixture as FoundationRecovery."""

    def operator_post(self, request, *, token=None, origin=None):
        url = urlsplit(self.base)
        headers = {"Content-Type": "application/json"}
        if token:
            headers["Authorization"] = "Bearer " + token
        if origin is not None:
            headers["Origin"] = origin
        connection = HTTPConnection(url.hostname, url.port, timeout=5)
        try:
            body = json.dumps({"action": "retry_failed_author", **request})
            connection.request("POST", "/api/history/foundations", body=body, headers=headers)
            response = connection.getresponse()
            return response.status, json.loads(response.read())
        finally:
            connection.close()

    def test_retry_requires_owner_and_allowed_origin(self):
        request = self.legacy()
        before = self.path.read_bytes()
        cases = [(None, self.base, 401), ("incorrect", self.base, 401),
                 ("synthetic-owner", "https://unrelated.invalid", 403),
                 ("synthetic-owner", "null", 403)]
        for token, origin, expected_status in cases:
            with self.subTest(token=token, origin=origin):
                status, _ = self.operator_post(request, token=token, origin=origin)
                self.assertEqual(status, expected_status)
                self.assertEqual(self.path.read_bytes(), before)

    def test_legacy_retry_requires_matching_profile_but_can_reserve_during_foreground_work(self):
        request = self.legacy()
        before = self.path.read_bytes()
        saved = self.state()["job"]
        profile = self.settings["modes"]["background"]
        for container, key in ((self.settings, "model"), (profile, "knowledge"), (profile, "review")):
            old_value = container[key]
            container[key] = "different"
            try:
                self.assertFalse(self.post("retry_failed_author", **request)["accepted"])
                self.assertEqual(self.path.read_bytes(), before)
            finally:
                container[key] = old_value

        self.eligible.side_effect = lambda config: not server.foreground_request_pending(config)
        server.atomic_write_json(self.cfg.latest_request_path, {"status": "queued"})
        status, accepted = self.operator_post(request, token="synthetic-owner", origin=self.base)
        self.assertEqual((status, accepted), (200, {"ok": True, "accepted": True}))
        scheduled = self.state()
        self.assertEqual(scheduled["job"]["status"], "deferred")
        for key in ("input_hash", "packets", "config", "inputs", "spent"):
            self.assertEqual(scheduled["job"][key], saved[key])
        for pending in ("queued", "claimed"):
            with self.subTest(pending=pending):
                server.atomic_write_json(self.cfg.latest_request_path, {"status": pending})
                self.assertIsNone(self.claim())
                self.assertEqual(self.state(), scheduled)
        self.assertFalse(self.post("retry_failed_author", **request)["accepted"])
        self.assertEqual(self.state(), scheduled)
        self.cfg.latest_request_path.unlink()
        self.assertEqual(self.claim()["input_hash"], saved["input_hash"])
