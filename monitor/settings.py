import json
from dataclasses import dataclass

from monitor.station import get_station
from program.alignment import Excerpt
from workshop import integer


@dataclass(frozen=True)
class MonitorSettings:
    station_id: int
    offset: int


def init_settings(db):
    db.execute('''
        CREATE TABLE IF NOT EXISTS monitor_plans (
            station_id INTEGER PRIMARY KEY REFERENCES stations(id),
            offset TEXT NOT NULL
        )
    ''')


def validate_settings(offset):
    return integer(offset, 'offset')


def save_plan(db, station_id, offset):
    get_station(db, station_id)
    validate_settings(offset)
    db.execute('''
        INSERT INTO monitor_plans (station_id, offset) VALUES (?, ?)
        ON CONFLICT (station_id) DO UPDATE SET offset = excluded.offset
    ''', (station_id, json.dumps(offset)))
    return MonitorSettings(station_id, offset)


def get_plan(db, station_id):
    get_station(db, station_id)
    row = db.execute('SELECT offset FROM monitor_plans WHERE station_id = ?', (station_id,)).fetchone()
    offset = 0 if row is None else json.loads(row['offset'])
    return MonitorSettings(station_id, offset)


def apply_settings(excerpt, offset):
    validate_settings(offset)
    samples = tuple(sample + offset for sample in excerpt.samples)
    return Excerpt(excerpt.start, excerpt.stop, samples)
