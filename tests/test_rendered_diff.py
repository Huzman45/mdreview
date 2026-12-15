"""The rendered diff pairs blocks by position in the line diff.

A mis-pairing here shows the reviewer the wrong old block beside a change, so
the mapping is tested directly rather than through the page.
"""

from __future__ import annotations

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


def kinds(result: rendered_diff.RenderedDiff) -> list[str]:
    return [row.kind.value for row in result.rows]


def test_an_unchanged_document_has_no_rows() -> None:
    result = rendered_diff.compare("# A\n\nsame\n", "# A\n\nsame\n")
    assert result.is_empty
    assert result.rows == ()


def test_a_revised_paragraph_reads_old_then_new() -> None:
    result = rendered_diff.compare("# A\n\nkeep\n\nold words\n", "# A\n\nkeep\n\nnew words\n")
    assert kinds(result) == ["unchanged", "unchanged", "removed", "changed"]
    assert "old words" in result.rows[2].html
    assert "new words" in result.rows[3].html


def test_an_inserted_paragraph_is_added() -> None:
    result = rendered_diff.compare("# A\n", "# A\n\nadded words\n")
    assert kinds(result) == ["unchanged", "added"]
    assert "added words" in result.rows[1].html


def test_a_removed_paragraph_is_shown_where_it_stood() -> None:
    result = rendered_diff.compare("# A\n\nbye\n\nkeep\n", "# A\n\nkeep\n")
    assert kinds(result) == ["unchanged", "removed", "unchanged"]
    assert "bye" in result.rows[1].html


def test_a_revised_heading_is_removed_then_changed() -> None:
    result = rendered_diff.compare("# Old\n\ntext\n", "# New\n\ntext\n")
    assert kinds(result) == ["removed", "changed", "unchanged"]
    assert "Old" in result.rows[0].html
    assert "New" in result.rows[1].html


def test_a_revised_list_is_one_changed_block() -> None:
    result = rendered_diff.compare("- one\n- two\n", "- one\n- two changed\n")
    assert kinds(result) == ["removed", "changed"]
    assert "<ul>" in result.rows[1].html


def test_a_revised_diagram_keeps_both_renditions() -> None:
    old = "```mermaid\ngraph TD; A-->B\n```\n"
    new = "```mermaid\ngraph TD; A-->C\n```\n"
    result = rendered_diff.compare(old, new)
    assert result.has_diagrams
    assert kinds(result) == ["removed", "changed"]
    assert "A--&gt;B" in result.rows[0].html
    assert "A--&gt;C" in result.rows[1].html


def test_a_move_is_a_removal_plus_an_addition() -> None:
    result = rendered_diff.compare("one\n\ntwo\n", "two\n\none\n")
    assert "added" in kinds(result)
    assert "removed" in kinds(result)


def sides(result: rendered_diff.RenderedDiff) -> list[tuple[list[str], list[str]]]:
    return [
        ([row.kind.value for row in pair.old], [row.kind.value for row in pair.new])
        for pair in result.pairs
    ]


def test_a_revision_stands_beside_what_it_replaced() -> None:
    result = rendered_diff.compare("# A\n\nold words\n\nkeep\n", "# A\n\nnew words\n\nkeep\n")
    assert sides(result) == [
        (["unchanged"], ["unchanged"]),
        (["removed"], ["changed"]),
        (["unchanged"], ["unchanged"]),
    ]
    assert [pair.unchanged for pair in result.pairs] == [True, False, True]


def test_an_insertion_and_a_removal_leave_the_other_side_empty() -> None:
    assert sides(rendered_diff.compare("# A\n", "# A\n\nadded\n"))[-1] == ([], ["added"])
    assert sides(rendered_diff.compare("# A\n\nbye\n", "# A\n"))[-1] == (["removed"], [])


def test_a_run_of_changes_is_one_pair() -> None:
    result = rendered_diff.compare("# A\n\none\n\ntwo\n", "# B\n\nuno\n\ndos\n")
    assert sides(result) == [
        (["removed", "removed", "removed"], ["changed", "changed", "changed"]),
    ]


def test_markup_in_a_changed_block_stays_text() -> None:
    result = rendered_diff.compare("# A\n", "# A\n\n<script>alert(1)</script>\n")
    html = result.rows[-1].html
    assert "<script>alert(1)</script>" not in html
    assert "&lt;script&gt;" in html


def make_versions(api: TestClient) -> None:
    api.post("/api/documents", json={"content": "# A\n\nkeep\n\nold\n", "source_name": "plan"})
    api.post("/api/documents", json={"content": "# A\n\nkeep\n\nnew\n", "slug": "plan"})


def test_the_rendered_diff_page_marks_changed_blocks(api: TestClient) -> None:
    make_versions(api)
    page = api.get("/d/plan/diff/1/2/rendered")
    assert page.status_code == 200
    assert "rdiff-removed" in page.text
    assert "rdiff-changed" in page.text
    changed = next(
        pair for pair in page.text.split('class="rdiff-pair') if "rdiff-removed" in pair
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
    assert "Comparing version 1 with 3" in page.text
    assert "newer" in page.text
    assert "rdiff-removed" in page.text


def test_identical_versions_report_no_rendered_change(api: TestClient) -> None:
    api.post("/api/documents", json={"content": "# A\n", "source_name": "plan"})
    api.post("/api/documents/plan/versions/1/decision", json={"status": "approved"})
    api.post("/api/documents", json={"content": "# A\n", "slug": "plan"})
    page = api.get("/d/plan/diff/1/2/rendered").text
    assert "Nothing changed" in page
    assert "rdiff-row" not in page


def test_rendered_diff_is_read_only(api: TestClient) -> None:
    make_versions(api)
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
