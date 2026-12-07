from dataclasses import dataclass

from take.meter import METER_MAX, METER_MIN, VOICE_MAX, VOICE_MIN, clip_sample
from workshop import WorkshopError


@dataclass(frozen=True)
class MixResult:
    samples: tuple[int, ...] | None
    uncertain_positions: tuple[int, ...]


def _voice_bounds(meter, actual):
    threshold = meter - actual
    low = VOICE_MIN if meter == METER_MIN else max(VOICE_MIN, threshold)
    high = VOICE_MAX if meter == METER_MAX else min(VOICE_MAX, threshold)
    return low, high


def mix_excerpt(aligned):
    samples = []
    uncertain = []
    triples = zip(aligned.meter, aligned.actual, aligned.replacement, strict=True)
    for position, (meter, actual, replacement) in enumerate(triples, aligned.selection.start):
        low, high = _voice_bounds(meter, actual)
        if low > high:
            raise WorkshopError('inconsistent_meter', 'Seal has no feasible voice sample', 409,
                                position=position)
        # Clipping is monotone, so the feasible interval's endpoints decide output uniqueness.
        first = clip_sample(low + replacement)
        last = clip_sample(high + replacement)
        if first == last:
            samples.append(first)
        else:
            uncertain.append(position)
    return MixResult(None if uncertain else tuple(samples), tuple(uncertain))
