"""Loopback-only HTTP interface for the LangChain incident chatbot."""
import argparse
import asyncio
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import logging
import os
from pathlib import Path

from pydantic import ValidationError

from .chat_service import ChatError, ChatRequest, IncidentChat


LOG = logging.getLogger(__name__)
MAX_BODY = 8192


class ChatServer(ThreadingHTTPServer):
    def __init__(self, address, chat):
        super().__init__(address, ChatHandler)
        self.chat = chat
        port = self.server_address[1]
        self.origins = {f"http://127.0.0.1:{port}", f"http://localhost:{port}"}


class ChatHandler(BaseHTTPRequestHandler):
    def send_body(self, status, body, content_type="application/json; charset=utf-8"):
        if not isinstance(body, bytes):
            body = json.dumps(body, allow_nan=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path == "/":
            body = (Path(__file__).parent / "static" / "chat.html").read_bytes()
            self.send_body(200, body, "text/html; charset=utf-8")
        elif self.path == "/api/incidents":
            self.send_body(200, self.server.chat.catalog())
        else:
            self.send_body(404, {"error": "Not found."})

    def do_POST(self):
        if self.path != "/api/chat":
            self.send_body(404, {"error": "Not found."})
            return
        origin = self.headers.get("Origin")
        if origin is not None and origin not in self.server.origins:
            self.send_body(403, {"error": "Cross-origin requests are not allowed."})
            return
        if self.headers.get_content_type() != "application/json":
            self.send_body(415, {"error": "Send application/json."})
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 < length <= MAX_BODY:
                raise ChatError("Request body must be between 1 and 8192 bytes.", 413)
            request = ChatRequest.model_validate_json(self.rfile.read(length))
        except ChatError as exc:
            self.send_body(exc.status, {"error": str(exc)})
            return
        except (ValueError, ValidationError):
            self.send_body(400, {"error": "Invalid request. Supply an incident_id and a nonempty message (up to 2000 characters)."})
            return
        try:
            result = asyncio.run(self.server.chat.reply(request))
        except ChatError as exc:
            self.send_body(exc.status, {"error": str(exc)})
        except Exception as exc:
            LOG.exception("Incident chat failed for %s", request.incident_id)
            self.send_body(502, {"error": f"Investigation failed ({type(exc).__name__}). Check provider settings and the server terminal for details."})
        else:
            self.send_body(200, result)


def main(argv=None):
    parser = argparse.ArgumentParser(description="LangChain incident-ID chatbot (local demo).")
    parser.add_argument("--port", type=int, default=8766)
    parser.add_argument("--database", type=Path)
    parser.add_argument("--customer", default=os.environ.get("SRE_AGENT_CUSTOMER"))
    args = parser.parse_args(argv)
    if args.database is not None and not args.database.is_file():
        parser.error("database not found; run fixtures\\evidence\\build.py first")
    chat = IncidentChat(database=args.database, customer_id=args.customer)
    with ChatServer(("127.0.0.1", args.port), chat) as server:
        print(f"Incident chat: http://127.0.0.1:{server.server_address[1]}", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
