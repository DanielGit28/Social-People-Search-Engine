from importlib.resources import files

import pytest

from seed.queries import sql

SQL_DIR = files("seed").joinpath("sql")
NAMES = sorted(p.name.removesuffix(".sql") for p in SQL_DIR.iterdir() if p.name.endswith(".sql"))


def test_expected_queries_ship_with_the_package():
    assert set(NAMES) >= {
        "row_counts",
        "degree_distribution",
        "asymmetric_connections",
        "people_by_handle",
        "name_collisions",
    }


@pytest.mark.parametrize("name", NAMES)
def test_query_files_are_single_read_only_statements(name):
    text = sql(name)
    body = "\n".join(line for line in text.splitlines() if not line.lstrip().startswith("--"))
    assert body.strip().upper().startswith("SELECT"), name
    assert body.strip().rstrip(";").count(";") == 0, f"{name}: one statement per file"


@pytest.mark.parametrize("name", NAMES)
def test_documented_params_match_placeholders(name):
    text = sql(name)
    header = next((ln for ln in text.splitlines() if ln.startswith("-- params:")), "")
    for line in text.splitlines():
        if "%(" in line and not line.startswith("--"):
            param = line.split("%(")[1].split(")s")[0]
            assert param in header, f"{name}: %({param})s not listed in '-- params:' header"


def test_unknown_query_raises():
    with pytest.raises(FileNotFoundError):
        sql("does_not_exist")
