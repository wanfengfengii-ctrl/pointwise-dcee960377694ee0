import json
from dataclasses import dataclass

from workshop import WorkshopError, identifier


@dataclass(frozen=True)
class Readback:
    run_id: int
    start: int
    stop: int
    samples: tuple[int, ...]


def init_readbacks(db):
    db.execute('''
        CREATE TABLE IF NOT EXISTS readbacks (
            run_id INTEGER PRIMARY KEY REFERENCES monitor_runs(id),
            start INTEGER NOT NULL,
            stop INTEGER NOT NULL CHECK (stop > start),
            samples TEXT NOT NULL
        )
    ''')


def save_readback(db, run_id, excerpt):
    db.execute('INSERT INTO readbacks VALUES (?, ?, ?, ?)',
               (run_id, excerpt.start, excerpt.stop, json.dumps(excerpt.samples)))
    return Readback(run_id, excerpt.start, excerpt.stop, excerpt.samples)


def read_actual(db, run_id):
    identifier(run_id, 'run_id')
    row = db.execute('SELECT * FROM readbacks WHERE run_id = ?', (run_id,)).fetchone()
    if row is None:
        raise WorkshopError('readback_not_found', 'Temporary readback is unavailable', 404)
    return Readback(row['run_id'], row['start'], row['stop'], tuple(json.loads(row['samples'])))


def retire_readback(db, run_id):
    identifier(run_id, 'run_id')
    cursor = db.execute('DELETE FROM readbacks WHERE run_id = ?', (run_id,))
    return cursor.rowcount == 1
