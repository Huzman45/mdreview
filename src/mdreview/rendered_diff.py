"""Rendered differences between two versions.

Pure: content in, ordered rows out, each carrying one rendered top-level block.
Unchanged blocks come from the new version; removed blocks are spliced in where
the line diff says they stood. ``pairs`` then aligns them for a side-by-side
view: each run of changes puts what stood beside what replaced it.

Blocks are matched by position, not by content, so a moved block reads as a
removal plus an addition. That is the honest rendering of what the line diff
knows; prose-level matching would guess.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum

from . import diff, render


class RowKind(StrEnum):
    UNCHANGED = "unchanged"
    ADDED = "added"
    REMOVED = "removed"
    CHANGED = "changed"


@dataclass(frozen=True, slots=True)
class Row:
    kind: RowKind
    html: str
    line_start: int
    line_end: int

    @property
    def marker(self) -> str:
        return {
            RowKind.ADDED: "+",
            RowKind.REMOVED: "-",
            RowKind.CHANGED: "~",
            RowKind.UNCHANGED: "",
        }[self.kind]


@dataclass(frozen=True, slots=True)
class Pair:
    """One aligned row of the side-by-side view."""

    old: tuple[Row, ...]
    new: tuple[Row, ...]

    @property
    def unchanged(self) -> bool:
        return bool(self.new) and self.new[0].kind is RowKind.UNCHANGED


@dataclass(frozen=True, slots=True)
class RenderedDiff:
    rows: tuple[Row, ...]
    added: int
    removed: int
    has_diagrams: bool

    @property
    def is_empty(self) -> bool:
        return self.added == 0 and self.removed == 0

    @property
    def pairs(self) -> tuple[Pair, ...]:
        """Unchanged blocks stand on both sides; each run of changes becomes one pair."""
        pairs: list[Pair] = []
        old: list[Row] = []
        new: list[Row] = []
        for row in self.rows:
            if row.kind is RowKind.UNCHANGED:
                if old or new:
                    pairs.append(Pair(tuple(old), tuple(new)))
                    old, new = [], []
                pairs.append(Pair((row,), (row,)))
            elif row.kind is RowKind.REMOVED:
                old.append(row)
            else:
                new.append(row)
        if old or new:
            pairs.append(Pair(tuple(old), tuple(new)))
        return tuple(pairs)


@dataclass(frozen=True, slots=True)
class _Removed:
    insertion: int
    html: str
    line_start: int
    line_end: int


def compare(old: str, new: str) -> RenderedDiff:
    """Render both versions and mark the blocks the line diff touched."""
    old_document = render.render_blocks(old)
    new_document = render.render_blocks(new)
    has_diagrams = old_document.has_diagrams or new_document.has_diagrams

    lines = diff.compare(old, new)
    if lines.is_empty:
        return RenderedDiff((), 0, 0, has_diagrams)

    removed_at, added_lines = _positions(lines.rows)
    removed = _removed_rows(old_document, removed_at)
    rows = _merge(new_document, removed, added_lines, set(removed_at.values()))
    return RenderedDiff(rows, lines.added, lines.removed, has_diagrams)


def _positions(rows: tuple[diff.Row, ...]) -> tuple[dict[int, int], set[int]]:
    """Map each removed old line to the new line it stood before, and collect added lines."""
    removed_at: dict[int, int] = {}
    added: set[int] = set()
    last_new = 0
    for row in rows:
        if row.kind is diff.RowKind.REMOVED:
            assert row.old_line is not None
            removed_at[row.old_line] = last_new + 1
        elif row.new_line is not None:
            last_new = max(last_new, row.new_line)
            if row.kind is diff.RowKind.ADDED:
                added.add(row.new_line)
    return removed_at, added


def _removed_rows(
    document: render.RenderedDocument, removed_at: dict[int, int]
) -> list[_Removed]:
    removed: list[_Removed] = []
    for rendered in document.blocks:
        block = rendered.block
        positions = [
            removed_at[line]
            for line in range(block.line_start, block.line_end + 1)
            if line in removed_at
        ]
        if not positions:
            continue
        removed.append(
            _Removed(min(positions), rendered.html, block.line_start, block.line_end)
        )
    removed.sort(key=lambda item: (item.insertion, item.line_start))
    return removed


def _merge(
    document: render.RenderedDocument,
    removed: list[_Removed],
    added: set[int],
    replaced: set[int],
) -> tuple[Row, ...]:
    rows: list[Row] = []
    index = 0
    for rendered in document.blocks:
        block = rendered.block
        while index < len(removed) and removed[index].insertion <= block.line_end:
            item = removed[index]
            rows.append(Row(RowKind.REMOVED, item.html, item.line_start, item.line_end))
            index += 1
        rows.append(
            Row(_kind(block, added, replaced), rendered.html, block.line_start, block.line_end)
        )
    for item in removed[index:]:
        rows.append(Row(RowKind.REMOVED, item.html, item.line_start, item.line_end))
    return tuple(rows)


def _kind(block: render.Block, added: set[int], replaced: set[int]) -> RowKind:
    lines = range(block.line_start, block.line_end + 1)
    touched = [line for line in lines if line in added]
    if not touched:
        return RowKind.UNCHANGED
    fully_added = len(touched) == len(lines)
    if fully_added and not any(line in replaced for line in lines):
        return RowKind.ADDED
    return RowKind.CHANGED
