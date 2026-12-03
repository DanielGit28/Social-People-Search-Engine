from collections.abc import Sequence
from typing import Any

from core.embeddings import add_embeddings, profile_text
from core.search import queries
from core.search.index import MAPPINGS, hybrid_pipeline, index_body

DOC = {
    "id": 7,
    "full_name": "María Rodríguez",
    "title": "Backend Engineer",
    "headline": "Backend Engineer",
    "company_name": "Kodama Labs",
    "city_name": "Heredia",
    "country": "Costa Rica",
}


def test_profile_text_is_descriptive_without_the_name_and_without_repeats():
    text = profile_text(DOC)
    assert text == "Backend Engineer. Kodama Labs. Heredia. Costa Rica"
    assert "María" not in text


class FakeEmbedder:
    dims = 2

    def embed_documents(self, texts: Sequence[str]) -> list[list[float]]:
        return [[float(len(t)), 1.0] for t in texts]

    def embed_query(self, text: str) -> list[float]:
        return [1.0, 0.0]


def test_add_embeddings_sets_one_vector_per_doc_in_one_call():
    docs: list[dict[str, Any]] = [
        dict(DOC),
        {**DOC, "id": 8, "title": "Designer", "headline": None},
    ]
    add_embeddings(FakeEmbedder(), docs)
    assert [len(d["embedding"]) for d in docs] == [2, 2]
    assert docs[0]["embedding"] != docs[1]["embedding"]


def test_index_v2_has_knn_vector_only_when_embeddings_are_on():
    on = index_body(256)
    assert on["settings"]["knn"] is True
    field = on["mappings"]["properties"]["embedding"]
    assert field["dimension"] == 256 and field["method"]["engine"] == "lucene"
    assert "embedding" not in index_body(None)["mappings"]["properties"]
    assert "embedding" not in MAPPINGS["properties"]  # the shared base is never mutated


def test_hybrid_pipeline_normalizes_then_weights_keyword_and_semantic():
    proc = hybrid_pipeline(0.3, 0.7)["phase_results_processors"][0]["normalization-processor"]
    assert proc["normalization"]["technique"] == "min_max"
    assert proc["combination"]["parameters"]["weights"] == [0.3, 0.7]


def test_hybrid_query_applies_privacy_and_filters_to_both_sides():
    privacy = queries.privacy_filter(1, [2], [3])
    body = queries.hybrid_query("backend engineers", [0.1, 0.2], privacy, city_id=9, size=50)
    keyword, semantic = body["query"]["hybrid"]["queries"]
    expected = [privacy, {"term": {"city_id": 9}}]
    assert keyword["bool"]["filter"] == expected
    knn = semantic["knn"]["embedding"]
    assert knn["k"] == 50 and knn["vector"] == [0.1, 0.2]
    assert knn["filter"] == {"bool": {"filter": expected}}
    assert body["size"] == 50 and "embedding" not in body["_source"]


def test_keyword_search_is_unchanged_by_the_refactor():
    privacy = queries.privacy_filter(None, [], [])
    body = queries.search_query("ana", privacy, company_id=4)
    bool_q = body["query"]["bool"]
    assert bool_q["filter"] == [privacy, {"term": {"company_id": 4}}]
    assert bool_q["must"][0]["multi_match"]["query"] == "ana"
    assert queries.search_query("", privacy)["query"]["bool"]["must"] == [{"match_all": {}}]


def test_descriptive_query_lets_each_term_match_a_different_field():
    body = queries.descriptive_query("Product managers in Bogota", [])
    terms = [c["multi_match"]["query"] for c in body["bool"]["should"]]
    assert terms == ["product", "managers", "bogota"]  # "in" dropped
    assert body["bool"]["minimum_should_match"] == "3<75%"  # 3 terms: all required
    fields = body["bool"]["should"][0]["multi_match"]["fields"]
    assert "title.en^2" in fields and "city_name^1.5" in fields
    assert body["bool"]["should"][0]["multi_match"]["fuzziness"] == "AUTO"


def test_descriptive_query_of_only_stopwords_falls_back_to_keyword():
    body = queries.descriptive_query("in the", [])
    assert "must" in body["bool"]


def test_industry_is_indexed_and_embedded():
    from core.search.documents import to_doc

    row = {**DOC, "handle": "m", "headline": None, "company_id": 1, "company_industry": "Fintech",
           "school_id": None, "school_name": None, "city_id": 2, "lat": None, "lon": None,
           "is_private": False, "connection_count": 0, "version": 1}  # fmt: skip
    doc = to_doc(row)
    assert doc["company_industry"] == "Fintech" and "company_industry" in MAPPINGS["properties"]
    assert "Fintech" in profile_text(doc)


class ZeroEmbedder(FakeEmbedder):
    def embed_documents(self, texts: Sequence[str]) -> list[list[float]]:
        return [[0.0, 0.0] if t == "Kodama Labs" else [1.0, 0.5] for t in texts]


def test_profiles_with_nothing_to_embed_get_no_vector():
    # OpenSearch rejects zero vectors for cosine k-NN, so the indexer must not send one.
    name_only = {"id": 1, "full_name": "Test Person"}
    unknown_words = {"id": 2, "full_name": "X", "company_name": "Kodama Labs"}
    normal = dict(DOC)
    docs = [name_only, unknown_words, normal]
    add_embeddings(ZeroEmbedder(), docs)
    assert "embedding" not in name_only and "embedding" not in unknown_words
    assert normal["embedding"] == [1.0, 0.5]
