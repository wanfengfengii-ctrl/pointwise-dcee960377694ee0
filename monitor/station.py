from dataclasses import dataclass

from workshop import WorkshopError, identifier, text


@dataclass(frozen=True)
class Station:
    id: int
    shift: str
    position: str


def init_stations(db):
    db.execute('CREATE TABLE IF NOT EXISTS shifts (name TEXT PRIMARY KEY NOT NULL)')
    db.execute('''
        CREATE TABLE IF NOT EXISTS stations (
            id INTEGER PRIMARY KEY,
            shift TEXT NOT NULL REFERENCES shifts(name),
            position TEXT NOT NULL,
            UNIQUE (shift, position)
        )
    ''')


def open_station(db, shift, position):
    text(shift, 'shift')
    text(position, 'position')
    db.execute('INSERT INTO shifts (name) VALUES (?) ON CONFLICT DO NOTHING', (shift,))
    db.execute('''
        INSERT INTO stations (shift, position) VALUES (?, ?)
        ON CONFLICT (shift, position) DO NOTHING
    ''', (shift, position))
    row = db.execute(
        'SELECT * FROM stations WHERE shift = ? AND position = ?', (shift, position),
    ).fetchone()
    return Station(**row)


def get_station(db, station_id):
    identifier(station_id, 'station_id')
    row = db.execute('SELECT * FROM stations WHERE id = ?', (station_id,)).fetchone()
    if row is None:
        raise WorkshopError('station_not_found', 'Station not found', 404)
    return Station(**row)


def get_shift(db, shift):
    text(shift, 'shift')
    row = db.execute('SELECT name FROM shifts WHERE name = ?', (shift,)).fetchone()
    if row is None:
        raise WorkshopError('shift_not_found', 'Shift not found', 404)
    return row['name']
