from dataclasses import dataclass

from release.issue import IssuedFilm, get_issued_film
from release.receipt import FirstReceipt, get_first_receipt


@dataclass(frozen=True)
class CollectedFilm:
    film: IssuedFilm
    receipt: FirstReceipt


def collect_film(db, film_id):
    film = get_issued_film(db, film_id)
    return CollectedFilm(film, get_first_receipt(db, film.id))
