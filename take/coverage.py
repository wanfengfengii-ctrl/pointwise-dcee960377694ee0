from dataclasses import dataclass

from program.alignment import Excerpt, validate_range
from take.meter import validate_meter_samples
from take.session import get_take
from workshop import WorkshopError, coordinate, identifier


@dataclass(frozen=True)
class Coverage:
    take_id: int
    start: int
    stop: int
    count: int
    missing: tuple[int, ...]


def init_meter_samples(db):
    db.execute('''
        CREATE TABLE IF NOT EXISTS meter_samples (
            take_id INTEGER NOT NULL REFERENCES takes(id),
            position INTEGER NOT NULL,
            value INTEGER NOT NULL CHECK (value BETWEEN -10 AND 10),
            PRIMARY KEY (take_id, position)
        )
    ''')


def record_meter_chunk(db, take_id, run_id, start, samples):
    take = get_take(db, take_id)
    identifier(run_id, 'run_id')
    if run_id != take.run_id:
        raise WorkshopError('run_mismatch', 'Chunk uses a different monitor run', 409)
    if take.state != 'open':
        raise WorkshopError('take_closed', 'Closed takes cannot receive chunks', 409)
    values = validate_meter_samples(samples)
    coordinate(start, 'start')
    stop = start + len(values)
    validate_range(start, stop, take.start, take.stop)
    existing = dict(db.execute('''
        SELECT position, value FROM meter_samples
        WHERE take_id = ? AND position >= ? AND position < ?
    ''', (take_id, start, stop)))
    rows = []
    for position, value in enumerate(values, start):
        if position not in existing:
            rows.append((take_id, position, value))
        elif existing[position] != value:
            raise WorkshopError('sample_conflict', 'Overlapping sample differs', 409, position=position)
    db.executemany('INSERT INTO meter_samples VALUES (?, ?, ?)', rows)
    return measure_coverage(db, take_id)


def _ordered_samples(db, take):
    return db.execute('''
        SELECT position, value FROM meter_samples
        WHERE take_id = ? AND position >= ? AND position < ? ORDER BY position
    ''', (take.id, take.start, take.stop)).fetchall()


def _coverage(take, rows):
    positions = {row['position'] for row in rows}
    missing = tuple(position for position in range(take.start, take.stop) if position not in positions)
    return Coverage(take.id, take.start, take.stop, len(positions), missing)


def measure_coverage(db, take_id):
    take = get_take(db, take_id)
    return _coverage(take, _ordered_samples(db, take))


def get_meter_excerpt(db, take_id):
    take = get_take(db, take_id)
    rows = _ordered_samples(db, take)
    coverage = _coverage(take, rows)
    if coverage.missing:
        raise WorkshopError('missing_samples', 'The take still has sample gaps', 409,
                            missing=coverage.missing)
    return Excerpt(take.start, take.stop, tuple(row['value'] for row in rows))
