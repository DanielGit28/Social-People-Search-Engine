"""Load named SQL files shipped in `seed/sql/`."""

from functools import cache
from importlib.resources import files


@cache
def sql(name: str) -> str:
    """Return the text of `seed/sql/<name>.sql`. Raises FileNotFoundError for unknown names."""
    return files("seed").joinpath("sql", f"{name}.sql").read_text(encoding="utf-8")
