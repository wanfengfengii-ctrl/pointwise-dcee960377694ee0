from dataclasses import dataclass

from workshop import WorkshopError, identifier, text


@dataclass(frozen=True)
class FirstReceipt:
    id: int
    request_id: str
    film_id: int
    audition_id: int
    shift: str


def init_receipts(db):
    db.execute('''
        CREATE TABLE IF NOT EXISTS first_receipts (
            id INTEGER PRIMARY KEY,
            request_id TEXT NOT NULL UNIQUE,
            film_id INTEGER NOT NULL UNIQUE REFERENCES films(id),
            audition_id INTEGER NOT NULL REFERENCES auditions(id),
            shift TEXT NOT NULL REFERENCES shifts(name)
        )
    ''')
    db.execute('CREATE INDEX IF NOT EXISTS receipts_by_shift ON first_receipts (shift, id)')


def store_first_receipt(db, request_id, film_id, audition_id, shift):
    db.execute('''
        INSERT INTO first_receipts (request_id, film_id, audition_id, shift) VALUES (?, ?, ?, ?)
    ''', (request_id, film_id, audition_id, shift))
    return get_first_receipt(db, film_id)


def get_first_receipt(db, film_id):
    identifier(film_id, 'film_id')
    row = db.execute('SELECT * FROM first_receipts WHERE film_id = ?', (film_id,)).fetchone()
    if row is None:
        raise WorkshopError('receipt_not_found', 'First receipt not found', 404)
    return FirstReceipt(**row)


def find_receipt_by_request(db, request_id):
    text(request_id, 'request_id')
    row = db.execute('SELECT * FROM first_receipts WHERE request_id = ?', (request_id,)).fetchone()
    return None if row is None else FirstReceipt(**row)


def list_first_receipts(db, shift):
    rows = db.execute('SELECT * FROM first_receipts WHERE shift = ? ORDER BY id', (shift,))
    return [FirstReceipt(**row) for row in rows]
