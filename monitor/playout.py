import json
from dataclasses import dataclass

from monitor.readback import save_readback
from monitor.settings import apply_settings, get_plan
from program.alignment import Excerpt, align_excerpt
from program.publish import get_frozen_program
from workshop import WorkshopError, identifier


@dataclass(frozen=True)
class MonitorRun:
    id: int
    station_id: int
    shift: str
    program_id: int
    start: int
    stop: int
    planned_offset: int


def init_playouts(db):
    db.execute('''
        CREATE TABLE IF NOT EXISTS monitor_runs (
            id INTEGER PRIMARY KEY,
            station_id INTEGER NOT NULL REFERENCES stations(id),
            program_id INTEGER NOT NULL REFERENCES programs(id),
            start INTEGER NOT NULL,
            stop INTEGER NOT NULL CHECK (stop > start),
            planned_offset TEXT NOT NULL
        )
    ''')


def send_monitor(db, station_id, program_id, start, stop, effective_offset):
    plan = get_plan(db, station_id)
    program = get_frozen_program(db, program_id)
    excerpt = align_excerpt(Excerpt(program.start, program.stop, program.samples), start, stop)
    actual = apply_settings(excerpt, effective_offset)
    cursor = db.execute('''
        INSERT INTO monitor_runs (station_id, program_id, start, stop, planned_offset)
        VALUES (?, ?, ?, ?, ?)
    ''', (station_id, program_id, start, stop, json.dumps(plan.offset)))
    run_id = cursor.lastrowid
    readback = save_readback(db, run_id, actual)
    return get_monitor_run(db, run_id), readback


def get_monitor_run(db, run_id):
    identifier(run_id, 'run_id')
    row = db.execute('''
        SELECT r.*, s.shift FROM monitor_runs AS r
        JOIN stations AS s ON s.id = r.station_id
        WHERE r.id = ?
    ''', (run_id,)).fetchone()
    if row is None:
        raise WorkshopError('run_not_found', 'Monitor run not found', 404)
    values = dict(row)
    values['planned_offset'] = json.loads(values['planned_offset'])
    return MonitorRun(**values)
