import json
from dataclasses import dataclass

from program.preview import preview_draft
from workshop import WorkshopError, identifier


@dataclass(frozen=True)
class FrozenProgram:
    id: int
    draft_id: int
    revision: int
    start: int
    stop: int
    samples: tuple[int, ...]


def init_publications(db):
    db.execute('''
        CREATE TABLE IF NOT EXISTS programs (
            id INTEGER PRIMARY KEY,
            draft_id INTEGER NOT NULL REFERENCES drafts(id),
            revision INTEGER NOT NULL,
            start INTEGER NOT NULL,
            stop INTEGER NOT NULL CHECK (stop > start),
            samples TEXT NOT NULL
        )
    ''')


def publish_program(db, draft_id, revision, start, stop):
    identifier(revision, 'revision')
    preview = preview_draft(db, draft_id, start, stop)
    if preview.revision != revision:
        raise WorkshopError(
            'stale_revision', 'Preview the current draft before publication', 409,
            current_revision=preview.revision,
        )
    cursor = db.execute('''
        INSERT INTO programs (draft_id, revision, start, stop, samples)
        VALUES (?, ?, ?, ?, ?)
    ''', (draft_id, revision, preview.start, preview.stop, json.dumps(preview.samples)))
    return get_frozen_program(db, cursor.lastrowid)


def get_frozen_program(db, program_id):
    identifier(program_id, 'program_id')
    row = db.execute('SELECT * FROM programs WHERE id = ?', (program_id,)).fetchone()
    if row is None:
        raise WorkshopError('program_not_found', 'Frozen program not found', 404)
    return FrozenProgram(row['id'], row['draft_id'], row['revision'], row['start'], row['stop'],
                         tuple(json.loads(row['samples'])))
