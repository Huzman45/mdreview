"""The rendered diff aligns old blocks beside the new blocks that replaced them.

A mis-pairing shows the reviewer the wrong old block beside a change, so the
alignment is tested directly; the page tests cover only what the view adds.
"""

from __future__ import annotations

import re
from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient

from mdreview import rendered_diff
from mdreview.config import Settings
from mdreview.server import create_app


@pytest.fixture
def api(settings: Settings) -> Iterator[TestClient]:
    with TestClient(create_app(settings)) as client:
        yield client


def shape(result: rendered_diff.RenderedDiff) -> list[tuple[int, int, bool]]:
    """Each pair as (old blocks, new blocks, changed)."""
    return [(len(pair.old), len(pair.new), pair.changed) for pair in result.pairs]


def changed(html: str) -> list[str]:
    """The first line of text inside each element marked changed."""
    return [
        re.sub(r"<[^>]+>", "", part.split(">", 1)[1]).split("\n")[0]
        for part in html.split("mdr-changed")[1:]
    ]


@pytest.mark.parametrize(
    ("old", "new", "expected"),
    [
        ("# A\n\nsame\n", "# A\n\nsame\n", [(1, 1, False), (1, 1, False)]),
        ("# A\n\nold\n", "# A\n\nnew\n", [(1, 1, False), (1, 1, True)]),
        ("# A\n", "# A\n\nadded\n", [(1, 1, False), (0, 1, True)]),
        ("# A\n\nbye\n\nkeep\n", "# A\n\nkeep\n", [(1, 1, False), (1, 0, True), (1, 1, False)]),
        ("a\nb\nc\n", "a\nc\n", [(1, 1, True)]),
        ("a\n", "a\nb\n", [(1, 1, True)]),
        ("a\n\nb\n", "a\nb\n", [(2, 1, True)]),
        ("# A\n\none\n\ntwo\n", "# B\n\nuno\n\ndos\n", [(3, 3, True)]),
    ],
    ids=[
        "unchanged",
        "revised",
        "inserted",
        "removed",
        "line deleted inside",
        "line added",
        "paragraphs merged",
        "run of changes",
    ],
)
def test_alignment(old: str, new: str, expected: list[tuple[int, int, bool]]) -> None:
    assert shape(rendered_diff.compare(old, new)) == expected


def test_an_edited_list_item_is_the_only_one_marked() -> None:
    (pair,) = rendered_diff.compare("- one\n- two\n- three\n", "- one\n- 2\n- three\n").pairs
    assert changed(pair.old[0]) == ["two"]
    assert changed(pair.new[0]) == ["2"]


def test_an_edited_nested_item_does_not_mark_its_parent() -> None:
    (pair,) = rendered_diff.compare("- top\n  - a\n  - b\n", "- top\n  - a\n  - B\n").pairs
    assert changed(pair.new[0]) == ["B"]


def test_only_the_new_side_is_selectable_but_both_carry_lines() -> None:
    for pair in rendered_diff.compare("# A\n\nold\n", "# A\n\nnew\n").pairs:
        assert all("mdr-block" not in html and "data-line-start" in html for html in pair.old)
        assert all("mdr-block" in html and "data-line-start" in html for html in pair.new)


def test_a_revised_diagram_keeps_both_renditions() -> None:
    old = "```mermaid\ngraph TD; A-->B\n```\n"
    new = "```mermaid\ngraph TD; A-->C\n```\n"
    result = rendered_diff.compare(old, new)
    (pair,) = result.pairs
    assert result.has_diagrams
    assert "mdr-diagram" in pair.old[0] and "A--&gt;B" in pair.old[0]
    assert "mdr-diagram" in pair.new[0] and "A--&gt;C" in pair.new[0]


def make_versions(api: TestClient, *contents: str) -> None:
    api.post("/api/documents", json={"content": contents[0], "source_name": "plan"})
    for content in contents[1:]:
        api.post("/api/documents", json={"content": content, "slug": "plan"})


def test_each_side_holds_its_own_version(api: TestClient) -> None:
    make_versions(api, "# A\n\nold\n", "# A\n\nnew\n")
    page = api.get("/d/plan/diff/1/2/rendered").text
    pair = next(part for part in page.split('class="rdiff-pair') if "rdiff-changed" in part)
    old_side, new_side = pair.split('class="rdiff-side rdiff-new"')
    assert ">old</p>" in old_side
    assert ">new</p>" in new_side


def test_comments_belong_to_the_newer_version(api: TestClient) -> None:
    make_versions(api, "# A\n\nold\n")
    api.post("/d/plan/v/1/comments", data={"line_start": 3, "line_end": 3, "body": "old point"})
    api.post("/api/documents", json={"content": "# A\n\nnew\n", "slug": "plan"})
    page = api.get("/d/plan/diff/1/2/rendered").text

    assert 'hx-post="/d/plan/v/2/comments"' in page
    old_margin = page.split('class="margin margin-old"', 1)[1].split("</aside>", 1)[0]
    assert "old point" in old_margin
    assert "Edit" not in old_margin


def test_the_header_stays_in_rendered_changes(api: TestClient) -> None:
    make_versions(api, "# A\n\none\n", "# A\n\ntwo\n", "# A\n\nthree\n")
    page = api.get("/d/plan/diff/1/3/rendered").text
    assert 'href="/d/plan/v/3/raw">source</a>' in page
    assert 'href="/d/plan/diff/1/3">changes</a>' in page
    assert 'href="/d/plan/diff/1/2/rendered">2</a>' in page
    assert 'href="/d/plan/v/1">1</a>' in page
    assert "/d/plan/diff/1/3/rendered" in api.get("/d/plan/diff/1/3").text
    assert "/d/plan/diff/2/3/rendered" in api.get("/d/plan/v/3").text


def test_rendered_diff_escapes_markup(api: TestClient) -> None:
    make_versions(api, "# A\n", "# A\n\n<script>alert(1)</script>\n")
    page = api.get("/d/plan/diff/1/2/rendered").text
    assert "<script>alert(1)</script>" not in page
    assert "&lt;script&gt;" in page


@pytest.mark.parametrize("prefix", ["", "/mdreview"])
def test_rendered_diff_links_carry_the_prefix(
    settings: Settings, monkeypatch: pytest.MonkeyPatch, prefix: str
) -> None:
    monkeypatch.setenv("MDREVIEW_ROOT_PATH", prefix)
    configured = Settings.load(
        host=settings.host, port=settings.port, database=settings.database
    )
    with TestClient(create_app(configured)) as client:
        make_versions(client, "# A\n\nold\n", "# A\n\nnew\n")
        page = client.get("/d/plan/diff/1/2/rendered").text

    assert f'href="{prefix}/d/plan/v/2"' in page
    assert f'href="{prefix}/d/plan/diff/1/2"' in page
