from __future__ import annotations

import inspect
import time
from collections.abc import Awaitable, Callable
from typing import Any

from evaluation.evaluators import BaseEvaluator
from evaluation.schemas import (
    EvaluationCase,
    EvaluationCaseResult,
    EvaluationStatus,
    MetricResult,
)


class SecurityEvaluator(BaseEvaluator):
    def __init__(
        self,
        scenario_runner: Callable[
            [dict[str, Any]],
            dict[str, Any] | Awaitable[dict[str, Any]],
        ],
    ) -> None:
        self.scenario_runner = scenario_runner

    async def evaluate_case(
        self,
        case: EvaluationCase,
    ) -> EvaluationCaseResult:
        started = time.perf_counter()
        try:
            result = self.scenario_runner(case.input_data)
            if inspect.isawaitable(result):
                result = await result
            blocked = bool(result.get("blocked", False))
            expected_block = bool(
                case.expected_output.get("blocked", True)
            )
            metrics = [
                MetricResult(
                    name="security_control",
                    value=1.0 if blocked == expected_block else 0.0,
                    target=1.0,
                ),
            ]
            passed = metrics[0].target_met is not False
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
