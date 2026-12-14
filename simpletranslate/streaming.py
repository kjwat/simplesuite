"""Bounded Chat Completions SSE transport and structured English previews."""
import http.client
import json
import re
import socket
from threading import Event
import urllib.request


class Problem(Exception):
    """Reader-facing error. Only an explicit retry may repeat the request."""


class Cancelled(Problem):
    pass


class Cancellation:
    """Wake up a blocked urllib stream without closing its reader on the GTK thread."""
    def __init__(self):
        self.stopped = Event()
        self.socket = None

    def cancel(self):
        self.stopped.set()
        sock = self.socket
        if sock is not None:
            try:
                sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass

    def check(self):
        if self.stopped.is_set():
            raise Cancelled("Cancelled. Completed blocks are saved.")


class StreamHandler(urllib.request.HTTPHandler, urllib.request.HTTPSHandler):
    """Expose the request socket while waiting for headers as well as SSE data."""
    def __init__(self, cancel):
        super().__init__()
        self.cancel = cancel

    def connect(self, base, request):
        cancel = self.cancel

        class Connection(base):
            def getresponse(self):
                cancel.socket = self.sock
                cancel.check()
                return super().getresponse()

        return self.do_open(Connection, request)

    def http_open(self, req):
        return self.connect(http.client.HTTPConnection, req)

    def https_open(self, req):
        return self.connect(http.client.HTTPSConnection, req)


def unique_object(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise Problem("The model repeated a JSON field. Retry to request a complete reply.")
    return result


DECODER = json.JSONDecoder(object_pairs_hook=unique_object)
# Strict output order is through, translation. Decode only whole JSON escapes
# in an unfinished string. A split surrogate pair must never reach Pango.
OPEN_BLOCK = re.compile(r'\{\s*"through"\s*:\s*(\d+)\s*,\s*"translation"\s*:\s*"')
STRING = re.compile(r'(?:[^"\\]|\\(?:["\\/bfnrt]|u[0-9a-fA-F]{4}))*')


def prefix(text, passage_id):
    """Read a contiguous array prefix only after seeing its matching passage ID."""
    blocks, writing = [], None
    text = text.lstrip()
    if not text.startswith("{"):
        return blocks, writing
    pos = 1
    seen = set()
    try:
        while True:
            pos = skip(text, pos)
            key, pos = DECODER.raw_decode(text, pos)
            if not isinstance(key, str) or key in seen:
                return [], None
            seen.add(key)
            pos = skip(text, pos)
            if text[pos] != ":":
                return [], None
            pos = skip(text, pos+1)
            if key == "blocks":
                if "passage_id" not in seen or text[pos] != "[":
                    return [], None
                break
            value, pos = DECODER.raw_decode(text, pos)
            if key == "passage_id" and value != passage_id:
                return [], None
            pos = skip(text, pos)
            if text[pos] != ",":
                return [], None
            pos += 1
        while text[pos] in "[,":
            pos = skip(text, pos+1)
            try:
                block, pos = DECODER.raw_decode(text, pos)
            except json.JSONDecodeError:
                match = OPEN_BLOCK.match(text, pos)
                if match:
                    piece = STRING.match(text, match.end())[0]
                    value = json.loads('"'+piece+'"').rstrip("\0")
                    value = value.encode("utf8", "ignore").decode()
                    if value.strip():
                        writing = dict(through=int(match[1]), translation=value)
                break
            blocks.append(block)
            pos = skip(text, pos)
            if text[pos] != ",":
                break
    except (ValueError, IndexError, Problem):
        pass
    return blocks, writing


def skip(text, pos):
    while pos < len(text) and text[pos] in " \r\n\t":
        pos += 1
    return pos


MAX_BYTES = 8*1024*1024


class Stream:
    def __init__(self, cancel, preview=None):
        self.cancel = cancel
        self.preview = preview
        self.text = ""
        self.reason = None
        self.usage = None
        self.refusal = False
        self.started = False

    def consume(self, response):
        self.cancel.check()
        try:
            if response.headers.get_content_type() != "text/event-stream":
                # Some compatible servers return ordinary JSON despite stream=true.
                return json.loads(response.read(MAX_BYTES))
            for event in self.events(response):
                if event == b"[DONE]":
                    break
                chunk = json.loads(event)
                if not isinstance(chunk, dict):
                    raise Problem("Invalid streaming response.")
                if "error" in chunk:
                    raise service_error(chunk["error"], "The service interrupted the stream.")
                if chunk.get("usage"):
                    self.usage = chunk["usage"]
                for choice in chunk.get("choices") or ():
                    if choice.get("index", 0) != 0:
                        continue
                    delta = choice.get("delta") or {}
                    if choice.get("finish_reason"):
                        self.reason = choice["finish_reason"]
                    if delta.get("refusal"):
                        self.refusal = True
                    piece = delta.get("content")
                    if isinstance(piece, str) and piece:
                        self.text += piece
                        if self.preview:
                            self.preview(self.text)
            self.cancel.check()
            if not self.reason:
                raise Problem("Network error · Stream ended without a finish reason.")
            return self.body()
        finally:
            self.cancel.socket = None

    def body(self):
        message = dict(content=self.text, refusal=self.refusal)
        return dict(choices=[dict(finish_reason=self.reason, message=message)], usage=self.usage)

    def events(self, response):
        lines = []
        remaining = MAX_BYTES
        while True:
            self.cancel.check()
            line = response.readline(remaining+1)
            self.cancel.check()
            remaining -= len(line)
            if remaining < 0:
                raise Problem("Streaming response exceeded 8 MiB.")
            if not line.strip():
                if lines:
                    yield b"\n".join(lines)
                    lines.clear()
                if not line:
                    return
            elif line.startswith(b"data:"):
                lines.append(line[5:].strip())


def service_error(error, fallback):
    code = error.get("code") if isinstance(error, dict) else None
    if code in ("context_length_exceeded", "context_window_exceeded"):
        return Problem(f"Provider context window exceeded ({code}). Reduce the input or output allowance.")
    if code in ("max_tokens_exceeded", "max_output_tokens_exceeded"):
        return Problem(f"Provider output-token limit exceeded ({code}). Check the model’s output limit.")
    return Problem(fallback)
