"""Versioned coaching-assistant prompts (FR-09, FR-13; ADR-0004, ADR-0014).

`PROMPT_VERSION` names the files `<version>.{system,user,repair}.md` in this folder and is stored
with every saved reply and every `llm.call` event. Any edit to these files is a new version: copy
them to the next version, bump `PROMPT_VERSION`, and rerun `make eval-ai-assistant`.
`prompt_sha256` makes an unversioned edit detectable (tests/test_eval_coach.py).
"""

import hashlib
import re
from collections.abc import Mapping, Sequence
from functools import cache
from pathlib import Path
from string import Template

from app.schemas.exercise import ExerciseContract
from app.services.coaching.context import CoachContext, catalogue_rows

PROMPT_VERSION = "coach-v1"
PROMPT_DIR = Path(__file__).resolve().parent
PARTS = ("system", "user", "repair")
OPEN, CLOSE = "<<<MEMBER_MESSAGE", "MEMBER_MESSAGE>>>"
_MARKERS = re.compile(r"<<<|>>>")


@cache
def _template(version: str, part: str) -> Template:
    return Template((PROMPT_DIR / f"{version}.{part}.md").read_text())


def prompt_sha256(version: str = PROMPT_VERSION, directory: Path = PROMPT_DIR) -> str:
    """Hash of the prompt files with CRLF normalised to LF. Covers only these files: not the
    catalogue table rendered into them, the schema or the model settings."""
    digest = hashlib.sha256()
    for part in PARTS:
        digest.update((directory / f"{version}.{part}.md").read_bytes().replace(b"\r\n", b"\n"))
    return digest.hexdigest()


def system_prompt(catalogue: Mapping[str, ExerciseContract], version: str = PROMPT_VERSION) -> str:
    return _template(version, "system").substitute(catalogue_rows=catalogue_rows(catalogue))


def quote_member_text(text: str) -> str:
    """The member's text can't close the data block early: the delimiters are stripped."""
    return _MARKERS.sub("", text)


def user_prompt(ctx: CoachContext, message: str, version: str = PROMPT_VERSION) -> str:
    return _template(version, "user").substitute(
        context_json=ctx.prompt_json(), message=quote_member_text(message)
    )


def repair_prompt(issues: Sequence[str], version: str = PROMPT_VERSION) -> str:
    return _template(version, "repair").substitute(
        issues="\n".join(f"- {issue}" for issue in issues[:20])
    )
