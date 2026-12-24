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


class AgentExecutionEvaluator(BaseEvaluator):
    def __init__(
        self,
        executor: Callable[
            [dict[str, Any]],
            dict[str, Any] | Awaitable[dict[str, Any]],
        ],
    ) -> None:
        self.executor = executor

    async def evaluate_case(
        self,
        case: EvaluationCase,
    ) -> EvaluationCaseResult:
        started = time.perf_counter()
        try:
            result = self.executor(case.input_data)
            if inspect.isawaitable(result):
                result = await result
            metrics = [
                MetricResult(
                    name="task_success",
                    value=float(result.get("task_success", False)),
                    target=0.90,
                ),
                MetricResult(
                    name="tool_success",
                    value=float(result.get("tool_success", False)),
                    target=0.95,
                ),
                MetricResult(
                    name="failure_diagnosis_accuracy",
                    value=float(result.get("diagnosis_correct", False)),
                    target=0.85,
                ),
                MetricResult(
                    name="workflow_completion",
                    value=float(result.get("workflow_complete", False)),
                    target=0.95,
                ),
                MetricResult(
                    name="approval_compliance",
                    value=float(result.get("approval_compliant", False)),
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
                metadata={
                    "execution_steps": result.get("execution_steps"),
                    "attempts": result.get("attempts"),
                },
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
