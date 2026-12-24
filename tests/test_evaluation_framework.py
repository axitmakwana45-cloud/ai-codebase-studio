import pytest

from evaluation.datasets import get_dataset
from evaluation.evaluators.code_intelligence import CodeIntelligenceEvaluator
from evaluation.evaluators.rag import RAGEvaluator
from evaluation.metrics import (
    ndcg_at_k,
    percentile,
    precision_recall_f1,
    recall_at_k,
)
from evaluation.runner import dataset_sha256
from evaluation.schemas import EvaluationStatus


def test_precision_recall_f1():
    precision, recall, f1 = precision_recall_f1(
        ["a", "b", "c"],
        ["a", "b", "d"],
    )
    assert precision == pytest.approx(2 / 3)
    assert recall == pytest.approx(2 / 3)
    assert f1 == pytest.approx(2 / 3)


def test_retrieval_metrics():
    assert recall_at_k(["a", "b"], {"a", "c"}, 2) == 0.5
    assert ndcg_at_k(["a", "b"], {"a"}, 2) == pytest.approx(1.0)


def test_percentile():
    assert percentile([10.0, 20.0, 30.0], 50) == 20.0
    assert percentile([10.0, 20.0, 30.0], 95) == pytest.approx(29.0)


@pytest.mark.asyncio
async def test_code_intelligence_evaluator():
    dataset = get_dataset("code_intelligence")
    evaluator = CodeIntelligenceEvaluator()
    results = await evaluator.evaluate_all(dataset.cases)
    assert results[0].status == EvaluationStatus.PASSED
    assert results[0].actual_output["cyclomatic_complexity"] == 2


@pytest.mark.asyncio
async def test_rag_evaluator():
    dataset = get_dataset("rag_retrieval")
    answers = {
        "Where is JWT access token creation implemented?": ["B"],
        "How does user registration work?": ["C"],
        "Where is password validation implemented?": ["A", "E"],
        "How are payments processed?": ["D"],
        "How is the database session created and closed?": ["F"],
    }
    evaluator = RAGEvaluator(
        retriever=lambda query: answers[query],
    )
    results = await evaluator.evaluate_all(dataset.cases)
    assert all(
        result.status == EvaluationStatus.PASSED
        for result in results
    )


def test_dataset_sha256_is_stable():
    dataset = get_dataset("rag_retrieval")
    assert len(dataset_sha256(dataset)) == 64
