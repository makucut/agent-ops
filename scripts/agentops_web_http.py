#!/usr/bin/env python3
"""Small HTTP adapter shared by the read-only and authenticated applications."""

from http.server import BaseHTTPRequestHandler


class WebResponse:
    def __init__(self, status, body=b"", content_type="text/plain; charset=utf-8", headers=None):
        self.status = int(status)
        self.body = body if isinstance(body, bytes) else str(body).encode("utf-8")
        self.content_type = content_type
        self.headers = dict(headers or {})


def make_handler(application):
    class AgentOpsWebHandler(BaseHTTPRequestHandler):
        server_version = "AgentOpsWeb/1"
        sys_version = ""

        def do_GET(self):
            self._dispatch()

        def do_HEAD(self):
            self._dispatch()

        def do_POST(self):
            self._dispatch()

        def do_PUT(self):
            self._dispatch()

        def do_PATCH(self):
            self._dispatch()

        def do_DELETE(self):
            self._dispatch()

        def do_OPTIONS(self):
            self._dispatch()

        def _dispatch(self):
            content_length = self.headers.get("Content-Length")
            try:
                length = int(content_length or "0")
            except ValueError:
                length = 0
            if length < 0 or length > application.max_body_bytes:
                if hasattr(application, "request_too_large"):
                    response = application.request_too_large()
                else:
                    response = WebResponse(
                        413,
                        b"Request body is too large.\n",
                        headers={"Connection": "close"},
                    )
            else:
                body = self.rfile.read(length) if length else b""
                response = application.handle(
                    self.command,
                    self.path,
                    self.headers,
                    body,
                )
            send_body = self.command != "HEAD"
            self.send_response(response.status)
            self.send_header("Content-Type", response.content_type)
            self.send_header("Content-Length", str(len(response.body)))
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            for key, value in response.headers.items():
                self.send_header(key, value)
            self.end_headers()
            if send_body and response.body:
                self.wfile.write(response.body)

        def log_message(self, format_string, *args):
            # Request logs intentionally omit paths and authorization headers.
            return

    return AgentOpsWebHandler
