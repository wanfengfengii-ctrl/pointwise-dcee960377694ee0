import json
from contextlib import closing
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from workshop import connect_database


class ClassroomHandler(BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        return

    def send_json(self, status, payload):
        body = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path == "/health":
            self.send_json(200, {"ready": True})
            return
        self.not_found()

    def not_found(self):
        self.send_json(404, {"error": {"code": "route_not_found", "message": "Endpoint not found"}})

    do_POST = not_found


def serve_classroom(path, port=0):
    with closing(connect_database(path)) as db:
        db.execute("PRAGMA user_version").fetchone()
    server = ThreadingHTTPServer(("127.0.0.1", port), ClassroomHandler)
    server.database = path
    return server
