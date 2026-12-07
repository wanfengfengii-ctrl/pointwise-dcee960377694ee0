from dataclasses import dataclass

from program.alignment import Excerpt
from take.coverage import get_meter_excerpt
from take.session import TakeSession, get_take
from workshop import WorkshopError


@dataclass(frozen=True)
class ClosedTake:
    session: TakeSession
    meter: Excerpt


def finish_take(db, take_id):
    take = get_take(db, take_id)
    if take.state == 'closed':
        return get_closed_take(db, take_id)
    meter = get_meter_excerpt(db, take_id)
    db.execute("UPDATE takes SET state = 'closed' WHERE id = ?", (take_id,))
    return ClosedTake(get_take(db, take_id), meter)


def get_closed_take(db, take_id):
    take = get_take(db, take_id)
    if take.state != 'closed':
        raise WorkshopError('take_open', 'Take has not been closed', 409)
    return ClosedTake(take, get_meter_excerpt(db, take_id))
