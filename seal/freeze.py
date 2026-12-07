import json
from dataclasses import asdict

from seal.lookup import get_seal, get_seal_for_take
from seal.provenance import bind_provenance
from take.finish import finish_take


def init_seals(db):
    db.execute('''
        CREATE TABLE IF NOT EXISTS seals (
            id INTEGER PRIMARY KEY,
            take_id INTEGER NOT NULL UNIQUE REFERENCES takes(id),
            start INTEGER NOT NULL,
            stop INTEGER NOT NULL CHECK (stop > start),
            provenance TEXT NOT NULL,
            meter TEXT NOT NULL,
            actual TEXT NOT NULL
        )
    ''')
    db.execute('''
        CREATE TABLE IF NOT EXISTS readback_retirements (
            seal_id INTEGER PRIMARY KEY REFERENCES seals(id)
        )
    ''')


def freeze_take(db, take_id):
    existing = get_seal_for_take(db, take_id)
    if existing is not None:
        return existing
    closed = finish_take(db, take_id)
    provenance, actual = bind_provenance(db, closed)
    cursor = db.execute('''
        INSERT INTO seals (take_id, start, stop, provenance, meter, actual)
        VALUES (?, ?, ?, ?, ?, ?)
    ''', (take_id, closed.meter.start, closed.meter.stop, json.dumps(asdict(provenance)),
          json.dumps(closed.meter.samples), json.dumps(actual.samples)))
    return get_seal(db, cursor.lastrowid)
