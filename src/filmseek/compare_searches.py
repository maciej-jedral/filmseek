from pathlib import Path

import yaml
from pydantic import BaseModel, Field, TypeAdapter

from filmseek.evaluate import FilmTitle

QUERIES_FILE = Path("evaluation/compare-searches/queries.yaml")


class ComparisonQuery(BaseModel):
    """A query for which a judge compares the results of two searches."""

    query: str = Field(min_length=1)
    # Only for checking that the test sets do not overlap. This is not an expected film, so it must
    # never be shown to a judge. Themes have none, because they were not written from a film.
    written_from: FilmTitle | None = None


def read_comparison_queries(file: Path) -> dict[str, list[ComparisonQuery]]:
    """Read the queries of the compare-searches test, grouped by category."""
    adapter = TypeAdapter(dict[str, list[ComparisonQuery]])
    return adapter.validate_python(yaml.safe_load(file.read_text(encoding="utf-8")))
