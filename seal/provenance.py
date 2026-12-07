from dataclasses import dataclass

from monitor.playout import get_monitor_run
from monitor.readback import read_actual
from program.alignment import Excerpt, align_excerpt
from take.meter import VOICE_MAX, VOICE_MIN, clip_sample
from workshop import WorkshopError


@dataclass(frozen=True)
class SealProvenance:
    take_id: int
    run_id: int
    station_id: int
    shift: str
    program_id: int
    planned_offset: int


def bind_provenance(db, closed_take):
    take = closed_take.session
    run = get_monitor_run(db, take.run_id)
    try:
        readback = read_actual(db, run.id)
    except WorkshopError as exc:
        if exc.code != 'readback_not_found':
            raise
        raise WorkshopError('missing_readback', 'Sealing requires this run’s actual readback', 409,
                            run_id=run.id) from exc
    if (readback.run_id, readback.start, readback.stop) != (run.id, run.start, run.stop):
        raise WorkshopError('readback_mismatch', 'Readback does not match the monitor run', 409)
    if len(readback.samples) != run.stop - run.start:
        raise WorkshopError('readback_mismatch', 'Readback is incomplete', 409)
    actual = align_excerpt(Excerpt(readback.start, readback.stop, readback.samples),
                           take.start, take.stop)
    for position, (meter, bed) in enumerate(
        zip(closed_take.meter.samples, actual.samples, strict=True), take.start,
    ):
        if not clip_sample(VOICE_MIN + bed) <= meter <= clip_sample(VOICE_MAX + bed):
            raise WorkshopError('inconsistent_meter', 'Meter cannot result from this readback', 409,
                                position=position)
    provenance = SealProvenance(take.id, run.id, run.station_id, run.shift,
                                run.program_id, run.planned_offset)
    return provenance, actual
