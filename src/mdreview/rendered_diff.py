"""Rendered differences between two versions, aligned side by side.

Pure: content in, aligned pairs out, each side carrying rendered top-level
blocks. A new block is unchanged only when its lines map one-for-one onto a
single old block; everything between two unchanged blocks is one change, the
old blocks beside the new ones that replaced them. Inside a change, only the
blocks a reviewer can comment on that own a removed or added line are marked.

Blocks are matched by line, not by content, so a moved block reads as a
removal plus an addition. That is the honest rendering of what the line diff
knows; prose-level matching would guess.
"""

from __future__ import annotations

from dataclasses import dataclass
from difflib import SequenceMatcher

from . import render


@dataclass(frozen=True, slots=True)
class Pair:
    """One aligned row: the old version's blocks beside the new version's.

    Only the new side is selectable, so it is the only side a reviewer can
    comment on; the old side keeps its line ranges so its own notes can sit
    beside it.
    """

    old: tuple[str, ...]
    new: tuple[str, ...]
    changed: bool


@dataclass(frozen=True, slots=True)
class RenderedDiff:
    pairs: tuple[Pair, ...]
    added: int
    removed: int
    has_diagrams: bool

    @property
    def is_empty(self) -> bool:
        return self.added == 0 and self.removed == 0


def compare(old: str, new: str) -> RenderedDiff:
    """Render both versions and align their blocks by the line diff."""
    old_lines = old.splitlines()
    new_lines = new.splitlines()
    matcher = SequenceMatcher(a=old_lines, b=new_lines, autojunk=False)
    new_to_old: dict[int, int] = {}
    for match in matcher.get_matching_blocks():
        for offset in range(match.size):
            new_to_old[match.b + offset + 1] = match.a + offset + 1
    added = frozenset(range(1, len(new_lines) + 1)) - new_to_old.keys()
    removed = frozenset(range(1, len(old_lines) + 1)) - set(new_to_old.values())

    old_document = render.render_blocks(old, selectable=False, changed_lines=removed)
    new_document = render.render_blocks(new, changed_lines=added)
    return RenderedDiff(
        pairs=_align(old_document.blocks, new_document.blocks, new_to_old),
        added=len(added),
        removed=len(removed),
        has_diagrams=old_document.has_diagrams or new_document.has_diagrams,
    )


def _align(
    old: tuple[render.RenderedBlock, ...],
    new: tuple[render.RenderedBlock, ...],
    new_to_old: dict[int, int],
) -> tuple[Pair, ...]:
    old_by_start = {rendered.block.line_start: index for index, rendered in enumerate(old)}
    pairs: list[Pair] = []
    removed: list[str] = []
    added: list[str] = []
    next_old = 0

    for rendered in new:
        index = old_by_start.get(new_to_old.get(rendered.block.line_start, 0))
        if index is None or not _same_lines(old[index].block, rendered.block, new_to_old):
            added.append(rendered.html)
            continue
        removed.extend(block.html for block in old[next_old:index])
        if removed or added:
            pairs.append(Pair(tuple(removed), tuple(added), changed=True))
            removed, added = [], []
        pairs.append(Pair((old[index].html,), (rendered.html,), changed=False))
        next_old = index + 1

    removed.extend(block.html for block in old[next_old:])
    if removed or added:
        pairs.append(Pair(tuple(removed), tuple(added), changed=True))
    return tuple(pairs)


def _same_lines(old: render.Block, new: render.Block, new_to_old: dict[int, int]) -> bool:
    """True when every line of ``new`` is the matching line of ``old``."""
    if new.line_end - new.line_start != old.line_end - old.line_start:
        return False
    offset = old.line_start - new.line_start
    return all(
        new_to_old.get(line) == line + offset
        for line in range(new.line_start, new.line_end + 1)
    )
