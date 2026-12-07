import sqlite3


class WorkshopError(Exception):
    def __init__(self, code, message, status=422, **details):
        super().__init__(message)
        self.code = code
        self.status = status
        self.details = details


def connect_database(path):
    db = sqlite3.connect(path, timeout=5)
    db.row_factory = sqlite3.Row
    db.execute('PRAGMA foreign_keys = ON')
    return db


def integer(value, label):
    if type(value) is not int:
        raise WorkshopError('invalid_value', f'{label} must be an integer')
    return value


def coordinate(value, label):
    integer(value, label)
    if not -(2**63) <= value < 2**63:
        raise WorkshopError('invalid_value', f'{label} is outside the coordinate domain')
    return value


def identifier(value, label):
    coordinate(value, label)
    if value < 1:
        raise WorkshopError('invalid_value', f'{label} must be positive')
    return value


def text(value, label):
    if type(value) is not str or not value.strip():
        raise WorkshopError('invalid_value', f'{label} must be nonempty text')
    if any(0xD800 <= ord(char) <= 0xDFFF for char in value):
        raise WorkshopError('invalid_value', f'{label} contains an invalid Unicode scalar')
    return value


def integer_samples(values, label):
    if not isinstance(values, (list, tuple)) or not values:
        raise WorkshopError('invalid_value', f'{label} must be a nonempty array')
    return tuple(integer(value, label) for value in values)
