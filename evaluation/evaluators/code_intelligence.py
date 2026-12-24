from __future__ import annotations

import time

from app.services.code_intelligence.metrics import calculate_file_metrics
from app.services.code_intelligence.parser import parse_source
from app.services.code_intelligence.symbol_extractor import extract_symbols

from evaluation.evaluators import BaseEvaluator
from evaluation.metrics import set_metrics
from evaluation.schemas import (
    EvaluationCase,
    EvaluationCaseResult,
    EvaluationStatus,
    MetricResult,
)


class CodeIntelligenceEvaluator(BaseEvaluator):
    async def evaluate_case(
        self,
        case: EvaluationCase,
    ) -> EvaluationCaseResult:
        started = time.perf_counter()
        try:
            source = case.input_data["source"]
            language = case.input_data["language"]
            path = case.input_data["path"]
            parsed = parse_source(source, language)
            extraction = extract_symbols(parsed, path)
            file_metrics = calculate_file_metrics(parsed, extraction, path)

            predicted_functions = {
                symbol.name
                for symbol in extraction.symbols
                if symbol.kind in {"function", "method"}
            }
            predicted_classes = {
                symbol.name
                for symbol in extraction.symbols
                if symbol.kind in {"class", "interface"}
            }
            predicted_imports = {item.statement for item in extraction.imports}
            expected = case.expected_output

            function_metrics = set_metrics(
                predicted_functions,
                expected.get("functions", []),
            )
            class_metrics = set_metrics(
                predicted_classes,
                expected.get("classes", []),
            )
            import_metrics = set_metrics(
                predicted_imports,
                expected.get("imports", []),
            )
            actual_complexity = (
                file_metrics.functions[0].cyclomatic_complexity
                if file_metrics.functions
                else 1
            )
            complexity_agreement = (
                1.0
                if actual_complexity == expected.get("cyclomatic_complexity")
                else 0.0
            )

            metrics = [
                MetricResult(
                    name="function_f1",
                    value=function_metrics["f1"],
                    target=0.90,
                ),
                MetricResult(
                    name="class_f1",
                    value=class_metrics["f1"],
                    target=0.90,
                ),
                MetricResult(
                    name="import_f1",
                    value=import_metrics["f1"],
                    target=0.90,
                ),
                MetricResult(
                    name="complexity_agreement",
                    value=complexity_agreement,
                    target=1.0,
                ),
                MetricResult(
                    name="parsing_success",
                    value=0.0 if parsed.has_errors else 1.0,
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
                actual_output={
                    "functions": sorted(predicted_functions),
                    "classes": sorted(predicted_classes),
                    "imports": sorted(predicted_imports),
                    "cyclomatic_complexity": actual_complexity,
                    "has_syntax_errors": parsed.has_errors,
                },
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
