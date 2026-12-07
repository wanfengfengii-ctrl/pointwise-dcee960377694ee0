import argparse
import json
import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, contextmanager
from http.client import HTTPConnection, HTTPException, RemoteDisconnected
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event, Lock, Thread
from urllib.parse import urlencode, urlsplit

from release import closeout
from release.classroom import serve_classroom


class RelayFault:
    def __init__(self, mode, method, path):
        if mode not in {"hold", "drop_reply"}:
            raise ValueError("Unknown relay mode")
        self.mode = mode
        self.method = method
        self.path = path
        self.hit = Event()
        self.resume = Event()
        self.forwarded = Event()
        self.result = None
        self._lock = Lock()

    def claim(self, method, path):
        with self._lock:
            if self.hit.is_set() or (method, path) != (self.method, self.path):
                return False
            self.hit.set()
            return True


@contextmanager
def listening(server):
    with server:
        thread = Thread(target=server.serve_forever, kwargs={"poll_interval": 0.02})
        thread.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}"
        finally:
            server.shutdown()
            thread.join()


@contextmanager
def relay(upstream_url, fault):
    port = urlsplit(upstream_url).port

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format, *args):
            return

        def forward(self):
            length = int(self.headers.get("Content-Length", "0"))
            body = self.rfile.read(length) if length else None
            headers = {key: value for key, value in self.headers.items()
                       if key.lower() not in {"host", "connection", "transfer-encoding"}}
            held = fault.claim(self.command, urlsplit(self.path).path)
            if held and fault.mode == "hold" and not fault.resume.wait(timeout=20):
                self.send_error(504)
                return
            try:
                with closing(HTTPConnection("127.0.0.1", port, timeout=5)) as upstream:
                    upstream.request(self.command, self.path, body=body, headers=headers)
                    response = upstream.getresponse()
                    status = response.status
                    response_headers = response.getheaders()
                    data = response.read()
            except (HTTPException, OSError):
                self.send_error(502)
                return
            if held:
                fault.result = (status, data)
                fault.forwarded.set()
                if fault.mode == "drop_reply":
                    self.close_connection = True
                    return
            try:
                self.send_response_only(status)
                for key, value in response_headers:
                    if key.lower() not in {"connection", "transfer-encoding", "content-length"}:
                        self.send_header(key, value)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
            except (BrokenPipeError, ConnectionResetError):
                pass

        do_GET = do_POST = do_PATCH = do_PUT = do_DELETE = forward

    with listening(ThreadingHTTPServer(("127.0.0.1", 0), Handler)) as url:
        try:
            yield url
        finally:
            fault.resume.set()


def request(base, path, payload=None, **query):
    if query:
        path += "?" + urlencode(query)
    method = "GET" if payload is None else "POST"
    body = None if payload is None else json.dumps(payload).encode("utf-8")
    with closing(HTTPConnection("127.0.0.1", urlsplit(base).port, timeout=5)) as connection:
        connection.request(method, path, body=body, headers={"Content-Type": "application/json"})
        response = connection.getresponse()
        return response.status, json.load(response)


def expect(condition, message):
    if not condition:
        raise AssertionError(message)


def ok(base, path, payload=None, **query):
    status, result = request(base, path, payload, **query)
    expect(status == 200, f"{path} returned {status}: {result}")
    return result


def issue_members(base):
    span = {"start": 5, "stop": 6}

    def program(name, sample):
        draft = ok(base, "/drafts", {"name": name, "start": 5, "samples": [sample]})
        return ok(base, "/programs", {"draft_id": draft["id"], "revision": draft["revision"], **span})

    original = program("原返听", 0)
    station = ok(base, "/stations", {"shift": "周六晚班", "position": "示范台"})
    run = ok(base, "/runs", {"station_id": station["id"], "program_id": original["id"],
                             "effective_offset": 0, **span})["run"]
    take = ok(base, "/takes", {"run_id": run["id"], "sample_start": 5, "samples": [3], **span})["take"]
    seal = ok(base, "/seals", {"take_id": take["id"]})
    ok(base, "/retirements", {"take_id": take["id"]})
    films = []
    for value in (1, 2):
        bed = program(f"对照底声 {value}", value)
        audition = ok(base, "/auditions", {"seal_id": seal["id"], "program_id": bed["id"], **span})
        films.append(ok(base, "/films", {"request_id": f"教学样片-{value}", "audition_id": audition["id"]}))
    return films


def serve_workshop(path, port=0):
    server = closeout.serve_workshop(path, port)

    class Handler(server.RequestHandlerClass):
        def do_GET(self):
            if self.path == "/health":
                self._send_json(200, {"ready": True})
            else:
                super().do_GET()

    server.RequestHandlerClass = Handler
    return server


def check_relay(classroom):
    delay = RelayFault("hold", "GET", "/health")
    with ThreadPoolExecutor(max_workers=1) as pool, relay(classroom, delay) as url:
        pending = pool.submit(ok, url, "/health")
        expect(delay.hit.wait(3), "Relay did not hold the selected request")
        expect(not delay.forwarded.is_set(), "Held request reached the upstream")
        expect(ok(url, "/health") == {"ready": True}, "Unrelated request did not pass the relay")
        delay.resume.set()
        expect(pending.result(timeout=4) == {"ready": True}, "Released request did not complete")
    loss = RelayFault("drop_reply", "GET", "/health")
    with relay(classroom, loss) as url:
        try:
            request(url, "/health")
        except RemoteDisconnected:
            expect(loss.forwarded.is_set() and loss.result[0] == 200, "Missing actual upstream reply")
        else:
            raise AssertionError("The relay did not drop the reply")


def smoke():
    with TemporaryDirectory(prefix="paired-workshop-") as directory:
        work = Path(directory) / "workshop.sqlite"
        room = Path(directory) / "classroom.sqlite"
        with listening(serve_classroom(room)) as classroom:
            with listening(serve_workshop(work)) as workshop:
                issued = issue_members(workshop)
            expect(ok(classroom, "/health") == {"ready": True}, "Classroom stopped with the workshop")
            check_relay(classroom)
        with listening(serve_classroom(room)) as classroom, listening(serve_workshop(work)) as workshop:
            expect(ok(classroom, "/health") == {"ready": True}, "Classroom did not reopen")
            members = [ok(workshop, "/films", film_id=item["film"]["id"]) for item in issued]
            book = ok(workshop, "/closeout", shift="周六晚班")
        samples = [member["film"]["samples"] for member in members]
        receipts = [member["receipt"] for member in members]
        expect(samples == [[4], [5]] and members == issued, "Incorrect V1 films or original receipts")
        expect(book["entries"] == receipts, "Incorrect V1 closeout")
        print(json.dumps({"samples": samples, "first_receipts": receipts}, ensure_ascii=False))


def run_server(server, role):
    with server:
        print(f"{role} http://127.0.0.1:{server.server_port}", flush=True)
        server.serve_forever()


def serve(args):
    args.directory.mkdir(parents=True, exist_ok=True)
    work = args.directory / "workshop.sqlite"
    room = args.directory / "classroom.sqlite"
    if args.role == "classroom":
        run_server(serve_classroom(room, args.port), "classroom")
    elif args.role == "workshop":
        if args.peer is not None:
            os.environ["PAIR_CLASSROOM_URL"] = args.peer
        run_server(serve_workshop(work, args.port), "workshop")
    else:
        with listening(serve_classroom(room)) as classroom:
            os.environ["PAIR_CLASSROOM_URL"] = classroom
            print(f"classroom {classroom}", flush=True)
            run_server(serve_workshop(work, args.port), "workshop")


def main():
    parser = argparse.ArgumentParser(description="Local services for paired editions")
    commands = parser.add_subparsers(dest="command", required=True)
    start = commands.add_parser("serve")
    start.add_argument("--role", choices=("both", "workshop", "classroom"), default="both")
    start.add_argument("--host", choices=("127.0.0.1",), default="127.0.0.1")
    start.add_argument("--port", type=int, default=8765)
    start.add_argument("--directory", type=Path, default=Path(".paired-workshop"))
    start.add_argument("--peer")
    commands.add_parser("smoke")
    commands.add_parser("verify")
    args = parser.parse_args()
    if args.command == "serve":
        try:
            serve(args)
        except KeyboardInterrupt:
            pass
        return
    if args.command == "verify":
        subprocess.run([sys.executable, "-B", "check_project.py"], check=True)
    smoke()


if __name__ == "__main__":
    main()
