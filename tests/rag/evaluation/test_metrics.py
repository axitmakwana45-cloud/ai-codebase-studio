
import pytest

from tests.rag.evaluation.metrics import (
    precision_at_k,
    recall_at_k,
    hit_rate_at_k,
    reciprocal_rank,
    ndcg_at_k,
)


@pytest.fixture
def retrieved_ids():
    return ["A", "C", "B", "D"]


@pytest.fixture
def relevant_ids():
    return {"A", "B"}


def test_precision_at_k(retrieved_ids, relevant_ids):
    assert precision_at_k(
        retrieved_ids,
        relevant_ids,
        k=3,
    ) == pytest.approx(2 / 3)


def test_recall_at_k(retrieved_ids, relevant_ids):
    assert recall_at_k(
        retrieved_ids,
        relevant_ids,
        k=3,
    ) == pytest.approx(1.0)


def test_hit_rate_at_k(retrieved_ids, relevant_ids):
    assert hit_rate_at_k(
        retrieved_ids,
        relevant_ids,
        k=3,
    ) == 1.0


def test_reciprocal_rank(retrieved_ids, relevant_ids):
    assert reciprocal_rank(
        retrieved_ids,
        relevant_ids,
    ) == pytest.approx(1.0)



def test_ndcg_at_k_ideal_ranking():
    retrieved = ["A", "B", "C", "D"]
    relevant = {"A", "B"}

    assert ndcg_at_k(
        retrieved,
        relevant,
        k=3,
    ) == pytest.approx(1.0)

def test_no_relevant_results():
    retrieved = ["C", "D", "E"]
    relevant = {"A", "B"}

    assert precision_at_k(retrieved, relevant, 3) == 0.0
    assert recall_at_k(retrieved, relevant, 3) == 0.0
    assert hit_rate_at_k(retrieved, relevant, 3) == 0.0
    assert reciprocal_rank(retrieved, relevant) == 0.0
    assert ndcg_at_k(retrieved, relevant, 3) == 0.0


def test_invalid_k():
    with pytest.raises(ValueError):
        precision_at_k(["A"], {"A"}, 0)


def test_empty_relevant_ids():
    with pytest.raises(ValueError):
        recall_at_k(["A"], set(), 3)
