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


AnswerProvider = Callable[[str], dict[str, Any] | Awaitable[dict[str, Any]]]


class CodebaseQAEvaluator(BaseEvaluator):
    def __init__(self, answer_provider: AnswerProvider) -> None:
        self.answer_provider = answer_provider

    async def evaluate_case(
        self,
        case: EvaluationCase,
    ) -> EvaluationCaseResult:
        started = time.perf_counter()
        try:
            answer = self.answer_provider(case.input_data["question"])
            if inspect.isawaitable(answer):
                answer = await answer

            actual_sources = {
                str(source)
                for source in answer.get("sources", [])
            }
            expected_sources = {
                source.file_path
                for source in case.expected_sources
            }
            source_metrics = set_metrics(actual_sources, expected_sources)
            metrics = [
                MetricResult(
                    name="answer_correctness",
                    value=float(answer.get("correct", False)),
                    target=0.90,
                ),
                MetricResult(
                    name="faithfulness",
                    value=float(answer.get("faithful", False)),
                    target=0.90,
                ),
                MetricResult(
                    name="citation_precision",
                    value=source_metrics["precision"],
                    target=0.80,
                ),
                MetricResult(
                    name="citation_recall",
                    value=source_metrics["recall"],
                    target=0.80,
                ),
                MetricResult(
                    name="hallucination_free",
                    value=float(answer.get("hallucination_free", False)),
                    target=1.0,
                ),
                MetricResult(
                    name="abstention_accuracy",
                    value=float(answer.get("abstention_correct", True)),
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
                actual_output=answer,
                metrics=metrics,
                duration_ms=(time.perf_counter() - started) * 1000,
                input_tokens=answer.get("input_tokens"),
                output_tokens=answer.get("output_tokens"),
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
