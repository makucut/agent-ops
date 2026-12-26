#!/usr/bin/env python3
"""Run the separate read-only and authenticated Agent Ops web listeners."""

import argparse
import json
import os
import signal
import socketserver
import sys
import threading
from http.server import ThreadingHTTPServer

import agentops_web
from agentops_web_api import WriteApplication
from agentops_web_http import make_handler
from agentops_web_read import ReadApplication


class LocalHTTPServer(ThreadingHTTPServer):
    """Avoid reverse-DNS socket.getfqdn() stalls when binding listeners."""

    def server_bind(self):
        socketserver.TCPServer.server_bind(self)
        host, port = self.server_address[:2]
        self.server_name = host
        self.server_port = port


class ServerError(Exception):
    """Raised for a user-facing listener configuration error."""


DEFAULT_CONFIG = os.path.expanduser("~/.config/agent-ops/web.json")


def parse_listener(value):
    raw = str(value or "").strip()
    host, separator, port_text = raw.rpartition(":")
    if not separator or not host:
        raise ServerError("listener must use host:port")
    if host.startswith("[") and host.endswith("]"):
        host = host[1:-1]
    try:
        port = int(port_text)
    except ValueError as exc:
        raise ServerError("listener port must be an integer") from exc
    if port < 0 or port > 65535:
        raise ServerError("listener port must be between 0 and 65535")
    return host, port


def validate_listeners(read_value, write_value):
    read_host, read_port = parse_listener(read_value)
    write_host, write_port = parse_listener(write_value)
    if read_port == write_port:
        raise ServerError("read and write listeners must use different ports")
    return (read_host, read_port), (write_host, write_port)


def load_config(path):
    configured = str(path or "").strip()
    if not configured:
        return {}
    configured = os.path.abspath(os.path.expanduser(configured))
    if not os.path.isfile(configured):
        raise ServerError("web config not found: %s" % configured)
    try:
        with open(configured, encoding="utf-8") as handle:
            value = json.load(handle)
    except (OSError, ValueError) as exc:
        raise ServerError("cannot read web config: %s" % exc) from exc
    if not isinstance(value, dict):
        raise ServerError("web config must be a JSON object")
    allowed = {
        "read_listen",
        "write_listen",
        "public_web_url",
        "public_api_url",
    }
    unknown = sorted(set(value) - allowed)
    if unknown:
        raise ServerError("unknown web config keys: %s" % ", ".join(unknown))
    return value


def make_server(listener, application):
    host, port = listener
    try:
        return LocalHTTPServer((host, port), make_handler(application))
    except OSError as exc:
        raise ServerError(
            "could not bind %s:%s: %s" % (host, port, exc)
        ) from exc


class WebService:
    def __init__(
        self,
        read_listener,
        write_listener,
        public_web_url="",
        public_api_url="",
    ):
        self.read_listener = read_listener
        self.write_listener = write_listener
        self.public_web_url = public_web_url
        self.public_api_url = public_api_url
        self.client = agentops_web.BdClient()
        self.read_server = None
        self.write_server = None
        self.threads = []

    def start(self):
        read_app = ReadApplication(
            client=self.client,
            web_base_url=self.public_web_url,
        )
        write_app = WriteApplication(
            client=self.client,
            public_web_url=self.public_web_url,
            public_api_url=self.public_api_url,
        )
        self.read_server = make_server(self.read_listener, read_app)
        try:
            self.write_server = make_server(self.write_listener, write_app)
        except Exception:
            self.read_server.server_close()
            raise
        for server in (self.read_server, self.write_server):
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            self.threads.append(thread)

    def addresses(self):
        return {
            "read": self.read_server.server_address if self.read_server else None,
            "write": self.write_server.server_address if self.write_server else None,
        }

    def stop(self):
        for server in (self.read_server, self.write_server):
            if server is not None:
                server.shutdown()
                server.server_close()
        for thread in self.threads:
            thread.join(timeout=5)
        self.threads = []


def build_parser():
    parser = argparse.ArgumentParser(prog="ao web serve")
    parser.add_argument("--config")
    parser.add_argument("--read-listen")
    parser.add_argument("--write-listen")
    parser.add_argument("--public-web-url")
    parser.add_argument("--public-api-url")
    return parser


def main(argv=None):
    args = build_parser().parse_args(argv)
    try:
        config_path = args.config or (
            DEFAULT_CONFIG if os.path.isfile(DEFAULT_CONFIG) else ""
        )
        configured = load_config(config_path)
        read_listen = args.read_listen or configured.get(
            "read_listen", "127.0.0.1:8787"
        )
        write_listen = args.write_listen or configured.get(
            "write_listen", "127.0.0.1:8788"
        )
        public_web_url = (
            args.public_web_url
            if args.public_web_url is not None
            else configured.get("public_web_url", "")
        )
        public_api_url = (
            args.public_api_url
            if args.public_api_url is not None
            else configured.get("public_api_url", "")
        )
        read_listener, write_listener = validate_listeners(
            read_listen, write_listen
        )
        service = WebService(
            read_listener,
            write_listener,
            public_web_url=public_web_url,
            public_api_url=public_api_url,
        )
        service.start()
    except ServerError as exc:
        print("Agent Ops web serve: %s" % exc, file=sys.stderr)
        return 2
    addresses = service.addresses()
    print(
        "Read-only: http://%s:%s" % addresses["read"][:2],
        file=sys.stderr,
    )
    print(
        "Authenticated API: http://%s:%s" % addresses["write"][:2],
        file=sys.stderr,
    )
    stop = threading.Event()

    def request_stop(signum, frame):
        stop.set()

    signal.signal(signal.SIGTERM, request_stop)
    signal.signal(signal.SIGINT, request_stop)
    try:
        stop.wait()
    finally:
        service.stop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
