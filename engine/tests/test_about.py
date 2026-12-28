# SPDX-FileCopyrightText: 2026 LabLog contributors
# SPDX-License-Identifier: AGPL-3.0-only

"""The About page's build and credits (Principles VI, VIII, XVII), and the Menu that opens it."""

from __future__ import annotations

import datetime as dt
import re
import shutil
import subprocess
from importlib.resources import files
from typing import TYPE_CHECKING

from loglab_engine import about
from loglab_engine.about import CREDITS, Build

if TYPE_CHECKING:
    from pathlib import Path

    import pytest

COMMIT = "d928d21" + "0" * 33


def _fresh(monkeypatch: pytest.MonkeyPatch, value: str | None) -> Build | None:
    about.build.cache_clear()
    monkeypatch.delenv("LABLOG_BUILD", raising=False)
    monkeypatch.delenv("LOGLAB_BUILD", raising=False)
    if value is not None:
        monkeypatch.setenv("LABLOG_BUILD", value)
    try:
        return about.build()
    finally:
        about.build.cache_clear()


def test_a_named_build_is_shown_in_utc(monkeypatch: pytest.MonkeyPatch) -> None:
    """$LABLOG_BUILD's commit and date; the date is put in UTC (Principle VIII)."""
    found = _fresh(monkeypatch, f"{COMMIT.upper()} 2026-12-27T19:05:00-06:00")
    assert found == Build(commit=COMMIT, made=dt.datetime(2026, 12, 28, 1, 5, tzinfo=dt.UTC))


def test_a_named_build_without_a_date_is_still_shown(monkeypatch: pytest.MonkeyPatch) -> None:
    """Only a commit named: the build is shown with no date."""
    assert _fresh(monkeypatch, "d928d21") == Build(commit="d928d21", made=None)


def test_a_date_without_a_zone_is_not_guessed(monkeypatch: pytest.MonkeyPatch) -> None:
    """A time with no zone can't be put in UTC, so it is left out (Principle VIII)."""
    assert _fresh(monkeypatch, "d928d21 2026-12-27T19:05:00") == Build(commit="d928d21", made=None)


def test_a_build_that_is_not_a_commit_is_not_recorded(monkeypatch: pytest.MonkeyPatch) -> None:
    """Something that is not a commit is not shown as one (Principle XVII)."""
    assert _fresh(monkeypatch, "latest") is None


def test_no_checkout_means_no_build(tmp_path: Path) -> None:
    """Run from somewhere that is not a git checkout (the kiosk's image), nothing is made up."""
    assert about._from_git(tmp_path) is None


def test_a_checkout_names_its_commit(tmp_path: Path) -> None:
    """Run from a checkout (loglab-dev), the commit checked out is the build."""
    program = shutil.which("git")
    assert program is not None, "these tests need git"

    def git(*args: str) -> str:
        return subprocess.run(  # noqa: S603 -- fixed arguments
            [program, "-C", str(tmp_path), *args], check=True, capture_output=True, text=True
        ).stdout.strip()

    git("init", "-q")
    git(
        "-c",
        "user.name=t",
        "-c",
        "user.email=t@example.invalid",
        "commit",
        "-q",
        "--allow-empty",
        "-m",
        "x",
    )
    found = about._from_git(tmp_path)
    assert found is not None
    assert found.commit == git("rev-parse", "HEAD")
    assert found.made is not None
    assert found.made.tzinfo == dt.UTC


def test_every_credit_names_its_source() -> None:
    """Each kind of data is credited to where it comes from (Principle VI)."""
    used_for = {c.used_for for c in CREDITS}
    assert {
        "US calls",
        "Canadian calls",
        "POTA parks",
        "Country and zones of each call",
    } <= used_for
    assert all(c.source.strip() for c in CREDITS)


def _section(page: str, name: str) -> str:
    start = page.index(f'data-menu-section="{name}"')
    return page[start : page.index("</details>\n\n", start)]


def test_the_menu_groups_settings_by_what_they_are_for() -> None:
    """Each Menu entry sits under the heading for what an operator is trying to do."""
    page = (files("loglab_engine") / "web" / "index.html").read_text(encoding="utf-8")
    menu = page[
        page.index('id="menu-dialog"') : page.index("</dialog>", page.index('id="menu-dialog"'))
    ]
    headings = re.findall(r'data-menu-section="([a-z-]+)"', menu)
    assert headings == [
        "operation",
        "log-files",
        "accounts",
        "appearance",
        "lookups",
        "stations",
        "admin",
    ]
    wanted = {
        "operation": ["quickstart-open", "op-new", "op-edit", "op-choice"],
        "log-files": ["import-open", "export-open"],
        "accounts": ['data-menu-opens="qrz-open"', 'data-menu-opens="lotw-open"'],
        "appearance": ["arrange", "data-theme-choice"],
        "lookups": ["licenses-open", "parks-open"],
        "stations": ["agents-open", "lab-stock-open", "lab-profiles-open"],
        "admin": ["ov-open", "cleanup-open", "demo-row"],
    }
    for heading, entries in wanted.items():
        section = _section(menu, heading)
        for entry in entries:
            assert entry in section, (heading, entry)
    foot = menu[menu.index('class="menu-foot"') :]
    for entry in ("about-open", "secure-open", "sign-out"):
        assert entry in foot


def test_the_about_page_is_served() -> None:
    """About loads from the Engine, with no internet (Principle V)."""
    web = files("loglab_engine") / "web"
    page = (web / "index.html").read_text(encoding="utf-8")
    for name in ("about.js", "about.css"):
        assert f"/static/{name}" in page
        assert (web / name).is_file()
    assert 'id="about-dialog"' in page
