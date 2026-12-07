import json
import os
import secrets
from contextlib import closing
from dataclasses import asdict, dataclass, replace
from http.client import HTTPConnection, HTTPException
from urllib.parse import urlsplit

from release.collection import collect_film
from workshop import WorkshopError, connect_database

STATUSES = ('preparing', 'ready', 'published', 'withdrawn')


def init_paired_editions(db):
    db.execute('''
        CREATE TABLE IF NOT EXISTS paired_editions (
            edition_id TEXT PRIMARY KEY,
            film_ids TEXT NOT NULL,
            members TEXT NOT NULL,
            code TEXT NOT NULL,
            status TEXT NOT NULL CHECK (status IN ('preparing', 'ready', 'published', 'withdrawn'))
        )
    ''')


@dataclass(frozen=True)
class PairedEdition:
    edition_id: str
    film_ids: tuple
    members: tuple
    code: str
    status: str


class ClassroomUnreachable(Exception):
    pass


class ClassroomClient:
    def __init__(self, base_url, timeout=5):
        self.base_url = base_url
        self.timeout = timeout

    def post(self, path, payload):
        if not self.base_url:
            raise ClassroomUnreachable('No classroom peer is configured')
        target = urlsplit(self.base_url)
        body = json.dumps(payload).encode('utf-8')
        try:
            with closing(HTTPConnection(target.hostname, target.port or 80,
                                        timeout=self.timeout)) as connection:
                connection.request('POST', path, body=body,
                                   headers={'Content-Type': 'application/json'})
                response = connection.getresponse()
                data = response.read()
        except (HTTPException, OSError) as exc:
            raise ClassroomUnreachable(f'The classroom is unreachable: {exc}') from exc
        if response.status == 200:
            return json.loads(data)
        if response.status == 409:
            raise WorkshopError('edition_conflict',
                                'The classroom holds conflicting paired records', 409)
        raise ClassroomUnreachable(f'The classroom answered {response.status}')


def classroom_client():
    return ClassroomClient(os.environ.get('PAIR_CLASSROOM_URL'))


def _from_row(row):
    return PairedEdition(row['edition_id'], tuple(json.loads(row['film_ids'])),
                         tuple(json.loads(row['members'])), row['code'], row['status'])


def _find_edition(db, edition_id):
    row = db.execute('SELECT * FROM paired_editions WHERE edition_id = ?',
                     (edition_id,)).fetchone()
    return None if row is None else _from_row(row)


def _require_edition(db, edition_id):
    edition = _find_edition(db, edition_id)
    if edition is None:
        raise WorkshopError('edition_not_found', 'Paired edition not found', 404)
    return edition


def _reload(db_path, edition_id):
    with closing(connect_database(db_path)) as db:
        return _require_edition(db, edition_id)


def _edition_id(value):
    if type(value) is not str or not value.strip():
        raise WorkshopError('invalid_request', 'edition_id must be nonempty text', 400)
    return value


def _film_ids(value):
    if not isinstance(value, (list, tuple)) or len(value) != 2:
        raise WorkshopError('invalid_request',
                            'film_ids must list two distinct film ids in teaching order', 400)
    film_ids = []
    for item in value:
        if type(item) is not int or item < 1:
            raise WorkshopError('invalid_request', 'film_ids must be positive integers', 400)
        film_ids.append(item)
    if film_ids[0] == film_ids[1]:
        raise WorkshopError('invalid_request', 'film_ids must be distinct', 400)
    return tuple(film_ids)


def _member_payload(db, film_id):
    collected = collect_film(db, film_id)
    return {'film': asdict(collected.film), 'receipt': asdict(collected.receipt)}


def _check_compatible(members):
    first, second = (member['film'] for member in members)
    if any(first[key] != second[key] for key in ('shift', 'seal_id', 'start', 'stop')):
        raise WorkshopError('edition_conflict',
                            'Paired films must share shift, seal and half-open range', 409)


def _teacher_view(edition):
    view = {'edition_id': edition.edition_id,
            'film_ids': list(edition.film_ids),
            'status': edition.status}
    if edition.status == 'published':
        view['code'] = edition.code
    return view


def _teacher_response(edition):
    return (202 if edition.status == 'preparing' else 200), _teacher_view(edition)


def _ship(db_path, client, edition):
    try:
        client.post('/paired-shipments', {'edition_id': edition.edition_id,
                                          'members': list(edition.members)})
    except ClassroomUnreachable:
        return
    with closing(connect_database(db_path)) as db, db:
        db.execute('BEGIN IMMEDIATE')
        db.execute('''
            UPDATE paired_editions SET status = 'ready'
            WHERE edition_id = ? AND status = 'preparing'
        ''', (edition.edition_id,))


def register_paired_edition(db_path, client, edition_id, film_ids):
    edition_id = _edition_id(edition_id)
    film_ids = _film_ids(film_ids)
    with closing(connect_database(db_path)) as db, db:
        db.execute('BEGIN IMMEDIATE')
        edition = _find_edition(db, edition_id)
        if edition is None:
            members = tuple(_member_payload(db, film_id) for film_id in film_ids)
            _check_compatible(members)
            edition = PairedEdition(edition_id, film_ids, members,
                                    secrets.token_hex(16), 'preparing')
            db.execute('''
                INSERT INTO paired_editions (edition_id, film_ids, members, code, status)
                VALUES (?, ?, ?, ?, ?)
            ''', (edition_id, json.dumps(film_ids), json.dumps(members),
                  edition.code, 'preparing'))
        elif edition.film_ids != film_ids:
            raise WorkshopError('edition_conflict',
                                'Paired edition already registered with different films', 409)
    if edition.status == 'preparing':
        _ship(db_path, client, edition)
        edition = _reload(db_path, edition_id)
    return _teacher_response(edition)


def publish_paired_edition(db_path, client, edition_id):
    edition_id = _edition_id(edition_id)
    with closing(connect_database(db_path)) as db, db:
        db.execute('BEGIN IMMEDIATE')
        edition = _require_edition(db, edition_id)
        if edition.status == 'withdrawn':
            raise WorkshopError('edition_conflict',
                                'Paired edition already withdrawn', 409)
        if edition.status == 'ready':
            db.execute('''
                UPDATE paired_editions SET status = 'published'
                WHERE edition_id = ? AND status = 'ready'
            ''', (edition_id,))
            edition = replace(edition, status='published')
    if edition.status == 'preparing':
        return 202, _teacher_view(edition)
    try:
        client.post('/paired-publications', {'edition_id': edition.edition_id,
                                             'code': edition.code})
    except ClassroomUnreachable:
        return 202, _teacher_view(edition)
    return 200, _teacher_view(edition)


def withdraw_paired_edition(db_path, edition_id):
    edition_id = _edition_id(edition_id)
    with closing(connect_database(db_path)) as db, db:
        db.execute('BEGIN IMMEDIATE')
        edition = _require_edition(db, edition_id)
        if edition.status == 'published':
            raise WorkshopError('edition_conflict',
                                'Paired edition already published', 409)
        if edition.status != 'withdrawn':
            db.execute('''
                UPDATE paired_editions SET status = 'withdrawn'
                WHERE edition_id = ? AND status IN ('preparing', 'ready')
            ''', (edition_id,))
            edition = replace(edition, status='withdrawn')
    return 200, _teacher_view(edition)


def describe_paired_edition(db_path, edition_id):
    edition_id = _edition_id(edition_id)
    with closing(connect_database(db_path)) as db:
        edition = _require_edition(db, edition_id)
    return 200, _teacher_view(edition)


def paired_dispatch(db_path, action, params):
    if action == 'register':
        return register_paired_edition(db_path, classroom_client(),
                                       params.get('edition_id'), params.get('film_ids'))
    if action == 'publish':
        return publish_paired_edition(db_path, classroom_client(), params.get('edition_id'))
    if action == 'withdraw':
        return withdraw_paired_edition(db_path, params.get('edition_id'))
    if action == 'describe':
        return describe_paired_edition(db_path, params.get('edition_id'))
    raise WorkshopError('route_not_found', 'Endpoint not found', 404)
