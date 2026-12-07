from dataclasses import dataclass

from workshop import WorkshopError, coordinate


@dataclass(frozen=True)
class Excerpt:
    start: int
    stop: int
    samples: tuple[int, ...]


def validate_range(start, stop, source_start, source_stop):
    coordinate(start, 'start')
    coordinate(stop, 'stop')
    if not source_start <= start < stop <= source_stop:
        raise WorkshopError(
            'invalid_range', 'Select a nonempty range within the source',
            start=start, stop=stop, source_start=source_start, source_stop=source_stop,
        )


def align_excerpt(source, start, stop):
    validate_range(start, stop, source.start, source.stop)
    left = start - source.start
    right = stop - source.start
    return Excerpt(start, stop, source.samples[left:right])
