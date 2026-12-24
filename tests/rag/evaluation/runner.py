
import inspect
from collections.abc import Callable

from tests.rag.evaluation.metrics import (
    precision_at_k,
    recall_at_k,
    hit_rate_at_k,
    reciprocal_rank,
    ndcg_at_k,
)
from tests.rag.evaluation.dataset import EVALUATION_DATASET


K_VALUES = (1, 3, 5, 10)


async def evaluate_retriever(
    retriever: Callable,
    *,
    dataset=EVALUATION_DATASET,
    k_values=K_VALUES,
) -> dict:
    """
    Evaluate a retrieval method against a fixed dataset.

    retriever(query) must return a list of chunk IDs.
    Supports synchronous and asynchronous retrievers.
    """

    if not dataset:
        raise ValueError("Evaluation dataset must not be empty")

    if not k_values:
        raise ValueError("k_values must not be empty")

    for k in k_values:
        if not isinstance(k, int) or isinstance(k, bool) or k < 1:
            raise ValueError("Every k value must be a positive integer")

    query_results = []

    for example in dataset:
        retrieved_ids = retriever(example.query)

        if inspect.isawaitable(retrieved_ids):
            retrieved_ids = await retrieved_ids

        if not isinstance(retrieved_ids, (list, tuple)):
            raise ValueError(
                "Retriever must return a list or tuple of chunk IDs"
            )

        relevant_ids = set(example.relevant_chunk_ids)

        retrieved_ids = list(retrieved_ids)

        query_metrics = {
            "query": example.query,
            "retrieved_ids": retrieved_ids,
            "relevant_ids": sorted(relevant_ids),
            "mrr": reciprocal_rank(
                retrieved_ids,
                relevant_ids,
            ),
            "metrics": {},
        }

        for k in k_values:
            query_metrics["metrics"][k] = {
                "precision": precision_at_k(
                    retrieved_ids,
                    relevant_ids,
                    k,
                ),
                "recall": recall_at_k(
                    retrieved_ids,
                    relevant_ids,
                    k,
                ),
                "hit_rate": hit_rate_at_k(
                    retrieved_ids,
                    relevant_ids,
                    k,
                ),
                "ndcg": ndcg_at_k(
                    retrieved_ids,
                    relevant_ids,
                    k,
                ),
            }

        query_results.append(query_metrics)

    summary = {
        "queries_evaluated": len(query_results),
        "metrics": {},
        "query_results": query_results,
    }

    # Macro-average: calculate each query's score,
    # then average across all queries.
    for k in k_values:
        summary["metrics"][k] = {
            metric_name: sum(
                result["metrics"][k][metric_name]
                for result in query_results
            ) / len(query_results)
            for metric_name in (
                "precision",
                "recall",
                "hit_rate",
                "ndcg",
            )
        }

    summary["mrr"] = sum(
        result["mrr"]
        for result in query_results
    ) / len(query_results)

    return summary
