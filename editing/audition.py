import json
from dataclasses import dataclass

from editing.alignment import align_selection
from editing.mix import mix_excerpt
from editing.selection import select_sources
from workshop import WorkshopError, identifier


@dataclass(frozen=True)
class Audition:
    id: int
    seal_id: int
    program_id: int
    shift: str
    start: int
    stop: int
    status: str
    samples: tuple[int, ...] | None
    uncertain_positions: tuple[int, ...]


def init_auditions(db):
    db.execute('''
        CREATE TABLE IF NOT EXISTS auditions (
            id INTEGER PRIMARY KEY,
            seal_id INTEGER NOT NULL REFERENCES seals(id),
            program_id INTEGER NOT NULL REFERENCES programs(id),
            shift TEXT NOT NULL REFERENCES shifts(name),
            start INTEGER NOT NULL,
            stop INTEGER NOT NULL CHECK (stop > start),
            samples TEXT,
            uncertain_positions TEXT NOT NULL
        )
    ''')


def create_audition(db, seal_id, program_id, start, stop):
    selection = select_sources(db, seal_id, program_id, start, stop)
    mix = mix_excerpt(align_selection(selection))
    samples = None if mix.samples is None else json.dumps(mix.samples)
    cursor = db.execute('''
        INSERT INTO auditions (seal_id, program_id, shift, start, stop, samples, uncertain_positions)
        VALUES (?, ?, ?, ?, ?, ?, ?)
    ''', (seal_id, program_id, selection.seal.provenance.shift, start, stop, samples,
          json.dumps(mix.uncertain_positions)))
    return resolve_audition(db, cursor.lastrowid)


def resolve_audition(db, audition_id):
    identifier(audition_id, 'audition_id')
    row = db.execute('SELECT * FROM auditions WHERE id = ?', (audition_id,)).fetchone()
    if row is None:
        raise WorkshopError('audition_not_found', 'Audition not found', 404)
    fields = dict(row)
    fields['uncertain_positions'] = tuple(json.loads(fields['uncertain_positions']))
    if fields['samples'] is None:
        fields['status'] = 'undetermined'
    else:
        fields['status'] = 'determinate'
        fields['samples'] = tuple(json.loads(fields['samples']))
    return Audition(**fields)
