import json
from dataclasses import dataclass

from seal.provenance import SealProvenance
from workshop import WorkshopError, identifier


@dataclass(frozen=True)
class TakeSeal:
    id: int
    provenance: SealProvenance
    start: int
    stop: int
    meter: tuple[int, ...]
    actual: tuple[int, ...]


def _from_row(row):
    return TakeSeal(row['id'], SealProvenance(**json.loads(row['provenance'])),
                    row['start'], row['stop'], tuple(json.loads(row['meter'])),
                    tuple(json.loads(row['actual'])))


def get_seal(db, seal_id):
    identifier(seal_id, 'seal_id')
    row = db.execute('SELECT * FROM seals WHERE id = ?', (seal_id,)).fetchone()
    if row is None:
        raise WorkshopError('seal_not_found', 'Take seal not found', 404)
    return _from_row(row)


def get_seal_for_take(db, take_id):
    identifier(take_id, 'take_id')
    row = db.execute('SELECT * FROM seals WHERE take_id = ?', (take_id,)).fetchone()
    return None if row is None else _from_row(row)
