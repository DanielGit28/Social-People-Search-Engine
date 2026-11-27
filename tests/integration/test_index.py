"""Analyzer behaviour inside the real OpenSearch index (requires `make up && make seed`)."""

import os

import pytest
from opensearchpy import OpenSearch

pytestmark = pytest.mark.integration
OS = OpenSearch(hosts=[os.environ.get("OPENSEARCH_URL", "http://localhost:9200")])


def tokens(analyzer: str, text: str) -> list[str]:
    r = OS.indices.analyze(index="people", body={"analyzer": analyzer, "text": text})
    return [t["token"] for t in r["tokens"]]


def test_name_text_folds_accents_and_case():
    assert tokens("name_text", "José RODRÍGUEZ") == ["jose", "rodriguez"]


def test_name_prefix_indexes_word_prefixes():
    t = tokens("name_prefix", "Rodríguez")
    assert {"ro", "rod", "rodri", "rodriguez"} <= set(t)


def test_alias_points_at_versioned_index():
    assert list(OS.indices.get_alias(name="people")) == ["people_v1"]


def test_accented_and_unaccented_queries_match_the_same_people():
    def ids(q: str) -> set[str]:
        body = {"query": {"match": {"full_name": {"query": q, "operator": "and"}}}, "size": 50}
        return {h["_id"] for h in OS.search(index="people", body=body)["hits"]["hits"]}

    plain, accented = ids("maria rodriguez"), ids("María Rodríguez")
    assert plain == accented and len(plain) >= 15
