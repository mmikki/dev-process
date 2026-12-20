"""Both scripts try a read again when GitHub's API answers a server error
or the connection is lost, and give up after a few tries; a write is
tried once."""

import contextlib
import io
import sys
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest import mock

root = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(root / "evidence"))
sys.path.insert(0, str(root / "settings"))
import pack  # noqa: E402
import watch_settings  # noqa: E402


class Answer(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def error(code):
    return urllib.error.HTTPError("https://api", code, "Service Unavailable", {}, io.BytesIO(b""))


def ok():
    return Answer(b'{"ok": true}')


def attempts(module, answers, retry=True):
    """fetch() against a list of answers; the result or the exception, and
    how many tries and waits it took."""
    calls, waits = [], []

    def urlopen(req, timeout):
        calls.append(req)
        answer = answers[len(calls) - 1]
        if isinstance(answer, Exception):
            raise answer
        return answer

    req = urllib.request.Request("https://api/x")
    with (
        mock.patch.object(module.urllib.request, "urlopen", urlopen),
        mock.patch.object(module.time, "sleep", waits.append),
        contextlib.redirect_stderr(io.StringIO()),
    ):
        try:
            result = module.fetch(req, retry)
        except Exception as e:
            result = e
    return result, len(calls), waits


class Retries(unittest.TestCase):
    def test_a_server_error_is_tried_again(self):
        for module in (pack, watch_settings):
            result, tries, waits = attempts(module, [error(503), error(502), ok()])
            self.assertEqual(result, {"ok": True})
            self.assertEqual((tries, waits), (3, [2, 5]))

    def test_a_lost_connection_is_tried_again(self):
        result, tries, _ = attempts(pack, [urllib.error.URLError("reset"), TimeoutError(), ok()])
        self.assertEqual(result, {"ok": True})
        self.assertEqual(tries, 3)

    def test_it_gives_up_after_four_tries(self):
        result, tries, waits = attempts(pack, [error(503)] * 4)
        self.assertIsInstance(result, urllib.error.HTTPError)
        self.assertEqual((tries, waits), (4, [2, 5, 10]))

    def test_a_client_error_is_not_tried_again(self):
        result, tries, _ = attempts(watch_settings, [error(404), ok()])
        self.assertEqual(result.code, 404)
        self.assertEqual(tries, 1)

    def test_a_write_is_tried_once(self):
        result, tries, _ = attempts(pack, [error(503), ok()], retry=False)
        self.assertEqual(result.code, 503)
        self.assertEqual(tries, 1)

    def test_the_pack_retries_reads_and_graphql_not_writes(self):
        seen = []
        with mock.patch.object(pack, "fetch", lambda req, retry: seen.append((req.get_method(), retry)) or {}):
            pack.request("GET", "/x", "t")
            pack.request("POST", "/graphql", "t", {"query": ""})
            pack.request("POST", "/repos/o/r/statuses/abc", "t", {})
            pack.request("PATCH", "/repos/o/r/issues/comments/1", "t", {})
        self.assertEqual(seen, [("GET", True), ("POST", True), ("POST", False), ("PATCH", False)])

    def test_a_hidden_setting_is_still_hidden_after_no_retry(self):
        with mock.patch.object(watch_settings, "fetch", side_effect=error(403)):
            with self.assertRaises(watch_settings.Hidden):
                watch_settings.get("/x", "t")


if __name__ == "__main__":
    unittest.main()
