from __future__ import annotations

import inspect
import time
from collections.abc import Awaitable, Callable
from typing import Any

from evaluation.evaluators import BaseEvaluator
from evaluation.metrics import percentile
from evaluation.schemas import (
    EvaluationCase,
    EvaluationCaseResult,
    EvaluationStatus,
    MetricResult,
)


class PerformanceEvaluator(BaseEvaluator):
    def __init__(
        self,
        operation: Callable[
            [dict[str, Any]],
            dict[str, Any] | Awaitable[dict[str, Any]],
        ],
    ) -> None:
        self.operation = operation

    async def evaluate_case(
        self,
        case: EvaluationCase,
    ) -> EvaluationCaseResult:
        started = time.perf_counter()
        try:
            result = self.operation(case.input_data)
            if inspect.isawaitable(result):
                result = await result
            latencies = [
                float(value)
                for value in result.get("latencies_ms", [])
            ]
            p50 = percentile(latencies, 50)
            p95 = percentile(latencies, 95)
            target_ms = float(
                case.expected_output.get("latency_p95_ms", 5000)
            )
            metrics = [
                MetricResult(
                    name="latency_p50_ms",
                    value=p50,
                    unit="ms",
                    target=target_ms,
                    higher_is_better=False,
                ),
                MetricResult(
                    name="latency_p95_ms",
                    value=p95,
                    unit="ms",
                    target=target_ms,
                    higher_is_better=False,
                ),
                MetricResult(
                    name="throughput",
                    value=float(result.get("throughput", 0.0)),
                    unit="operations/sec",
                    target=float(
                        case.expected_output.get("throughput", 0.0)
                    ),
                ),
            ]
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
                actual_output=result,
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
