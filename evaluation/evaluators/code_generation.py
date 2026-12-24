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


class CodeGenerationEvaluator(BaseEvaluator):
    def __init__(
        self,
        generator: Callable[
            [dict[str, Any]],
            dict[str, Any] | Awaitable[dict[str, Any]],
        ],
    ) -> None:
        self.generator = generator

    async def evaluate_case(
        self,
        case: EvaluationCase,
    ) -> EvaluationCaseResult:
        started = time.perf_counter()
        try:
            result = self.generator(case.input_data)
            if inspect.isawaitable(result):
                result = await result
            metrics = [
                MetricResult(
                    name="patch_validity",
                    value=float(result.get("patch_valid", False)),
                    target=1.0,
                ),
                MetricResult(
                    name="patch_application",
                    value=float(result.get("patch_applied", False)),
                    target=1.0,
                ),
                MetricResult(
                    name="compilation_success",
                    value=float(result.get("compiles", False)),
                    target=1.0,
                ),
                MetricResult(
                    name="functional_correctness",
                    value=float(result.get("tests_pass", False)),
                    target=1.0,
                ),
                MetricResult(
                    name="pass_at_1",
                    value=float(result.get("attempt_1_success", False)),
                    target=1.0,
                ),
                MetricResult(
                    name="task_resolution",
                    value=float(result.get("resolved", False)),
                    target=1.0,
                ),
                MetricResult(
                    name="regression_free",
                    value=float(not result.get("regression", False)),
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
