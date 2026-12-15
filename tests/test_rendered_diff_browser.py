"""Commenting from the rendered diff, in a real browser.

The view only works if selection and note placement find the new column's
blocks and never the old column's, which no HTML assertion can show. Skipped
when the browser is not installed, like the other browser modules.
"""

from __future__ import annotations

import contextlib
import os
import socket
import subprocess
import sys
from collections.abc import Iterator

import httpx
import pytest

pytest.importorskip("playwright.sync_api", reason="playwright is not installed")

from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import sync_playwright

OLD = "# Plan\n\nKept paragraph.\n\nOld wording here.\n"
NEW = "# Plan\n\nKept paragraph.\n\nNew wording here.\n"


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


@pytest.fixture(scope="module")
def live(tmp_path_factory: pytest.TempPathFactory) -> Iterator[str]:
    data = tmp_path_factory.mktemp("rdiff-data")
    work = tmp_path_factory.mktemp("rdiff-work")
    port = free_port()
    inherited = {k: v for k, v in os.environ.items() if not k.startswith("MDREVIEW_")}
    env = {**inherited, "MDREVIEW_DATA_DIR": str(data), "MDREVIEW_PORT": str(port)}

    (work / "PLAN.md").write_text(OLD, encoding="utf-8")
    subprocess.run(
        [sys.executable, "-m", "mdreview", "submit", "PLAN.md", "--no-open"],
        capture_output=True,
        text=True,
        env=env,
        cwd=work,
        timeout=60,
        check=True,
    )
    base = f"http://127.0.0.1:{port}"
    httpx.post(
        f"{base}/api/documents/plan/versions/1/comments",
        json={"line_start": 5, "line_end": 5, "body": "reword this"},
        timeout=10,
    ).raise_for_status()
    httpx.post(
        f"{base}/api/documents", json={"content": NEW, "slug": "plan"}, timeout=10
    ).raise_for_status()

    try:
        yield base
    finally:
        with contextlib.suppress(Exception):
            pid = httpx.get(f"{base}/healthz", timeout=5).json().get("pid")
            if pid:
                os.kill(int(pid), 15)


@pytest.fixture(scope="module")
def browser() -> Iterator[object]:
    with sync_playwright() as p:
        try:
            instance = p.chromium.launch()
        except PlaywrightError as exc:  # pragma: no cover - environment dependent
            pytest.skip(f"chromium is not installed: {exc}")
        try:
            yield instance
        finally:
            instance.close()


@pytest.fixture
def page(browser, live: str):
    context = browser.new_context(viewport={"width": 1600, "height": 900})
    page = context.new_page()
    page.goto(live + "/d/plan/diff/1/2/rendered", wait_until="domcontentloaded")
    page.wait_for_selector(".margin.anchored")
    try:
        yield page
    finally:
        context.close()


def test_only_the_new_column_selects(page) -> None:
    page.locator(".rdiff-old p", has_text="Old wording").click()
    assert page.locator(".selected").count() == 0
    assert page.locator("#comment-submit").is_disabled()

    page.locator(".rdiff-new p", has_text="New wording").click()
    assert page.locator("#line_start").input_value() == "5"
    assert page.locator("#comment-submit").is_enabled()


def test_a_note_lands_beside_the_new_block(page) -> None:
    block = page.locator(".rdiff-new p", has_text="New wording")
    block.click()
    page.locator("#comment-body").fill("why the new wording?")
    page.locator("#comment-submit").click()

    note = page.locator(".note", has_text="why the new wording?")
    note.wait_for()
    assert note.get_attribute("data-line-start") == "5"
    page.wait_for_function("document.querySelector('.margin.anchored') !== null")
    note_box = note.bounding_box()
    block_box = block.bounding_box()
    assert note_box and block_box
    assert abs(note_box["y"] - block_box["y"]) < 4, "the note is not level with its block"


def test_the_older_versions_note_sits_beside_its_own_block(page) -> None:
    note = page.locator(".margin-old .note", has_text="reword this")
    block = page.locator(".rdiff-old p", has_text="Old wording")
    note_box = note.bounding_box()
    block_box = block.bounding_box()
    assert note_box and block_box
    assert abs(note_box["y"] - block_box["y"]) < 4, "the old note is not level with its block"
    assert note_box["x"] < block_box["x"], "the old note is not left of the old column"

    note.hover()
    assert "referenced" in (block.get_attribute("class") or "")
