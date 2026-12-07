import json
from contextlib import closing
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

from workshop import WorkshopError, connect_database


def init_classroom(db):
    db.execute('''
        CREATE TABLE IF NOT EXISTS paired_stock (
            edition_id TEXT PRIMARY KEY,
            members TEXT NOT NULL
        )
    ''')
    db.execute('''
        CREATE TABLE IF NOT EXISTS paired_publications (
            edition_id TEXT PRIMARY KEY REFERENCES paired_stock (edition_id),
            code TEXT NOT NULL
        )
    ''')


def _nonempty_text(value, label):
    if type(value) is not str or not value.strip():
        raise WorkshopError('invalid_request', f'{label} must be nonempty text', 400)
    return value


def _members(value):
    if not isinstance(value, list) or len(value) != 2:
        raise WorkshopError('invalid_request',
                            'members must list the two issued films in teaching order', 400)
    for member in value:
        if (not isinstance(member, dict) or not isinstance(member.get('film'), dict)
                or not isinstance(member.get('receipt'), dict)):
            raise WorkshopError('invalid_request',
                                'Each member must carry the original film and receipt', 400)
    return value


def register_shipment(db, edition_id, members):
    edition_id = _nonempty_text(edition_id, 'edition_id')
    members = _members(members)
    row = db.execute('SELECT members FROM paired_stock WHERE edition_id = ?',
                     (edition_id,)).fetchone()
    if row is not None:
        if json.loads(row['members']) != members:
            raise WorkshopError('shipment_conflict',
                                'Different paired stock is already stored for this edition', 409)
    else:
        db.execute('INSERT INTO paired_stock (edition_id, members) VALUES (?, ?)',
                   (edition_id, json.dumps(members)))
    return {'edition_id': edition_id, 'status': 'stocked'}


def register_publication(db, edition_id, code):
    edition_id = _nonempty_text(edition_id, 'edition_id')
    code = _nonempty_text(code, 'code')
    stock = db.execute('SELECT 1 FROM paired_stock WHERE edition_id = ?',
                       (edition_id,)).fetchone()
    if stock is None:
        raise WorkshopError('edition_not_found',
                            'No paired stock is stored for this edition', 404)
    row = db.execute('SELECT code FROM paired_publications WHERE edition_id = ?',
                     (edition_id,)).fetchone()
    if row is not None:
        if row['code'] != code:
            raise WorkshopError('publication_conflict',
                                'A different code is already published for this edition', 409)
    else:
        db.execute('INSERT INTO paired_publications (edition_id, code) VALUES (?, ?)',
                   (edition_id, code))
    return {'edition_id': edition_id, 'status': 'published'}


def collect_paired_copies(db, edition_id, code):
    row = db.execute('''
        SELECT s.members AS members, p.code AS code
        FROM paired_stock s JOIN paired_publications p ON p.edition_id = s.edition_id
        WHERE s.edition_id = ?
    ''', (edition_id,)).fetchone()
    if row is None or row['code'] != code:
        raise WorkshopError('copies_not_found',
                            'No published paired copies for these parameters', 404)
    return {'edition_id': edition_id, 'members': json.loads(row['members'])}


class ClassroomHandler(BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        return

    def send_json(self, status, payload):
        body = json.dumps(payload).encode('utf-8')
        self.send_response(status)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def not_found(self):
        self.send_json(404, {'error': {'code': 'route_not_found', 'message': 'Endpoint not found'}})

    def _error(self, error):
        self.send_json(error.status,
                       {'error': {'code': error.code, 'message': str(error), **error.details}})

    def _read_body(self):
        if self.headers.get_content_type() != 'application/json':
            raise WorkshopError('invalid_request', 'Expected application/json', 400)
        try:
            length = int(self.headers.get('Content-Length', '0'))
            if not 0 < length <= 1_048_576:
                raise ValueError('invalid body length')
            payload = json.loads(self.rfile.read(length).decode('utf-8'))
        except (ValueError, RecursionError) as exc:
            raise WorkshopError('invalid_request',
                                'Expected a UTF-8 JSON object up to 1 MiB', 400) from exc
        if not isinstance(payload, dict):
            raise WorkshopError('invalid_request', 'Expected a JSON object', 400)
        return payload

    def _query(self, target, fields):
        query = parse_qs(target.query, keep_blank_values=True)
        if query.keys() != set(fields) or any(len(query[field]) != 1 for field in fields):
            raise WorkshopError('invalid_request',
                                f'Expected query parameters {sorted(fields)}', 400)
        return {field: _nonempty_text(query[field][0], field) for field in fields}

    def do_GET(self):
        target = urlsplit(self.path)
        try:
            if target.path == '/health':
                self.send_json(200, {'ready': True})
                return
            if target.path == '/paired-copies':
                params = self._query(target, ('edition_id', 'code'))
                with closing(connect_database(self.server.database)) as db:
                    result = collect_paired_copies(db, params['edition_id'], params['code'])
                self.send_json(200, result)
                return
            self.not_found()
        except WorkshopError as exc:
            self._error(exc)

    def do_POST(self):
        target = urlsplit(self.path)
        try:
            if target.path in ('/paired-shipments', '/paired-publications'):
                if target.query:
                    raise WorkshopError('invalid_request',
                                        'Send parameters in the JSON body', 400)
                body = self._read_body()
                with closing(connect_database(self.server.database)) as db, db:
                    db.execute('BEGIN IMMEDIATE')
                    if target.path == '/paired-shipments':
                        if set(body.keys()) != {'edition_id', 'members'}:
                            raise WorkshopError('invalid_request',
                                                'Expected edition_id and members', 400)
                        result = register_shipment(db, body['edition_id'], body['members'])
                    else:
                        if set(body.keys()) != {'edition_id', 'code'}:
                            raise WorkshopError('invalid_request',
                                                'Expected edition_id and code', 400)
                        result = register_publication(db, body['edition_id'], body['code'])
                self.send_json(200, result)
                return
            self.not_found()
        except WorkshopError as exc:
            self._error(exc)


def serve_classroom(path, port=0):
    with closing(connect_database(path)) as db, db:
        db.execute('BEGIN IMMEDIATE')
        init_classroom(db)
    server = ThreadingHTTPServer(('127.0.0.1', port), ClassroomHandler)
    server.database = path
    return server
