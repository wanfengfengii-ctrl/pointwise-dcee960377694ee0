from workshop import WorkshopError, integer_samples

VOICE_MIN = -12
VOICE_MAX = 12
METER_MIN = -10
METER_MAX = 10


def clip_sample(value):
    return min(METER_MAX, max(METER_MIN, value))


def validate_voice_samples(samples):
    values = integer_samples(samples, 'voice')
    if any(not VOICE_MIN <= value <= VOICE_MAX for value in values):
        raise WorkshopError('invalid_voice', 'Voice samples must be between -12 and 12')
    return values


def validate_meter_samples(samples):
    values = integer_samples(samples, 'meter samples')
    if any(not METER_MIN <= value <= METER_MAX for value in values):
        raise WorkshopError('invalid_meter', 'Meter samples must be between -10 and 10')
    return values


def simulate_meter(voice, actual):
    voice = validate_voice_samples(voice)
    actual = integer_samples(actual, 'actual monitor samples')
    if len(voice) != len(actual):
        raise WorkshopError('invalid_range', 'Voice and actual monitor lengths differ')
    return tuple(clip_sample(human + bed) for human, bed in zip(voice, actual, strict=True))
