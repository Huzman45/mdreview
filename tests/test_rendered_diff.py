"""The rendered diff aligns old blocks beside the new blocks that replaced them.

A mis-pairing here shows the reviewer the wrong old block beside a change, so
the alignment is tested directly rather than through the page.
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


def test_an_unchanged_document_pairs_every_block_with_itself() -> None:
    result = rendered_diff.compare("# A\n\nsame\n", "# A\n\nsame\n")
    assert result.is_empty
    assert shape(result) == [(1, 1, False), (1, 1, False)]


def test_a_revised_paragraph_stands_beside_the_old_one() -> None:
    result = rendered_diff.compare("# A\n\nold words\n", "# A\n\nnew words\n")
    assert shape(result) == [(1, 1, False), (1, 1, True)]
    assert "old words" in result.pairs[1].old[0]
    assert "new words" in result.pairs[1].new[0]


def test_an_inserted_paragraph_has_nothing_beside_it() -> None:
    result = rendered_diff.compare("# A\n", "# A\n\nadded\n")
    assert shape(result) == [(1, 1, False), (0, 1, True)]


def test_a_removed_paragraph_has_nothing_beside_it() -> None:
    result = rendered_diff.compare("# A\n\nbye\n\nkeep\n", "# A\n\nkeep\n")
    assert shape(result) == [(1, 1, False), (1, 0, True), (1, 1, False)]
    assert "bye" in result.pairs[1].old[0]


@pytest.mark.parametrize(
    ("old", "new"),
    [("a\nb\nc\n", "a\nc\n"), ("a\n", "a\nb\n"), ("a\nb\n", "a\n")],
    ids=["line deleted inside", "line added at end", "last line deleted"],
)
def test_a_paragraph_that_lost_or_gained_a_line_is_one_change(old: str, new: str) -> None:
    assert shape(rendered_diff.compare(old, new)) == [(1, 1, True)]


def test_paragraphs_merged_into_one_stand_beside_it() -> None:
    assert shape(rendered_diff.compare("a\n\nb\n", "a\nb\n")) == [(2, 1, True)]


def test_a_run_of_changes_is_one_pair() -> None:
    result = rendered_diff.compare("# A\n\none\n\ntwo\n", "# B\n\nuno\n\ndos\n")
    assert shape(result) == [(3, 3, True)]


def test_a_revised_list_is_one_change() -> None:
    result = rendered_diff.compare("- one\n- two\n", "- one\n- two changed\n")
    assert shape(result) == [(1, 1, True)]
    assert "<ul>" in result.pairs[0].new[0]


def changed(html: str) -> list[str]:
    """The first line of text inside each element marked changed."""
    return [
        re.sub(r"<[^>]+>", "", part.split(">", 1)[1]).split("\n")[0]
        for part in html.split("mdr-changed")[1:]
    ]


def test_an_edited_list_item_is_the_only_one_marked() -> None:
    result = rendered_diff.compare("- one\n- two\n- three\n", "- one\n- 2\n- three\n")
    (pair,) = result.pairs
    assert changed(pair.old[0]) == ["two"]
    assert changed(pair.new[0]) == ["2"]


def test_an_edited_nested_item_does_not_mark_its_parent() -> None:
    result = rendered_diff.compare("- top\n  - a\n  - b\n", "- top\n  - a\n  - B\n")
    assert changed(result.pairs[0].new[0]) == ["B"]


def test_an_edited_paragraph_is_marked_whole() -> None:
    result = rendered_diff.compare("# A\n\nfirst\nsecond\n", "# A\n\nfirst\nSECOND\n")
    assert changed(result.pairs[1].new[0]) == ["first"]
    assert "mdr-changed" not in result.pairs[0].new[0]


def test_unchanged_blocks_are_never_marked() -> None:
    result = rendered_diff.compare("# A\n\n- x\n", "# A\n\n- x\n")
    assert not any(
        "mdr-changed" in html for pair in result.pairs for html in pair.old + pair.new
    )


def test_only_the_new_side_is_selectable_but_both_carry_lines() -> None:
    result = rendered_diff.compare("# A\n\nold\n", "# A\n\nnew\n")
    for pair in result.pairs:
        assert all("mdr-block" not in html and "data-line-start" in html for html in pair.old)
        assert all("mdr-block" in html and "data-line-start" in html for html in pair.new)


def test_a_revised_diagram_keeps_both_renditions() -> None:
    old = "```mermaid\ngraph TD; A-->B\n```\n"
    new = "```mermaid\ngraph TD; A-->C\n```\n"
    result = rendered_diff.compare(old, new)
    assert result.has_diagrams
    (pair,) = result.pairs
    assert pair.old[0].startswith('<div class="mdr-diagram mdr-changed" data-line-start="1"')
    assert 'data-diagram="mermaid"' in pair.old[0]
    assert "A--&gt;B" in pair.old[0]
    assert "A--&gt;C" in pair.new[0]


def test_a_move_is_a_removal_plus_an_addition() -> None:
    result = rendered_diff.compare("one\n\ntwo\n", "two\n\none\n")
    assert sorted(shape(result)) == [(0, 1, True), (1, 0, True), (1, 1, False)]


def test_markup_in_a_changed_block_stays_text() -> None:
    result = rendered_diff.compare("# A\n", "# A\n\n<script>alert(1)</script>\n")
    html = result.pairs[-1].new[0]
    assert "<script>alert(1)</script>" not in html
    assert "&lt;script&gt;" in html


def make_versions(api: TestClient) -> None:
    api.post("/api/documents", json={"content": "# A\n\nkeep\n\nold\n", "source_name": "plan"})
    api.post("/api/documents", json={"content": "# A\n\nkeep\n\nnew\n", "slug": "plan"})


def test_the_rendered_diff_page_marks_changed_blocks(api: TestClient) -> None:
    make_versions(api)
    page = api.get("/d/plan/diff/1/2/rendered")
    assert page.status_code == 200
    changed = next(
        pair for pair in page.text.split('class="rdiff-pair') if "rdiff-changed" in pair
    )
    old_side, new_side = changed.split('class="rdiff-side rdiff-new"')
    assert ">old</p>" in old_side
    assert ">new</p>" in new_side


def test_the_review_page_links_to_its_rendered_changes(api: TestClient) -> None:
    make_versions(api)
    assert "/d/plan/diff/1/2/rendered" in api.get("/d/plan/v/2").text
    assert "/d/plan/diff/1/2/rendered" in api.get("/d/plan/v/2/raw").text
    assert "/rendered" not in api.get("/d/plan/v/1").text


def test_the_two_diff_views_link_to_each_other(api: TestClient) -> None:
    make_versions(api)
    source = api.get("/d/plan/diff/1/2").text
    assert "/d/plan/diff/1/2/rendered" in source

    rendered = api.get("/d/plan/diff/1/2/rendered").text
    assert "/d/plan/diff/1/2" in rendered


def test_a_non_adjacent_pair_compares_across_the_middle_version(api: TestClient) -> None:
    make_versions(api)
    api.post("/api/documents", json={"content": "# A\n\nkeep\n\nnewer\n", "slug": "plan"})
    page = api.get("/d/plan/diff/1/3/rendered")
    assert page.status_code == 200
    assert "compared with version 1" in page.text
    assert "newer" in page.text
    assert "rdiff-changed" in page.text


def test_the_rendered_diff_has_the_review_pages_header(api: TestClient) -> None:
    make_versions(api)
    api.post("/api/documents", json={"content": "# A\n\nkeep\n\nnewer\n", "slug": "plan"})
    page = api.get("/d/plan/diff/1/3/rendered").text
    assert 'href="/d/plan/v/3/raw">source</a>' in page
    assert 'href="/d/plan/diff/1/3">changes</a>' in page
    assert '<span class="current">rendered changes</span>' in page
    assert 'href="/d/plan/v/1">1</a>' in page
    assert 'href="/d/plan/diff/1/2/rendered">2</a>' in page


def test_identical_versions_still_show_the_document(api: TestClient) -> None:
    api.post("/api/documents", json={"content": "# A\n", "source_name": "plan"})
    api.post("/api/documents/plan/versions/1/decision", json={"status": "approved"})
    api.post("/api/documents", json={"content": "# A\n", "slug": "plan"})
    page = api.get("/d/plan/diff/1/2/rendered").text
    assert "Nothing changed" in page
    assert "rdiff-changed" not in page
    assert 'class="mdr-block"' in page


def test_the_rendered_diff_reviews_the_newer_version(api: TestClient) -> None:
    make_versions(api)
    api.post("/d/plan/v/2/comments", data={"line_start": 5, "line_end": 5, "body": "why new?"})
    page = api.get("/d/plan/diff/1/2/rendered").text
    assert 'hx-post="/d/plan/v/2/comments"' in page
    assert 'hx-post="/d/plan/v/2/decision"' in page
    assert "why new?" in page


def test_the_older_versions_notes_sit_read_only_beside_it(api: TestClient) -> None:
    api.post("/api/documents", json={"content": "# A\n\nkeep\n\nold\n", "source_name": "plan"})
    api.post("/d/plan/v/1/comments", data={"line_start": 5, "line_end": 5, "body": "old point"})
    api.post("/api/documents", json={"content": "# A\n\nkeep\n\nnew\n", "slug": "plan"})
    page = api.get("/d/plan/diff/1/2/rendered").text
    old_margin = page.split('class="margin margin-old"', 1)[1].split("</aside>", 1)[0]
    assert "old point" in old_margin
    assert "Edit" not in old_margin
    assert "old point" not in page.split('id="sidebar"', 1)[1]


def test_no_old_margin_when_the_older_version_has_no_notes(api: TestClient) -> None:
    make_versions(api)
    assert "margin-old" not in api.get("/d/plan/diff/1/2/rendered").text


def test_a_superseded_pair_cannot_be_commented_on(api: TestClient) -> None:
    make_versions(api)
    api.post("/api/documents", json={"content": "# A\n\nkeep\n\nnewer\n", "slug": "plan"})
    page = api.get("/d/plan/diff/1/2/rendered").text
    assert "comment-panel" not in page
    assert "Request changes" not in page


def test_rendered_diff_escapes_markup(api: TestClient) -> None:
    api.post("/api/documents", json={"content": "# A\n", "source_name": "plan"})
    api.post(
        "/api/documents",
        json={"content": "# A\n\n<script>alert(1)</script>\n", "slug": "plan"},
    )
    page = api.get("/d/plan/diff/1/2/rendered").text
    assert "<script>alert(1)</script>" not in page
    assert "&lt;script&gt;" in page


def test_unknown_versions_are_404(api: TestClient) -> None:
    make_versions(api)
    assert api.get("/d/plan/diff/1/99/rendered").status_code == 404
    assert api.get("/d/nope/diff/1/2/rendered").status_code == 404


@pytest.mark.parametrize("prefix", ["", "/mdreview"])
def test_rendered_diff_links_carry_the_prefix(
    settings: Settings, monkeypatch: pytest.MonkeyPatch, prefix: str
) -> None:
    monkeypatch.setenv("MDREVIEW_ROOT_PATH", prefix)
    configured = Settings.load(
        host=settings.host, port=settings.port, database=settings.database
    )
    with TestClient(create_app(configured)) as client:
        client.post("/api/documents", json={"content": "# A\n\nold\n", "source_name": "plan"})
        client.post("/api/documents", json={"content": "# A\n\nnew\n", "slug": "plan"})
        page = client.get("/d/plan/diff/1/2/rendered").text

    assert f'href="{prefix}/d/plan/v/2"' in page
    assert f'href="{prefix}/d/plan/diff/1/2"' in page
