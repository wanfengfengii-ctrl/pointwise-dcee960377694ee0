from monitor.readback import retire_readback
from seal.lookup import get_seal_for_take
from take.session import get_take
from workshop import WorkshopError


def _is_retired(db, seal_id):
    return db.execute('SELECT 1 FROM readback_retirements WHERE seal_id = ?',
                      (seal_id,)).fetchone() is not None


def get_retirement_status(db, take_id):
    take = get_take(db, take_id)
    seal = get_seal_for_take(db, take_id)
    return {
        'take_id': take.id,
        'run_id': take.run_id,
        'retired': seal is not None and _is_retired(db, seal.id),
    }


def retire_take_readback(db, take_id):
    take = get_take(db, take_id)
    seal = get_seal_for_take(db, take_id)
    if seal is None:
        raise WorkshopError('seal_required', 'Seal the take before retiring its readback', 409)
    if seal.provenance.run_id != take.run_id:
        raise WorkshopError('run_mismatch', 'Seal and take refer to different runs', 409)
    if not _is_retired(db, seal.id):
        if not retire_readback(db, take.run_id):
            raise WorkshopError('missing_readback', 'No readback is available to retire', 409)
        db.execute('INSERT INTO readback_retirements (seal_id) VALUES (?)', (seal.id,))
    return get_retirement_status(db, take_id)
