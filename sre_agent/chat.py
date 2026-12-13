"""Loopback-only HTTP interface for the LangChain incident chatbot."""
import argparse
import asyncio
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import logging
import os
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from pydantic import ValidationError

from .chat_service import ApprovalRequest, ChatError, ChatRequest, IncidentChat
from .errors import exception_summary
from .icm import get_icm, load_icms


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
        self.send_header("Connection", "close")
        self.end_headers()
        self.close_connection = True
        self.wfile.write(body)

    def do_GET(self):
        parsed = urlsplit(self.path)
        if parsed.path == "/":
            body = (Path(__file__).parent / "static" / "chat.html").read_bytes()
            self.send_body(200, body, "text/html; charset=utf-8")
        elif parsed.path == "/api/incidents":
            self.send_body(200, self.server.chat.catalog())
        elif parsed.path == "/api/icms":
            try:
                self.send_body(200, load_icms())
            except (OSError, ValueError) as exc:
                self.send_body(500, {"error": exception_summary(exc)})
        elif parsed.path.startswith("/api/icms/"):
            try:
                self.send_body(200, get_icm(parsed.path.rsplit("/", 1)[-1].upper()))
            except KeyError:
                self.send_body(404, {"error": "ICM not found."})
        elif parsed.path == "/api/workflow/state":
            session_id = parse_qs(parsed.query).get("session_id", [""])[0]
            if not session_id:
                self.send_body(400, {"error": "session_id is required."})
                return
            try:
                self.send_body(200, self.server.chat.workflow_state(session_id))
            except ChatError as exc:
                self.send_body(exc.status, {"error": str(exc)})
        else:
            self.send_body(404, {"error": "Not found."})

    def do_POST(self):
        if self.path not in {"/api/chat", "/api/workflow/start", "/api/workflow/approval"}:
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
            body = self.rfile.read(length)
            request = (
                ApprovalRequest.model_validate_json(body)
                if self.path == "/api/workflow/approval"
                else ChatRequest.model_validate_json(body)
            )
        except ChatError as exc:
            self.send_body(exc.status, {"error": str(exc)})
            return
        except (ValueError, ValidationError):
            self.send_body(400, {"error": "Invalid workflow request body."})
            return
        try:
            if self.path == "/api/workflow/start":
                result = self.server.chat.start_workflow(request)
            elif self.path == "/api/workflow/approval":
                result = self.server.chat.decide_approval(request)
            else:
                result = asyncio.run(self.server.chat.reply(request))
        except ChatError as exc:
            self.send_body(exc.status, {"error": str(exc)})
        except Exception as exc:
            LOG.exception("Incident chat failed")
            self.send_body(502, {"error": "Investigation failed: " + exception_summary(exc)})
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
