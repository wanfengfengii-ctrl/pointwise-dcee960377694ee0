from dataclasses import dataclass

from program.publish import FrozenProgram, get_frozen_program
from seal.lookup import TakeSeal, get_seal


@dataclass(frozen=True)
class EditSelection:
    seal: TakeSeal
    program: FrozenProgram
    start: int
    stop: int


def select_sources(db, seal_id, program_id, start, stop):
    return EditSelection(get_seal(db, seal_id), get_frozen_program(db, program_id), start, stop)
