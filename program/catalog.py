import json
from dataclasses import dataclass

from workshop import WorkshopError, coordinate, identifier, integer_samples, text


@dataclass(frozen=True)
class Draft:
    id: int
    name: str
    revision: int
    start: int
    stop: int
    samples: tuple[int, ...]


def init_catalog(db):
    db.execute('''
        CREATE TABLE IF NOT EXISTS drafts (
            id INTEGER PRIMARY KEY,
            name TEXT NOT NULL,
            revision INTEGER NOT NULL CHECK (revision > 0),
            start INTEGER NOT NULL,
            stop INTEGER NOT NULL CHECK (stop > start),
            samples TEXT NOT NULL
        )
    ''')


def _validate_samples(start, samples):
    coordinate(start, 'start')
    values = integer_samples(samples, 'samples')
    return coordinate(start + len(values), 'stop'), values


def register_draft(db, name, start, samples):
    text(name, 'name')
    stop, values = _validate_samples(start, samples)
    cursor = db.execute(
        'INSERT INTO drafts (name, revision, start, stop, samples) VALUES (?, 1, ?, ?, ?)',
        (name, start, stop, json.dumps(values)),
    )
    return get_draft(db, cursor.lastrowid)


def update_draft(db, draft_id, expected_revision, start, samples):
    current = get_draft(db, draft_id)
    identifier(expected_revision, 'expected_revision')
    if current.revision != expected_revision:
        raise WorkshopError(
            'stale_revision', 'The draft revision has changed', 409,
            current_revision=current.revision,
        )
    stop, values = _validate_samples(start, samples)
    db.execute(
        'UPDATE drafts SET start = ?, stop = ?, samples = ?, revision = revision + 1 WHERE id = ?',
        (start, stop, json.dumps(values), draft_id),
    )
    return get_draft(db, draft_id)


def get_draft(db, draft_id):
    identifier(draft_id, 'draft_id')
    row = db.execute('SELECT * FROM drafts WHERE id = ?', (draft_id,)).fetchone()
    if row is None:
        raise WorkshopError('draft_not_found', 'Draft not found', 404)
    return Draft(row['id'], row['name'], row['revision'], row['start'], row['stop'],
                 tuple(json.loads(row['samples'])))
