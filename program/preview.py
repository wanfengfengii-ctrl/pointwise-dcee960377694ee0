from dataclasses import dataclass

from program.alignment import Excerpt, align_excerpt
from program.catalog import get_draft


@dataclass(frozen=True)
class Preview:
    draft_id: int
    revision: int
    start: int
    stop: int
    samples: tuple[int, ...]


def preview_draft(db, draft_id, start, stop):
    draft = get_draft(db, draft_id)
    excerpt = align_excerpt(Excerpt(draft.start, draft.stop, draft.samples), start, stop)
    return Preview(draft.id, draft.revision, excerpt.start, excerpt.stop, excerpt.samples)
