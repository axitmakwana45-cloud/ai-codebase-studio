from __future__ import annotations

import inspect
import time
from collections.abc import Awaitable, Callable
from typing import Any

from evaluation.evaluators import BaseEvaluator
from evaluation.metrics import set_metrics
from evaluation.schemas import (
    EvaluationCase,
    EvaluationCaseResult,
    EvaluationStatus,
    MetricResult,
)


class AgentPlanningEvaluator(BaseEvaluator):
    def __init__(
        self,
        planner: Callable[
            [dict[str, Any]],
            dict[str, Any] | Awaitable[dict[str, Any]],
        ],
    ) -> None:
        self.planner = planner

    async def evaluate_case(
        self,
        case: EvaluationCase,
    ) -> EvaluationCaseResult:
        started = time.perf_counter()
        try:
            result = self.planner(case.input_data)
            if inspect.isawaitable(result):
                result = await result
            expected = case.expected_output
            file_metrics = set_metrics(
                result.get("files", []),
                expected.get("files", []),
            )
            tool_metrics = set_metrics(
                result.get("tools", []),
                expected.get("tools", []),
            )
            metrics = [
                MetricResult(
                    name="plan_validity",
                    value=float(result.get("valid", False)),
                    target=0.95,
                ),
                MetricResult(
                    name="dependency_correctness",
                    value=float(result.get("dependencies_valid", False)),
                    target=0.90,
                ),
                MetricResult(
                    name="file_identification_f1",
                    value=file_metrics["f1"],
                    target=0.80,
                ),
                MetricResult(
                    name="task_coverage",
                    value=float(result.get("task_coverage", 0.0)),
                    target=0.90,
                ),
                MetricResult(
                    name="tool_selection_accuracy",
                    value=tool_metrics["f1"],
                    target=0.90,
                ),
                MetricResult(
                    name="redundancy_free",
                    value=float(result.get("redundancy_free", False)),
                    target=1.0,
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
