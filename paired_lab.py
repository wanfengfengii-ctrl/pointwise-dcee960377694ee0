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


def issue_stray_member(base):
    span = {"start": 5, "stop": 6}

    def program(name, sample):
        draft = ok(base, "/drafts", {"name": name, "start": 5, "samples": [sample]})
        return ok(base, "/programs", {"draft_id": draft["id"], "revision": draft["revision"], **span})

    original = program("另一返听", 0)
    station = ok(base, "/stations", {"shift": "周六晚班", "position": "示范台"})
    run = ok(base, "/runs", {"station_id": station["id"], "program_id": original["id"],
                             "effective_offset": 0, **span})["run"]
    take = ok(base, "/takes", {"run_id": run["id"], "sample_start": 5, "samples": [2], **span})["take"]
    seal = ok(base, "/seals", {"take_id": take["id"]})
    ok(base, "/retirements", {"take_id": take["id"]})
    bed = program("另一底声", 1)
    audition = ok(base, "/auditions", {"seal_id": seal["id"], "program_id": bed["id"], **span})
    return ok(base, "/films", {"request_id": "散片-1", "audition_id": audition["id"]})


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


def check_paired(workshop, classroom, members):
    film_ids = [item["film"]["id"] for item in members]
    edition = ok(workshop, "/paired-editions", {"edition_id": "对照课件-甲", "film_ids": film_ids})
    expect(edition["status"] == "ready" and edition["film_ids"] == film_ids,
           "Edition was not ready once the classroom was stocked")
    again = ok(workshop, "/paired-editions", {"edition_id": "对照课件-甲", "film_ids": film_ids})
    expect(again == edition, "Same-id same-params registration was not idempotent")
    view = ok(workshop, "/paired-editions", edition_id="对照课件-甲")
    expect(view["status"] == "ready", "Query did not report the confirmed progress")
    status, body = request(classroom, "/paired-copies", edition_id="对照课件-甲", code="任意码")
    expect(status == 404 and "members" not in body, "Pickup opened before publish")
    published = ok(workshop, "/paired-editions/publish", {"edition_id": "对照课件-甲"})
    code = published["code"]
    expect(published["status"] == "published" and type(code) is str and code,
           "Publish did not return the group code")
    status, _ = request(classroom, "/paired-copies", edition_id="对照课件-甲", code=code + "!")
    expect(status == 404, "An invalid code opened pickup")
    status, _ = request(classroom, "/paired-copies", edition_id="不存在的组", code=code)
    expect(status == 404, "An unknown edition opened pickup")
    copies = ok(classroom, "/paired-copies", edition_id="对照课件-甲", code=code)
    expect(copies == {"edition_id": "对照课件-甲", "members": members},
           "Paired copies differ from the original films and receipts")
    return code


def check_paired_conflicts(workshop, classroom, members, stray, code):
    film_ids = [item["film"]["id"] for item in members]
    stray_id = stray["film"]["id"]
    status, _ = request(workshop, "/paired-editions",
                        {"edition_id": "对照课件-甲", "film_ids": film_ids[::-1]})
    expect(status == 409, "Reversed film order was not rejected as a parameter change")
    status, _ = request(workshop, "/paired-editions",
                        {"edition_id": "对照课件-甲", "film_ids": [film_ids[0], stray_id]})
    expect(status == 409, "Changed film ids were not rejected")
    status, _ = request(workshop, "/paired-editions",
                        {"edition_id": "对照课件-串", "film_ids": [film_ids[0], stray_id]})
    expect(status == 409, "Films from different seals were paired")
    status, _ = request(workshop, "/paired-editions",
                        {"edition_id": "对照课件-失", "film_ids": [film_ids[0], 999999]})
    expect(status == 404, "An unknown film was not reported")
    for path in ("/paired-editions/publish", "/paired-editions/withdraw"):
        status, _ = request(workshop, path, {"edition_id": "不存在的组"})
        expect(status == 404, f"An unknown edition was not reported by {path}")
    status, _ = request(workshop, "/paired-editions", edition_id="不存在的组")
    expect(status == 404, "An unknown edition query was not reported")
    bad_bodies = [
        {},
        {"edition_id": "对照课件-坏"},
        {"edition_id": "对照课件-坏", "film_ids": [film_ids[0]]},
        {"edition_id": "对照课件-坏", "film_ids": [film_ids[0], film_ids[0]]},
        {"edition_id": "对照课件-坏", "film_ids": [film_ids[0], "5"]},
        {"edition_id": "对照课件-坏", "film_ids": film_ids, "extra": 1},
        {"edition_id": "", "film_ids": film_ids},
        {"edition_id": 7, "film_ids": film_ids},
    ]
    for body in bad_bodies:
        status, _ = request(workshop, "/paired-editions", body)
        expect(status == 400, f"A malformed registration was not rejected: {body}")
    status, _ = request(workshop, "/paired-editions/publish", {})
    expect(status == 400, "Publish without edition_id was not rejected")
    status, _ = request(workshop, "/paired-editions")
    expect(status == 400, "A query without edition_id was not rejected")
    status, _ = request(classroom, "/paired-copies", edition_id="对照课件-甲")
    expect(status == 400, "Pickup without a code was not rejected")
    status, _ = request(classroom, "/paired-copies", edition_id="对照课件-甲", code="")
    expect(status == 400, "Pickup with an empty code was not rejected")


def check_withdraw_first(workshop, classroom, film_ids):
    edition = ok(workshop, "/paired-editions", {"edition_id": "对照课件-乙", "film_ids": film_ids})
    expect(edition["status"] == "ready", "The second edition was not ready")
    withdrawn = ok(workshop, "/paired-editions/withdraw", {"edition_id": "对照课件-乙"})
    expect(withdrawn["status"] == "withdrawn" and withdrawn["film_ids"] == film_ids,
           "Withdraw did not succeed")
    again = ok(workshop, "/paired-editions", {"edition_id": "对照课件-乙", "film_ids": film_ids})
    expect(again["status"] == "withdrawn", "A withdrawn edition regained eligibility")
    status, _ = request(workshop, "/paired-editions/publish", {"edition_id": "对照课件-乙"})
    expect(status == 409, "Publish opened a withdrawn edition")
    again = ok(workshop, "/paired-editions/withdraw", {"edition_id": "对照课件-乙"})
    expect(again["status"] == "withdrawn", "Repeated withdraw was not idempotent")
    status, body = request(classroom, "/paired-copies", edition_id="对照课件-乙", code="任意码")
    expect(status == 404 and "members" not in body, "A withdrawn edition opened pickup")


def check_relay_faults(workshop, classroom, film_ids):
    held = RelayFault("hold", "POST", "/paired-shipments")
    with relay(classroom, held) as relay_url:
        os.environ["PAIR_CLASSROOM_URL"] = relay_url
        with ThreadPoolExecutor(max_workers=1) as pool:
            pending = pool.submit(request, workshop, "/paired-editions",
                                  {"edition_id": "对照课件-丙", "film_ids": film_ids})
            expect(held.hit.wait(3), "The shipment was not held by the relay")
            status, view = request(workshop, "/paired-editions", edition_id="对照课件-丙")
            expect(status == 200 and view["status"] == "preparing",
                   "The teacher saw a ready result before the classroom was stocked")
            status, view = request(workshop, "/paired-editions/publish",
                                   {"edition_id": "对照课件-丙"})
            expect(status == 202 and view["status"] == "preparing",
                   "Publish did not wait for confirmed readiness")
            status, view = request(workshop, "/paired-editions/withdraw",
                                   {"edition_id": "对照课件-丙"})
            expect(status == 200 and view["status"] == "withdrawn",
                   "Withdraw did not succeed while preparing")
            held.resume.set()
            status, view = pending.result(timeout=10)
            expect(status == 200 and view["status"] == "withdrawn",
                   "A late shipment restored a withdrawn edition")
        os.environ["PAIR_CLASSROOM_URL"] = classroom
    status, _ = request(workshop, "/paired-editions/publish", {"edition_id": "对照课件-丙"})
    expect(status == 409, "Publish opened a withdrawn edition after a late shipment")
    status, body = request(classroom, "/paired-copies", edition_id="对照课件-丙", code="任意码")
    expect(status == 404 and "members" not in body, "A late shipment opened pickup")

    loss = RelayFault("drop_reply", "POST", "/paired-publications")
    with relay(classroom, loss) as relay_url:
        os.environ["PAIR_CLASSROOM_URL"] = relay_url
        edition = ok(workshop, "/paired-editions", {"edition_id": "对照课件-丁", "film_ids": film_ids})
        expect(edition["status"] == "ready", "The fourth edition was not ready")
        status, view = request(workshop, "/paired-editions/publish", {"edition_id": "对照课件-丁"})
        expect(status == 202 and view["status"] == "published",
               "A lost publish reply did not leave a pending result")
        expect(loss.forwarded.is_set(), "The publish notification did not reach the classroom")
        first_code = view["code"]
        published = ok(workshop, "/paired-editions/publish", {"edition_id": "对照课件-丁"})
        expect(published["code"] == first_code, "A recovered publish returned a different code")
        status, _ = request(workshop, "/paired-editions/withdraw", {"edition_id": "对照课件-丁"})
        expect(status == 409, "Withdraw opened after an established publish")
        os.environ["PAIR_CLASSROOM_URL"] = classroom
    copies = ok(classroom, "/paired-copies", edition_id="对照课件-丁", code=first_code)
    expect([member["film"]["samples"] for member in copies["members"]] == [[4], [5]],
           "A recovered publish did not open pickup")
    return first_code


def check_resume_after_loss(workshop, classroom, film_ids):
    os.environ["PAIR_CLASSROOM_URL"] = "http://127.0.0.1:1"
    status, view = request(workshop, "/paired-editions",
                           {"edition_id": "对照课件-戊", "film_ids": film_ids})
    expect(status == 202 and view["status"] == "preparing",
           "A lost shipment did not stay pending")
    status, view = request(workshop, "/paired-editions/publish", {"edition_id": "对照课件-戊"})
    expect(status == 202 and view["status"] == "preparing",
           "Publish did not wait for confirmed readiness")
    os.environ["PAIR_CLASSROOM_URL"] = classroom
    edition = ok(workshop, "/paired-editions", {"edition_id": "对照课件-戊", "film_ids": film_ids})
    expect(edition["status"] == "ready", "Resume after a lost answer did not stock the classroom")
    published = ok(workshop, "/paired-editions/publish", {"edition_id": "对照课件-戊"})
    copies = ok(classroom, "/paired-copies", edition_id="对照课件-戊", code=published["code"])
    expect([member["film"]["samples"] for member in copies["members"]] == [[4], [5]],
           "A resumed edition did not open pickup")

    edition = ok(workshop, "/paired-editions", {"edition_id": "对照课件-己", "film_ids": film_ids})
    expect(edition["status"] == "ready", "The sixth edition was not ready")
    os.environ["PAIR_CLASSROOM_URL"] = "http://127.0.0.1:1"
    status, view = request(workshop, "/paired-editions/publish", {"edition_id": "对照课件-己"})
    expect(status == 202 and view["status"] == "published" and view["code"],
           "A lost publish answer did not stay pending")
    status, _ = request(workshop, "/paired-editions/withdraw", {"edition_id": "对照课件-己"})
    expect(status == 409, "Withdraw opened while a publish decision stood")
    os.environ["PAIR_CLASSROOM_URL"] = classroom
    published = ok(workshop, "/paired-editions/publish", {"edition_id": "对照课件-己"})
    expect(published["code"] == view["code"], "Recovery changed the publish code")
    copies = ok(classroom, "/paired-copies", edition_id="对照课件-己", code=view["code"])
    expect([member["film"]["samples"] for member in copies["members"]] == [[4], [5]],
           "A recovered publish did not open pickup")


def smoke():
    with TemporaryDirectory(prefix="paired-workshop-") as directory:
        work = Path(directory) / "workshop.sqlite"
        room = Path(directory) / "classroom.sqlite"
        with listening(serve_classroom(room)) as classroom:
            with listening(serve_workshop(work)) as workshop:
                issued = issue_members(workshop)
            expect(ok(classroom, "/health") == {"ready": True}, "Classroom stopped with the workshop")
            check_relay(classroom)
        with listening(serve_classroom(room)) as classroom:
            os.environ["PAIR_CLASSROOM_URL"] = classroom
            with listening(serve_workshop(work)) as workshop:
                expect(ok(classroom, "/health") == {"ready": True}, "Classroom did not reopen")
                members = [ok(workshop, "/films", film_id=item["film"]["id"]) for item in issued]
                book = ok(workshop, "/closeout", shift="周六晚班")
                samples = [member["film"]["samples"] for member in members]
                receipts = [member["receipt"] for member in members]
                expect(samples == [[4], [5]] and members == issued,
                       "Incorrect V1 films or original receipts")
                expect(book["entries"] == receipts, "Incorrect V1 closeout")
                stray = issue_stray_member(workshop)
                book = ok(workshop, "/closeout", shift="周六晚班")
                code = check_paired(workshop, classroom, members)
                check_paired_conflicts(workshop, classroom, members, stray, code)
            copies = ok(classroom, "/paired-copies", edition_id="对照课件-甲", code=code)
            expect(copies["members"] == members,
                   "Classroom did not serve published copies with the workshop stopped")
        with listening(serve_classroom(room)) as classroom:
            os.environ["PAIR_CLASSROOM_URL"] = classroom
            copies = ok(classroom, "/paired-copies", edition_id="对照课件-甲", code=code)
            expect(copies["members"] == members,
                   "Classroom did not serve published copies after reopening")
            with listening(serve_workshop(work)) as workshop:
                published = ok(workshop, "/paired-editions/publish", {"edition_id": "对照课件-甲"})
                expect(published["code"] == code, "Re-publish after reopening changed the code")
                status, _ = request(workshop, "/paired-editions/withdraw",
                                    {"edition_id": "对照课件-甲"})
                expect(status == 409, "Withdraw opened after publish")
                film_ids = [member["film"]["id"] for member in members]
                check_withdraw_first(workshop, classroom, film_ids)
                check_relay_faults(workshop, classroom, film_ids)
                check_resume_after_loss(workshop, classroom, film_ids)
                book_after = ok(workshop, "/closeout", shift="周六晚班")
                expect(book_after == book, "Pairing added ordinary first receipts")
        picked = [member["film"]["samples"] for member in copies["members"]]
        print(json.dumps({"samples": samples, "first_receipts": receipts,
                          "paired": {"edition_id": "对照课件-甲", "code": code,
                                     "picked_samples": picked}}, ensure_ascii=False))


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
