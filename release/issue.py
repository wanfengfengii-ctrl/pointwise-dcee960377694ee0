import json
from dataclasses import dataclass

from editing.audition import resolve_audition
from release.receipt import find_receipt_by_request, store_first_receipt
from workshop import WorkshopError, identifier


@dataclass(frozen=True)
class IssuedFilm:
    id: int
    audition_id: int
    seal_id: int
    program_id: int
    shift: str
    start: int
    stop: int
    samples: tuple[int, ...]


def init_films(db):
    db.execute('''
        CREATE TABLE IF NOT EXISTS films (
            id INTEGER PRIMARY KEY,
            audition_id INTEGER NOT NULL REFERENCES auditions(id),
            seal_id INTEGER NOT NULL REFERENCES seals(id),
            program_id INTEGER NOT NULL REFERENCES programs(id),
            shift TEXT NOT NULL REFERENCES shifts(name),
            start INTEGER NOT NULL,
            stop INTEGER NOT NULL CHECK (stop > start),
            samples TEXT NOT NULL
        )
    ''')


def issue_film(db, request_id, audition_id):
    identifier(audition_id, 'audition_id')
    existing = find_receipt_by_request(db, request_id)
    if existing is not None:
        if existing.audition_id != audition_id:
            raise WorkshopError('request_conflict', 'Request already signed a different audition', 409)
        return get_issued_film(db, existing.film_id), existing

    audition = resolve_audition(db, audition_id)
    if audition.samples is None:
        raise WorkshopError('mix_undetermined', 'The whole excerpt cannot be determined', 409,
                            audition_id=audition.id, uncertain_positions=audition.uncertain_positions)
    cursor = db.execute('''
        INSERT INTO films (audition_id, seal_id, program_id, shift, start, stop, samples)
        VALUES (?, ?, ?, ?, ?, ?, ?)
    ''', (audition.id, audition.seal_id, audition.program_id, audition.shift,
          audition.start, audition.stop, json.dumps(audition.samples)))
    film = get_issued_film(db, cursor.lastrowid)
    receipt = store_first_receipt(db, request_id, film.id, audition.id, audition.shift)
    return film, receipt


def get_issued_film(db, film_id):
    identifier(film_id, 'film_id')
    row = db.execute('SELECT * FROM films WHERE id = ?', (film_id,)).fetchone()
    if row is None:
        raise WorkshopError('film_not_found', 'Issued film not found', 404)
    fields = dict(row)
    fields['samples'] = tuple(json.loads(fields['samples']))
    return IssuedFilm(**fields)
