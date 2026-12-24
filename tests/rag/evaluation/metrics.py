
from collections.abc import Sequence
from math import log2


def _validate_inputs(
    retrieved_ids: Sequence[str],
    relevant_ids: set[str],
    k: int,
) -> None:
    if not isinstance(k, int) or isinstance(k, bool) or k < 1:
        raise ValueError("k must be a positive integer")

    if not isinstance(retrieved_ids, (list, tuple)):
        raise ValueError("retrieved_ids must be a list or tuple")

    if not isinstance(relevant_ids, set):
        raise ValueError("relevant_ids must be a set")

    if not relevant_ids:
        raise ValueError("relevant_ids must not be empty")


def precision_at_k(
    retrieved_ids: Sequence[str],
    relevant_ids: set[str],
    k: int,
) -> float:
    """
    Fraction of the top-k retrieved results that are relevant.

    Uses k as denominator, even if fewer than k results are returned.
    """
    _validate_inputs(retrieved_ids, relevant_ids, k)

    top_k = list(retrieved_ids[:k])

    relevant_count = sum(
        1 for chunk_id in top_k
        if chunk_id in relevant_ids
    )

    return relevant_count / k


def recall_at_k(
    retrieved_ids: Sequence[str],
    relevant_ids: set[str],
    k: int,
) -> float:
    """
    Fraction of all relevant chunks found in the top-k results.
    """
    _validate_inputs(retrieved_ids, relevant_ids, k)

    top_k = set(retrieved_ids[:k])

    found = top_k.intersection(relevant_ids)

    return len(found) / len(relevant_ids)


def hit_rate_at_k(
    retrieved_ids: Sequence[str],
    relevant_ids: set[str],
    k: int,
) -> float:
    """
    Returns 1.0 if at least one relevant chunk appears in top-k.
    Otherwise returns 0.0.
    """
    _validate_inputs(retrieved_ids, relevant_ids, k)

    top_k = retrieved_ids[:k]

    return float(
        any(chunk_id in relevant_ids for chunk_id in top_k)
    )


def reciprocal_rank(
    retrieved_ids: Sequence[str],
    relevant_ids: set[str],
) -> float:
    """
    Reciprocal rank of the first relevant result.

    First relevant result at rank 1 -> 1.0
    First relevant result at rank 2 -> 0.5
    No relevant result -> 0.0
    """
    if not relevant_ids:
        raise ValueError("relevant_ids must not be empty")

    for rank, chunk_id in enumerate(retrieved_ids, start=1):
        if chunk_id in relevant_ids:
            return 1.0 / rank

    return 0.0


def ndcg_at_k(
    retrieved_ids: Sequence[str],
    relevant_ids: set[str],
    k: int,
) -> float:
    """
    Normalized Discounted Cumulative Gain.

    Uses binary relevance:
        relevant chunk = 1
        irrelevant chunk = 0
    """
    _validate_inputs(retrieved_ids, relevant_ids, k)

    top_k = retrieved_ids[:k]

    dcg = sum(
        1.0 / log2(rank + 1)
        for rank, chunk_id in enumerate(top_k, start=1)
        if chunk_id in relevant_ids
    )

    ideal_relevant_count = min(len(relevant_ids), k)

    ideal_dcg = sum(
        1.0 / log2(rank + 1)
        for rank in range(1, ideal_relevant_count + 1)
    )

    if ideal_dcg == 0:
        return 0.0

    return dcg / ideal_dcg
