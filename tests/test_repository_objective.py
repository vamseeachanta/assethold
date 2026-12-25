"""The repository Objective section (#60) appears word for word in AGENTS.md and README.md."""

from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]

OBJECTIVE = """## Objective

Asset classes in real terms (true value, 10-year projections including the policy-normalised case, marginal steps for holders) from free public data, ending as Deckhand tools (issues #42 to #45).

- Serves: More useful MCP tools; Private stays private
- Measure: Asset tools live; data sources all free and public.
- Ecosystem objective: watch real-world work, help with the Deckhand MCP, reach people, do the work, offer paid support, and improve every cycle.
- Seamless rule: each repository states what it hands to the next layer and one measure. Work that moves neither this repository's measure nor an ecosystem objective's measure waits.
"""


@pytest.mark.parametrize("name", ["AGENTS.md", "README.md"])
def test_objective_section_is_verbatim_and_first(name: str) -> None:
    text = (ROOT / name).read_text(encoding="utf-8")
    assert OBJECTIVE in text
    assert text.count("## Objective") == 1
    headings = [line for line in text.splitlines() if line.startswith("## ")]
    assert headings[0] == "## Objective"
