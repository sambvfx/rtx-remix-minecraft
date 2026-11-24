# SPDX-FileCopyrightText: Copyright (c) 2026 NVIDIA CORPORATION & AFFILIATES. All rights reserved.
# SPDX-License-Identifier: Apache-2.0
"""The commands the session guide and the verification skill show must be ones the tools accept.

Guidance that names a command the tools no longer have sends its reader, often an agent, down a dead end, so every
`tools\\rtx.bat` line and every steps-file line in those documents is parsed with the real parsers here.
"""

import re

import pytest

from rtx_tools import cli, session
from rtx_tools.benchmark import util

pytestmark = pytest.mark.usefixtures("isolated_tools_config")

REPO = util.PROJECT_DIR
SKILL = REPO / ".claude" / "skills" / "verify-in-game"
DOCUMENTS = [REPO / "tools" / "docs" / "SESSIONS.md", SKILL / "SKILL.md"]
STEPS_FILES = [SKILL / "example" / "steps.txt"]
# The commands this guidance owns. Other rtx.bat commands have their own guides and tests.
OWNED = ("session", "burst", "world new", "world stage")

_FENCE = re.compile(r"^```(\w*)\s*$")
_TOOL_LINE = re.compile(r"^tools\\rtx\.bat\s+(.+)$")


def fenced_blocks(text: str) -> list[tuple[str, list[str]]]:
    blocks, language, lines = [], None, []
    for line in text.splitlines():
        fence = _FENCE.match(line.strip())
        if fence and language is None:
            language, lines = fence.group(1), []
        elif fence:
            blocks.append((language, lines))
            language = None
        elif language is not None:
            lines.append(line)
    return blocks


def tool_lines() -> list[tuple[str, str]]:
    found = []
    for document in DOCUMENTS:
        for language, lines in fenced_blocks(document.read_text(encoding="utf-8")):
            if language != "batch":
                continue
            for line in lines:
                match = _TOOL_LINE.match(line.strip())
                if match and match.group(1).startswith(OWNED):
                    found.append((document.name, match.group(1)))
    return found


def step_lines() -> list[tuple[str, str]]:
    found = []
    for document in DOCUMENTS:
        for language, lines in fenced_blocks(document.read_text(encoding="utf-8")):
            if language == "text":
                found += [(document.name, line) for line in lines]
    for steps in STEPS_FILES:
        found += [(steps.name, line) for line in steps.read_text(encoding="utf-8").splitlines()]
    return found


def test_the_documents_show_commands_to_check():
    assert len(tool_lines()) >= 10
    assert len([line for _, line in step_lines() if session.split_step(line)]) >= 10


@pytest.mark.parametrize(("document", "line"), tool_lines())
def test_every_shown_tool_command_parses(document, line):
    try:
        cli.build_parser().parse_args(session.split_step(line))
    except SystemExit as error:
        pytest.fail(f"{document} shows a command the tools reject: tools\\rtx.bat {line} ({error})")


@pytest.mark.parametrize(("document", "line"), step_lines())
def test_every_shown_step_parses(document, line):
    words = session.split_step(line)
    if not words:
        return
    try:
        cli.session_step_parser().parse_args(words)
    except SystemExit as error:
        pytest.fail(f"{document} shows a step the tools reject: {line} ({error})")


def test_a_command_the_tools_do_not_have_is_caught():
    with pytest.raises(SystemExit):
        cli.build_parser().parse_args(session.split_step("session teleport 1 2 3"))
    with pytest.raises(SystemExit):
        cli.session_step_parser().parse_args(session.split_step("launch --world x"))
