"""Versioned meal-plan prompts (FR-08, FR-13; ADR-0004, ADR-0013).

`PROMPT_VERSION` names the files `<version>.{system,user,repair}.md` in this folder and is stored on
every meal plan and every `llm.call` event. Any edit to these files is a new version: copy them to
the next version, bump `PROMPT_VERSION`, and rerun `make eval-ai-nutrition`. `prompt_sha256` makes
an unversioned edit detectable (tests/test_eval_nutrition.py).
"""

import hashlib
import json
from collections.abc import Mapping, Sequence
from functools import cache
from pathlib import Path
from string import Template

from app.schemas import nutrition as limits
from app.services.nutrition import policy
from app.services.nutrition.data import RecipeFacts
from app.services.nutrition.inputs import MealInputs

PROMPT_VERSION = "meal-v1"
PROMPT_DIR = Path(__file__).resolve().parent
PARTS = ("system", "user", "repair")


@cache
def _template(version: str, part: str) -> Template:
    return Template((PROMPT_DIR / f"{version}.{part}.md").read_text())


def prompt_sha256(version: str = PROMPT_VERSION, directory: Path = PROMPT_DIR) -> str:
    """Hash of the prompt files with CRLF normalised to LF. Covers only these files: not the
    recipe table, the schema or the model settings (docs/evaluation/README.md)."""
    digest = hashlib.sha256()
    for part in PARTS:
        digest.update((directory / f"{version}.{part}.md").read_bytes().replace(b"\r\n", b"\n"))
    return digest.hexdigest()


def _window(slot: str) -> str:
    start, end = policy.SLOT_WINDOWS[slot]  # type: ignore[index]
    return f"{start}-{end}"


def system_prompt(recipes: Mapping[str, RecipeFacts], version: str = PROMPT_VERSION) -> str:
    rows = "\n".join(
        f"| {f.id} | {f.recipe.name} | {', '.join(f.recipe.meal_slots)} "
        f"| {f.per_serving.energy_kcal:.0f} | {f.per_serving.protein_g:.0f} |"
        for f in recipes.values()
    )
    return _template(version, "system").substitute(
        recipe_rows=rows,
        breakfast_window=_window("breakfast"),
        lunch_window=_window("lunch"),
        dinner_window=_window("dinner"),
        snack_window=_window("snack"),
        min_gap=policy.MIN_GAP_MINUTES,
        servings_step=limits.SERVINGS_STEP,
        servings_min=limits.SERVINGS[0],
        servings_max=limits.SERVINGS[1],
    )


def user_prompt(inputs: MealInputs, version: str = PROMPT_VERSION) -> str:
    return _template(version, "user").substitute(
        preferences_json=json.dumps(inputs.prompt_fields(), indent=2)
    )


def repair_prompt(issues: Sequence[str], version: str = PROMPT_VERSION) -> str:
    return _template(version, "repair").substitute(
        issues="\n".join(f"- {issue}" for issue in issues[:20])
    )
