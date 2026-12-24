from __future__ import annotations

from collections.abc import Iterable, Sequence
from math import log2
from statistics import mean


def set_metrics(
    predicted: Iterable[str],
    expected: Iterable[str],
) -> dict[str, float]:
    predicted_set = set(predicted)
    expected_set = set(expected)
    if not predicted_set and not expected_set:
        return {
            "precision": 1.0,
            "recall": 1.0,
            "f1": 1.0,
            "true_positives": 0.0,
            "false_positives": 0.0,
            "false_negatives": 0.0,
        }
    true_positives = len(predicted_set & expected_set)
    precision = true_positives / len(predicted_set) if predicted_set else 0.0
    recall = true_positives / len(expected_set) if expected_set else 0.0
    f1 = (
        2 * precision * recall / (precision + recall)
        if precision + recall
        else 0.0
    )
    return {
        "precision": precision,
        "recall": recall,
        "f1": f1,
        "true_positives": float(true_positives),
        "false_positives": float(len(predicted_set - expected_set)),
        "false_negatives": float(len(expected_set - predicted_set)),
    }


def precision_recall_f1(
    predicted: Iterable[str],
    expected: Iterable[str],
) -> tuple[float, float, float]:
    values = set_metrics(predicted, expected)
    return values["precision"], values["recall"], values["f1"]


def precision_at_k(
    retrieved: Sequence[str],
    relevant: set[str],
    k: int,
) -> float:
    if k < 1:
        raise ValueError("k must be positive")
    top_k = retrieved[:k]
    if not top_k:
        return 0.0
    return sum(item in relevant for item in top_k) / len(top_k)


def recall_at_k(
    retrieved: Sequence[str],
    relevant: set[str],
    k: int,
) -> float:
    if k < 1:
        raise ValueError("k must be positive")
    if not relevant:
        return 0.0
    found = set(retrieved[:k]) & relevant
    return len(found) / len(relevant)


def hit_rate_at_k(
    retrieved: Sequence[str],
    relevant: set[str],
    k: int,
) -> float:
    return float(bool(set(retrieved[:k]) & relevant))


def reciprocal_rank(
    retrieved: Sequence[str],
    relevant: set[str],
) -> float:
    for rank, item in enumerate(retrieved, start=1):
        if item in relevant:
            return 1.0 / rank
    return 0.0


def ndcg_at_k(
    retrieved: Sequence[str],
    relevant: set[str],
    k: int,
) -> float:
    if k < 1:
        raise ValueError("k must be positive")
    dcg = sum(
        1.0 / log2(rank + 1)
        for rank, item in enumerate(retrieved[:k], start=1)
        if item in relevant
    )
    ideal_count = min(len(relevant), k)
    ideal_dcg = sum(
        1.0 / log2(rank + 1)
        for rank in range(1, ideal_count + 1)
    )
    return dcg / ideal_dcg if ideal_dcg else 0.0


def percentage(values: Iterable[bool]) -> float:
    items = list(values)
    return mean(1.0 if item else 0.0 for item in items) if items else 0.0


def pass_at_k(successes: Sequence[bool], k: int) -> float:
    if k < 1:
        raise ValueError("k must be positive")
    if not successes:
        return 0.0
    return float(any(successes[:k]))


def percentile(values: Sequence[float], percentile_value: float) -> float:
    if not values:
        return 0.0
    if not 0 <= percentile_value <= 100:
        raise ValueError("percentile must be between 0 and 100")
    ordered = sorted(values)
    position = (len(ordered) - 1) * percentile_value / 100.0
    lower = int(position)
    upper = min(lower + 1, len(ordered) - 1)
    fraction = position - lower
    return ordered[lower] * (1 - fraction) + ordered[upper] * fraction


__all__ = [
    "set_metrics",
    "precision_recall_f1",
    "precision_at_k",
    "recall_at_k",
    "hit_rate_at_k",
    "reciprocal_rank",
    "ndcg_at_k",
    "percentage",
    "pass_at_k",
    "percentile",
]