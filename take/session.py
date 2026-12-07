from dataclasses import dataclass

from monitor.playout import get_monitor_run
from monitor.readback import read_actual
from program.alignment import validate_range
from workshop import WorkshopError, identifier


@dataclass(frozen=True)
class TakeSession:
    id: int
    run_id: int
    start: int
    stop: int
    state: str


def init_takes(db):
    db.execute('''
        CREATE TABLE IF NOT EXISTS takes (
            id INTEGER PRIMARY KEY,
            run_id INTEGER NOT NULL UNIQUE REFERENCES monitor_runs(id),
            start INTEGER NOT NULL,
            stop INTEGER NOT NULL CHECK (stop > start),
            state TEXT NOT NULL CHECK (state IN ('open', 'closed'))
        )
    ''')


def open_take(db, run_id, start, stop):
    run = get_monitor_run(db, run_id)
    validate_range(start, stop, run.start, run.stop)
    existing = db.execute('SELECT id FROM takes WHERE run_id = ?', (run_id,)).fetchone()
    if existing is not None:
        raise WorkshopError('run_used', 'This monitor run already belongs to a take', 409,
                            take_id=existing['id'])
    read_actual(db, run_id)
    cursor = db.execute(
        "INSERT INTO takes (run_id, start, stop, state) VALUES (?, ?, ?, 'open')",
        (run_id, start, stop),
    )
    return get_take(db, cursor.lastrowid)


def get_take(db, take_id):
    identifier(take_id, 'take_id')
    row = db.execute('SELECT * FROM takes WHERE id = ?', (take_id,)).fetchone()
    if row is None:
        raise WorkshopError('take_not_found', 'Take not found', 404)
    return TakeSession(**row)
