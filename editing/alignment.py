from dataclasses import dataclass

from editing.selection import EditSelection
from program.alignment import Excerpt, align_excerpt
from workshop import WorkshopError


@dataclass(frozen=True)
class AlignedSelection:
    selection: EditSelection
    meter: tuple[int, ...]
    actual: tuple[int, ...]
    replacement: tuple[int, ...]


def align_selection(selection):
    seal = selection.seal
    program = selection.program
    start, stop = selection.start, selection.stop
    try:
        meter = align_excerpt(Excerpt(seal.start, seal.stop, seal.meter), start, stop)
        actual = align_excerpt(Excerpt(seal.start, seal.stop, seal.actual), start, stop)
        bed = align_excerpt(Excerpt(program.start, program.stop, program.samples), start, stop)
    except WorkshopError as exc:
        if exc.code != 'invalid_range':
            raise
        raise WorkshopError('range_mismatch', 'Both sources must contain the requested coordinates',
                            start=start, stop=stop) from exc
    return AlignedSelection(selection, meter.samples, actual.samples, bed.samples)
