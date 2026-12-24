from __future__ import annotations

import inspect
import time
from collections.abc import Awaitable, Callable, Sequence

from tests.rag.evaluation.metrics import (
    hit_rate_at_k,
    ndcg_at_k,
    precision_at_k,
    recall_at_k,
    reciprocal_rank,
)

from evaluation.evaluators import BaseEvaluator
from evaluation.schemas import (
    EvaluationCase,
    EvaluationCaseResult,
    EvaluationStatus,
    MetricResult,
)


Retriever = Callable[
    [str],
    Sequence[str] | Awaitable[Sequence[str]],
]


class RAGEvaluator(BaseEvaluator):
    def __init__(
        self,
        retriever: Retriever,
        k_values: tuple[int, ...] = (1, 3, 5, 10),
    ) -> None:
        self.retriever = retriever
        self.k_values = k_values

    async def evaluate_case(
        self,
        case: EvaluationCase,
    ) -> EvaluationCaseResult:
        started = time.perf_counter()
        try:
            result = self.retriever(case.input_data["query"])
            if inspect.isawaitable(result):
                result = await result
            retrieved = [str(item) for item in result]
            relevant = set(case.expected_output["relevant_chunk_ids"])
            metrics = [
                MetricResult(
                    name="mrr",
                    value=reciprocal_rank(retrieved, relevant),
                    target=0.80,
                )
            ]
            for k in self.k_values:
                metrics.extend([
                    MetricResult(
                        name=f"precision_at_{k}",
                        value=precision_at_k(retrieved, relevant, k),
                        target=0.10,
                    ),
                    MetricResult(
                        name=f"recall_at_{k}",
                        value=recall_at_k(retrieved, relevant, k),
                        target=0.50 if k == 1 else 0.80,
                    ),
                    MetricResult(
                        name=f"hit_rate_at_{k}",
                        value=hit_rate_at_k(retrieved, relevant, k),
                        target=0.90,
                    ),
                    MetricResult(
                        name=f"ndcg_at_{k}",
                        value=ndcg_at_k(retrieved, relevant, k),
                        target=0.80,
                    ),
                ])
            passed = all(
                metric.target_met is not False
                for metric in metrics
            )
            return EvaluationCaseResult(
                case_id=case.case_id,
                category=case.category,
                status=(
                    EvaluationStatus.PASSED
                    if passed
                    else EvaluationStatus.FAILED
                ),
                actual_output={"retrieved_ids": retrieved},
                metrics=metrics,
                duration_ms=(time.perf_counter() - started) * 1000,
            )
        except Exception as exc:
            return EvaluationCaseResult(
                case_id=case.case_id,
                category=case.category,
                status=EvaluationStatus.ERROR,
                duration_ms=(time.perf_counter() - started) * 1000,
                error_type=type(exc).__name__,
                error_message=str(exc),
            )
