"""Deploy gate: nutrition values must be verified before they are hosted (M5 S8, FR-08, FR-13).

    cd services/api
    uv run python -m app.scripts.nutrition_gate [--allow-unverified] [--table <path>]

`data/nutrition/ingredients.json` says where its values come from in `values_source`. While that
still says "transcribed" (entered by hand, not checked against USDA FoodData Central, see
data/nutrition/README.md) the deploy workflow stops here. `--allow-unverified` is the owner's
explicit, logged override for a knowing demo deploy. Exit codes: 0 pass, 1 blocked.
Writes a short Markdown note to `$GITHUB_STEP_SUMMARY` when that is set (GitHub Actions).
"""

import argparse
import json
import os
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from app.core.paths import DATA_ROOT

DEFAULT_TABLE = DATA_ROOT / "nutrition" / "ingredients.json"
UNVERIFIED_MARKER = "transcribed"


@dataclass(frozen=True)
class GateResult:
    ok: bool
    overridden: bool
    message: str


def evaluate(values_source: str, *, allow_unverified: bool) -> GateResult:
    verified = bool(values_source.strip()) and UNVERIFIED_MARKER not in values_source.lower()
    if verified:
        return GateResult(True, False, "Nutrition values are marked as verified against FDC.")
    problem = (
        "values_source still says the nutrition values were transcribed, not verified against "
        "USDA FoodData Central"
        if values_source.strip()
        else "values_source is missing, so nothing says where the nutrition values come from"
    )
    if allow_unverified:
        return GateResult(True, True, f"Gate overridden by the owner: {problem}.")
    return GateResult(
        False,
        False,
        f"{problem}. Verify them (data/nutrition/README.md) or re-run the Deploy workflow by "
        "hand with allow_unverified_nutrition ticked.",
    )


def _summary(lines: str) -> None:
    path = os.environ.get("GITHUB_STEP_SUMMARY")
    if path:
        with open(path, "a", encoding="utf-8") as f:
            f.write(lines + "\n")


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Refuse to deploy unverified nutrition values.")
    parser.add_argument("--table", type=Path, default=DEFAULT_TABLE)
    parser.add_argument("--allow-unverified", action="store_true")
    args = parser.parse_args(argv)

    raw = json.loads(args.table.read_text(encoding="utf-8")).get("values_source")
    values_source = raw if isinstance(raw, str) else ""
    result = evaluate(values_source, allow_unverified=args.allow_unverified)

    if not result.ok:
        print(f"::error title=Nutrition gate::{result.message}")
        _summary(f"### Nutrition gate: blocked\n\n{result.message}")
        return 1
    if result.overridden:
        print(f"::warning title=Nutrition gate::{result.message}")
        _summary(f"### Nutrition gate: overridden\n\n{result.message}")
    else:
        print(result.message)
        _summary(f"### Nutrition gate: passed\n\n{result.message}")
    return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
