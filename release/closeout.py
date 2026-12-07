import argparse
import json
import sqlite3
from contextlib import closing, contextmanager
from dataclasses import asdict, is_dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from inspect import signature
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from urllib.parse import parse_qs, urlencode, urlsplit
from urllib.request import Request, urlopen

from editing.audition import Audition, create_audition, init_auditions, resolve_audition
from monitor.playout import get_monitor_run, init_playouts, send_monitor
from monitor.readback import init_readbacks, read_actual
from monitor.settings import get_plan, init_settings, save_plan
from monitor.station import get_shift, init_stations, open_station
from program.alignment import Excerpt, align_excerpt
from program.catalog import get_draft, init_catalog, register_draft, update_draft
from program.preview import preview_draft
from program.publish import get_frozen_program, init_publications, publish_program
from release.collection import collect_film
from release.issue import init_films, issue_film
from release.paired import init_paired_editions, paired_dispatch
from release.receipt import init_receipts, list_first_receipts
from seal.freeze import freeze_take, init_seals
from seal.lookup import get_seal
from seal.retire import get_retirement_status, retire_take_readback
from take.coverage import init_meter_samples, measure_coverage, record_meter_chunk
from take.meter import simulate_meter, validate_voice_samples
from take.session import get_take, init_takes, open_take
from workshop import WorkshopError, connect_database, coordinate


def list_closeout(db, shift):
    return {'shift': get_shift(db, shift), 'entries': list_first_receipts(db, shift)}


def initialize_workshop(path):
    with closing(connect_database(path)) as db, db:
        db.execute('BEGIN IMMEDIATE')
        for initialize in (
            init_catalog, init_publications, init_stations, init_settings,
            init_playouts, init_readbacks, init_takes, init_meter_samples,
            init_seals, init_auditions, init_films, init_receipts,
            init_paired_editions,
        ):
            initialize(db)


def _send(db, station_id, program_id, start, stop, effective_offset):
    run, readback = send_monitor(db, station_id, program_id, start, stop, effective_offset)
    return {'run': run, 'readback': readback}


def _simulate(db, run_id, start, voice):
    values = validate_voice_samples(voice)
    coordinate(start, 'start')
    actual = read_actual(db, run_id)
    excerpt = align_excerpt(Excerpt(actual.start, actual.stop, actual.samples),
                            start, start + len(values))
    return Excerpt(excerpt.start, excerpt.stop, simulate_meter(values, excerpt.samples))


def _start_take(db, run_id, start, stop, sample_start, samples):
    take = open_take(db, run_id, start, stop)
    coverage = record_meter_chunk(db, take.id, run_id, sample_start, samples)
    return {'take': take, 'coverage': coverage}


def _read_take(db, take_id):
    return {'take': get_take(db, take_id), 'coverage': measure_coverage(db, take_id)}


def _issue(db, request_id, audition_id):
    film, receipt = issue_film(db, request_id, audition_id)
    return {'film': film, 'receipt': receipt}


_GET = {
    '/drafts': (get_draft, 'draft_id', int),
    '/programs': (get_frozen_program, 'program_id', int),
    '/plans': (get_plan, 'station_id', int),
    '/runs': (get_monitor_run, 'run_id', int),
    '/readbacks': (read_actual, 'run_id', int),
    '/takes': (_read_take, 'take_id', int),
    '/seals': (get_seal, 'seal_id', int),
    '/retirements': (get_retirement_status, 'take_id', int),
    '/auditions': (resolve_audition, 'audition_id', int),
    '/films': (collect_film, 'film_id', int),
    '/closeout': (list_closeout, 'shift', str),
}
_POST = {
    '/drafts': register_draft,
    '/previews': preview_draft,
    '/programs': publish_program,
    '/stations': open_station,
    '/plans': save_plan,
    '/runs': _send,
    '/meter-simulations': _simulate,
    '/takes': _start_take,
    '/seals': freeze_take,
    '/retirements': retire_take_readback,
    '/auditions': create_audition,
    '/films': _issue,
}
_PATCH = {'/drafts': update_draft, '/takes': record_meter_chunk}
_READ_POSTS = {'/meter-simulations', '/previews'}
_PAIRED_POSTS = {
    '/paired-editions': 'register',
    '/paired-editions/publish': 'publish',
    '/paired-editions/withdraw': 'withdraw',
}


def _paired_endpoint(handler):
    target = urlsplit(handler.path)
    if handler.command == 'GET' and target.path == '/paired-editions':
        query = parse_qs(target.query, keep_blank_values=True)
        if query.keys() != {'edition_id'} or len(query['edition_id']) != 1:
            raise WorkshopError('invalid_request', 'Expected one edition_id query parameter', 400)
        return 'describe', {'edition_id': query['edition_id'][0]}
    action = _PAIRED_POSTS.get(target.path) if handler.command == 'POST' else None
    if action is None:
        return None
    if target.query:
        raise WorkshopError('invalid_request', 'Send parameters in the JSON body', 400)
    body = handler._read_body()
    expected = {'edition_id', 'film_ids'} if action == 'register' else {'edition_id'}
    if set(body.keys()) != expected:
        raise WorkshopError('invalid_request', f'Expected JSON fields {sorted(expected)}', 400)
    return action, body


def _encode(value):
    if is_dataclass(value):
        return asdict(value)
    raise TypeError(f'Cannot serialize {type(value).__name__}')


def _error_body(error):
    return {'error': {'code': error.code, 'message': str(error), **error.details}}


def _handler(path):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format, *args):
            return

        def do_GET(self):
            self._dispatch()

        def do_POST(self):
            self._dispatch()

        def do_PATCH(self):
            self._dispatch()

        def _send_json(self, status, payload):
            body = json.dumps(payload, default=_encode, ensure_ascii=True).encode('utf-8')
            self.send_response(status)
            self.send_header('Content-Type', 'application/json; charset=utf-8')
            self.send_header('Content-Length', str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _read_body(self):
            if self.headers.get_content_type() != 'application/json':
                raise WorkshopError('invalid_request', 'Expected application/json', 400)
            try:
                length = int(self.headers.get('Content-Length', '0'))
                if not 0 < length <= 1_048_576:
                    raise ValueError('invalid body length')
                payload = json.loads(self.rfile.read(length).decode('utf-8'))
            except (ValueError, RecursionError) as exc:
                raise WorkshopError('invalid_request', 'Expected a UTF-8 JSON object up to 1 MiB', 400) from exc
            if not isinstance(payload, dict):
                raise WorkshopError('invalid_request', 'Expected a JSON object', 400)
            return payload

        def _route(self):
            target = urlsplit(self.path)
            if self.command == 'GET' and target.path in _GET:
                fn, arg, convert = _GET[target.path]
                query = parse_qs(target.query, keep_blank_values=True)
                if query.keys() != {arg} or len(query[arg]) != 1:
                    raise WorkshopError('invalid_request', f'Expected one {arg} query parameter', 400)
                try:
                    value = convert(query[arg][0])
                except ValueError as exc:
                    raise WorkshopError('invalid_request', f'Invalid {arg} query parameter', 400) from exc
                return fn, {arg: value}, False
            routes = {'POST': _POST, 'PATCH': _PATCH}.get(self.command, {})
            if target.path not in routes:
                raise WorkshopError('route_not_found', 'Endpoint not found', 404)
            if target.query:
                raise WorkshopError('invalid_request', 'Send parameters in the JSON body', 400)
            return routes[target.path], self._read_body(), target.path not in _READ_POSTS

        def _dispatch(self):
            try:
                paired = _paired_endpoint(self)
                if paired is not None:
                    action, params = paired
                    status, view = paired_dispatch(path, action, params)
                    self._send_json(status, view)
                    return
                fn, params, writes = self._route()
                with closing(connect_database(path)) as db, db:
                    try:
                        signature(fn).bind(db, **params)
                    except TypeError as exc:
                        raise WorkshopError('invalid_request', str(exc), 400) from exc
                    db.execute('BEGIN IMMEDIATE' if writes else 'BEGIN')
                    result = fn(db, **params)
            except WorkshopError as exc:
                self._send_json(exc.status, _error_body(exc))
                return
            except sqlite3.OperationalError as exc:
                if getattr(exc, 'sqlite_errorcode', 0) & 255 not in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED):
                    raise
                error = WorkshopError('database_busy', 'The workshop is busy, retry the request', 503)
                self._send_json(error.status, _error_body(error))
                return
            if self.command == 'POST' and isinstance(result, Audition) and result.samples is None:
                error = WorkshopError('mix_undetermined', 'The whole excerpt cannot be determined', 409)
                self._send_json(error.status, {**_error_body(error), 'audition': result})
                return
            self._send_json(200, result)

    return Handler


def serve_workshop(path, port=0):
    initialize_workshop(path)
    return ThreadingHTTPServer(('127.0.0.1', port), _handler(path))


@contextmanager
def running_workshop(path):
    with serve_workshop(path) as server:
        worker = Thread(target=server.serve_forever, kwargs={'poll_interval': 0.02})
        worker.start()
        try:
            yield f'http://127.0.0.1:{server.server_port}'
        finally:
            server.shutdown()
            worker.join()


def _demo_request(base, endpoint, payload=None, **query):
    url = base + endpoint
    if query:
        url += '?' + urlencode(query)
    data = None if payload is None else json.dumps(payload).encode('utf-8')
    with urlopen(Request(url, data=data, headers={'Content-Type': 'application/json'}), timeout=5) as response:
        return json.load(response)


def _demo_program(base, name, start, samples):
    draft = _demo_request(base, '/drafts', {'name': name, 'start': start, 'samples': samples})
    span = {'start': start, 'stop': start + len(samples)}
    preview = _demo_request(base, '/previews', {'draft_id': draft['id'], **span})
    return _demo_request(base, '/programs', {
        'draft_id': draft['id'], 'revision': preview['revision'], **span,
    })


def _demo():
    sample_path = Path(__file__).resolve().parents[1] / 'samples' / 'workday.json'
    sample = json.loads(sample_path.read_text(encoding='utf-8'))
    start = sample['start']
    span = {'start': start, 'stop': start + len(sample['practice'])}
    with TemporaryDirectory(prefix='workshop-demo-') as folder:
        db = Path(folder) / 'workshop.sqlite'
        with running_workshop(db) as base:
            practice = _demo_program(base, '排练底声', start, sample['practice'])
            station = _demo_request(base, '/stations', {'shift': sample['shift'], 'position': sample['station']})
            _demo_request(base, '/plans', {'station_id': station['id'], 'offset': sample['planned_offset']})
            playout = _demo_request(base, '/runs', {
                'station_id': station['id'], 'program_id': practice['id'], **span,
                'effective_offset': sample['effective_offset'],
            })
            run_id = playout['run']['id']
            meter = _demo_request(base, '/meter-simulations', {'run_id': run_id, 'start': start, 'voice': sample['voice']})
            take = _demo_request(base, '/takes', {
                'run_id': run_id, **span, 'sample_start': start, 'samples': meter['samples'],
            })
            seal = _demo_request(base, '/seals', {'take_id': take['take']['id']})
            retired = _demo_request(base, '/retirements', {'take_id': take['take']['id']})
            bed = _demo_program(base, '签发底声', start, sample['replacement'])
        with running_workshop(db) as base:
            audition = _demo_request(base, '/auditions', {'seal_id': seal['id'], 'program_id': bed['id'], **span})
            issued = _demo_request(base, '/films', {'request_id': sample['request_id'], 'audition_id': audition['id']})
            _demo_program(base, '下一版底声', start, sample['later_bed'])
        with running_workshop(db) as base:
            collected = _demo_request(base, '/films', film_id=issued['film']['id'])
            ledger = _demo_request(base, '/closeout', shift=sample['shift'])
    measured = {'actual_monitor': playout['readback']['samples'], 'meter': meter['samples'],
                'retired': retired['retired'], 'audition': audition['samples']}
    expected = {'actual_monitor': [4, 6], 'meter': [5, 8], 'retired': True, 'audition': [4, 7]}
    if measured != expected or collected != issued or ledger['entries'] != [issued['receipt']]:
        raise RuntimeError('Workday demo did not produce the expected audition and original delivery')
    if collected['film']['samples'] != [4, 7] or collected['film']['program_id'] != bed['id']:
        raise RuntimeError('Workday demo collected a different film or program')
    print('POINTWISE_SCENARIO ' + json.dumps({
        'case_id': 'V8', 'input': sample, 'expected': expected, 'actual': measured,
        'downstream_expected': {'samples': [4, 7], 'program_id': bed['id'], 'original_receipt': True},
        'downstream_actual': {'samples': collected['film']['samples'],
                              'program_id': collected['film']['program_id'],
                              'original_receipt': collected['receipt'] == issued['receipt']},
        'code_paths': ['monitor/playout.py', 'seal/freeze.py', 'seal/retire.py', 'editing/mix.py',
                       'release/issue.py', 'release/collection.py'],
        'oracle': '2,4 + 2 = 4,6; 1,2 + 4,6 = 5,8; 1,2 + 3,5 = 4,7; compare original receipt after restart',
    }, ensure_ascii=False))


def main(argv=None):
    parser = argparse.ArgumentParser(description='Community dubbing workshop')
    commands = parser.add_subparsers(dest='command', required=True)
    serve = commands.add_parser('serve')
    serve.add_argument('--database', required=True, type=Path)
    serve.add_argument('--port', default=8765, type=int)
    commands.add_parser('demo')
    args = parser.parse_args(argv)
    if args.command == 'demo':
        _demo()
        return
    with serve_workshop(args.database, args.port) as server:
        print(f'Listening on http://127.0.0.1:{server.server_port}', flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            return


if __name__ == '__main__':
    main()
