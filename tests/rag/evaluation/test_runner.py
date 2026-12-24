
import pytest

from tests.rag.evaluation.runner import evaluate_retriever
from tests.rag.evaluation.dataset import EVALUATION_DATASET


@pytest.mark.asyncio
async def test_evaluation_runner():
    """
    Fake retriever returns the ground-truth relevant chunks.

    This verifies the evaluation runner itself.
    """

    expected_results = {
        example.query: list(example.relevant_chunk_ids)
        for example in EVALUATION_DATASET
    }

    def fake_retriever(query):
        return expected_results[query]

    report = await evaluate_retriever(
        fake_retriever,
        dataset=EVALUATION_DATASET,
    )

    assert report["queries_evaluated"] == 5

    assert report["metrics"][1]["recall"] == pytest.approx(0.9)

    assert report["metrics"][3]["recall"] == pytest.approx(1.0)

    assert report["metrics"][5]["recall"] == pytest.approx(1.0)

    assert report["metrics"][10]["recall"] == pytest.approx(1.0)

    assert report["mrr"] == pytest.approx(1.0)


@pytest.mark.asyncio
async def test_evaluation_runner_supports_async_retriever():
    async def fake_retriever(query):
        example = next(
            example
            for example in EVALUATION_DATASET
            if example.query == query
        )

        return list(example.relevant_chunk_ids)

    report = await evaluate_retriever(
        fake_retriever,
        dataset=EVALUATION_DATASET,
    )

    assert report["queries_evaluated"] == 5
    assert report["mrr"] == pytest.approx(1.0)


@pytest.mark.asyncio
async def test_evaluation_runner_empty_dataset():
    with pytest.raises(ValueError):
        await evaluate_retriever(
            lambda query: [],
            dataset=[],
        )


@pytest.mark.asyncio
async def test_evaluation_runner_invalid_retriever_result():
    def invalid_retriever(query):
        return "not a list"

    with pytest.raises(ValueError):
        await evaluate_retriever(
            invalid_retriever,
            dataset=EVALUATION_DATASET,
        )
