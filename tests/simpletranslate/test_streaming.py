"""Incremental parser, accounting and request scheduling regressions. No external requests."""
from io import BytesIO
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from urllib.error import HTTPError

from simpletranslate import api, settings
from simpletranslate.library import Library
from simpletranslate.streaming import Cancellation, Problem, Stream, prefix
from simpletranslate.syntax import Passages
from simpletranslate.text import Book, Passage


class StreamTest(unittest.TestCase):
    def test_cancel_during_wait_for_headers(self):
        from concurrent.futures import ThreadPoolExecutor
        from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
        from threading import Event, Thread
        from simpletranslate.streaming import Cancelled

        received, release = Event(), Event()

        class Waiting(BaseHTTPRequestHandler):
            def do_POST(self):
                self.rfile.read(int(self.headers["Content-Length"]))
                received.set()
                release.wait(5)

        with ThreadingHTTPServer(("127.0.0.1", 0), Waiting) as server, ThreadPoolExecutor(1) as pool:
            Thread(target=server.serve_forever, args=(.02,), daemon=True).start()
            url = f"http://127.0.0.1:{server.server_port}/v1"
            cancel = Cancellation()
            try:
                sent = pool.submit(api.post, url, "", {"stream": True}, Stream(cancel))
                self.assertTrue(received.wait(2))
                cancel.cancel()
                with self.assertRaises(Cancelled):
                    sent.result(timeout=2)
            finally:
                release.set()
                server.shutdown()

    def test_incremental_unicode_escapes_and_identity(self):
        text = 'A “quoted” word, a "line"\n𐐀 and a \\ slash.'
        blocks = [dict(through=1, translation=text), dict(through=3, translation="Next.")]
        encoded = json.dumps(dict(passage_id="match", constructions='Fake "blocks": [',
                                  blocks=blocks))
        previews = set()
        for i in range(len(encoded)+1):
            complete, pending = prefix(encoded[:i], "match")
            self.assertEqual(complete, blocks[:len(complete)])
            if pending:
                part = pending["translation"]
                part.encode("utf8")
                self.assertTrue(blocks[len(complete)]["translation"].startswith(part))
                previews.add(part)
            self.assertEqual(prefix(encoded[:i], "other"), ([], None))
        self.assertIn('A “quoted” word', previews)
        self.assertIn("Nex", previews)
        self.assertEqual(prefix(encoded, "match"), (blocks, None))
        self.assertEqual(prefix('{"blocks":'+json.dumps(blocks), "match"), ([], None))

    def test_missing_final_event_is_not_success(self):
        chunks = [b': heartbeat\n\n', b'data: {"choices":[{"delta":{"content":"hello"}}]}\n\n']
        stream = Stream(Cancellation())
        response = BytesIO(b"".join(chunks))
        response.fp = None
        from email.message import Message
        response.headers = Message()
        response.headers["Content-Type"] = "text/event-stream"
        with self.assertRaisesRegex(Problem, "Network error"):
            stream.consume(response)
        self.assertEqual(stream.text, "hello")

    def test_config_and_migration(self):
        with tempfile.TemporaryDirectory() as root, patch.dict("os.environ", XDG_CONFIG_HOME=root):
            old = dict(context=8192, translation="gpt-5.4", prefetch=3, visible=False)
            settings.config_path().write_text(json.dumps(old))
            cfg = settings.load()
            self.assertEqual((cfg["prefetch"], cfg["context"], cfg["output_tokens"]), (2, 32768, 16384))
            self.assertFalse(cfg["visible"])
            old.update(prefetch=0, endpoint="http://localhost:8081/v1")
            settings.config_path().write_text(json.dumps(old))
            cfg = settings.load()
            self.assertEqual((cfg["prefetch"], cfg["context"]), (0, 8192))
            settings.save(dict(cfg, output_tokens=12000))
            self.assertEqual(settings.load()["output_tokens"], 12000)
            with self.assertRaises(ValueError):
                settings.save(dict(cfg, output_tokens=0))

    def test_bounded_lookahead(self):
        rows = [Passage("A sentence."), Passage("A second one."), Passage("Chapter III", "heading"),
                Passage("A passage."), Passage("Chapter IV", "heading"), Passage("", "scan"),
                Passage("Other text.")]
        ps = Passages(rows)
        def starts(first=0, last=0, **kw):
            return [w.start for w in ps.upcoming(dict(settings.DEFAULTS, **kw), first, last)]
        self.assertEqual(starts(), [0, 2, 3])
        self.assertEqual(starts(1, 2), [0, 2, 3, 4])
        self.assertEqual(starts(prefetch=0), [0])
        self.assertEqual(starts(prefetch=24), [0, 2, 3, 4])
        self.assertEqual(starts(5, 5), [])

    def test_distinguish_context_output_and_unknown(self):
        data = dict(choices=[dict(finish_reason="length")])
        with self.assertRaisesRegex(Problem, "does not identify"):
            api.content(data, 4000, 8192)
        data["usage"] = dict(prompt_tokens=1328, completion_tokens=4000)
        with self.assertRaisesRegex(Problem, "Output-token limit reached"):
            api.content(data, 4000, 8192)
        data["usage"] = dict(prompt_tokens=6000, completion_tokens=2192)
        with self.assertRaisesRegex(Problem, "context window reached"):
            api.content(data, 4000, 8192)
        error = BytesIO(b'{"error":{"code":"context_length_exceeded"}}')
        with patch("urllib.request.OpenerDirector.open", side_effect=HTTPError(
                "http://localhost", 400, "bad request", {}, error)):
            with self.assertRaisesRegex(Problem, "Provider context window exceeded"):
                api.post("http://localhost", "", {})

    @patch("simpletranslate.api.post")
    def test_failed_pass_is_never_auto_retried(self, send):
        with tempfile.TemporaryDirectory() as tmp:
            db = Library(Path(tmp))
            doc = db.create(Book("Title", [Passage("Primum."), Passage("Secundum.")]))
            meta, ps = db.read(doc)
            cfg = dict(settings.DEFAULTS, translation="gpt-5.4", enabled=True, output_tokens=4000)
            job = api.task(cfg, meta, ps, 0)
            tag = job.passage_id
            def failed(endpoint, key, payload, stream):
                stream.preview(json.dumps(dict(passage_id=tag, blocks=[dict(through=1, translation="First.")])))
                return dict(choices=[dict(finish_reason="length")], usage=dict(
                    prompt_tokens=1328, completion_tokens=4000,
                    completion_tokens_details=dict(reasoning_tokens=3700)))
            send.side_effect = failed
            for _ in range(2):
                with self.assertRaisesRegex(Problem, "Translation error · Output-token limit"):
                    api.Client(db).step(job, cfg, "", automatic=True)
            self.assertEqual(send.call_count, 1)
            self.assertEqual(db.totals()[:2], (1328, 4000))
            for term in ("Translation", "4000/4000", "3700 reasoning", "effort low", "finish_reason=length"):
                self.assertIn(term, db.last_translation())
            self.assertFalse(db.cached(doc, "translation") or db.cached(doc, "draft"))
            self.assertEqual(db.lookup(doc, "partial", job.digest)["blocks"][0]["translation"], "First.")
            db.retranslate(doc)
            self.assertFalse(db.cached(doc, "failure") or db.cached(doc, "partial"))
            db.cache(doc, "partial", job.digest, {}, 0)
            self.assertFalse(db.cached(doc, "partial"))
