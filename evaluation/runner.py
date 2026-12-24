from __future__ import annotations

import hashlib
import json
import platform
import socket
import subprocess
import sys
from pathlib import Path
from typing import Any, Sequence
from uuid import uuid4

from evaluation.evaluators import BaseEvaluator
from evaluation.reporting import write_csv, write_json
from evaluation.schemas import (
    BenchmarkDataset,
    EvaluationCaseResult,
    EvaluationRunMetadata,
)


def dataset_sha256(dataset: BenchmarkDataset) -> str:
    encoded = dataset.model_dump_json(
        exclude={"description"},
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def application_commit_sha() -> str | None:
    try:
        output = subprocess.check_output(
            ["git", "rev-parse", "HEAD"],
            stderr=subprocess.DEVNULL,
            text=True,
        ).strip()
        if len(output) == 40:
            return output
    except Exception:
        return None
    return None


def environment_metadata(extra: dict[str, Any] | None = None) -> dict[str, Any]:
    values = {
        "python": sys.version.split()[0],
        "platform": platform.platform(),
        "hostname": socket.gethostname(),
        "cpu_count": __import__("os").cpu_count(),
    }
    if extra:
        values.update(extra)
    return values


class EvaluationRunner:
    def __init__(
        self,
        *,
        output_directory: str | Path = "evaluation_results",
    ) -> None:
        self.output_directory = Path(output_directory)

    async def run(
        self,
        *,
        dataset: BenchmarkDataset,
        evaluator: BaseEvaluator,
        approach: str,
        configuration: dict[str, Any] | None = None,
        llm_provider: str | None = None,
        llm_model: str | None = None,
        environment: dict[str, Any] | None = None,
    ) -> tuple[EvaluationRunMetadata, list[EvaluationCaseResult]]:
        metadata = EvaluationRunMetadata(
            run_id=uuid4(),
            evaluation_version="1.0",
            dataset_name=dataset.name,
            dataset_version=dataset.version,
            dataset_sha256=dataset_sha256(dataset),
            category=dataset.category,
            approach=approach,
            application_commit_sha=application_commit_sha(),
            llm_provider=llm_provider,
            llm_model=llm_model,
            configuration=configuration or {},
            environment=environment_metadata(environment),
        )
        results = await evaluator.evaluate_all(dataset.cases)
        self.write_results(metadata, results)
        return metadata, results

    def write_results(
        self,
        metadata: EvaluationRunMetadata,
        results: Sequence[EvaluationCaseResult],
    ) -> tuple[Path, Path, Path]:
        run_directory = (
            self.output_directory
            / "raw"
            / str(metadata.run_id)
        )
        payload = {
            "metadata": metadata.model_dump(mode="json"),
            "results": [
                result.model_dump(mode="json")
                for result in results
            ],
        }
        json_path = write_json(run_directory / "results.json", payload)
        csv_rows = []
        for result in results:
            row = {
                "run_id": str(metadata.run_id),
                "case_id": result.case_id,
                "category": result.category.value,
                "status": result.status.value,
                "duration_ms": result.duration_ms,
                "error_type": result.error_type or "",
                "error_message": result.error_message or "",
            }
            for metric in result.metrics:
                row[f"metric.{metric.name}"] = metric.value
                row[f"target_met.{metric.name}"] = (
                    "" if metric.target_met is None else metric.target_met
                )
            csv_rows.append(row)
        csv_path = write_csv(run_directory / "results.csv", csv_rows)
        summary_path = write_json(
            run_directory / "summary.json",
            summarize_results(metadata, results),
        )
        return json_path, csv_path, summary_path


def summarize_results(
    metadata: EvaluationRunMetadata,
    results: Sequence[EvaluationCaseResult],
) -> dict[str, Any]:
    metric_values: dict[str, list[float]] = {}
    target_status: dict[str, list[bool]] = {}
    for result in results:
        for metric in result.metrics:
            metric_values.setdefault(metric.name, []).append(metric.value)
            if metric.target_met is not None:
                target_status.setdefault(metric.name, []).append(
                    metric.target_met
                )
    metric_summary = {}
    for name, values in metric_values.items():
        metric_summary[name] = {
            "mean": sum(values) / len(values),
            "count": len(values),
        }
    return {
        "run_id": str(metadata.run_id),
        "dataset_name": metadata.dataset_name,
        "dataset_version": metadata.dataset_version,
        "category": metadata.category.value,
        "approach": metadata.approach,
        "cases": len(results),
        "passed": sum(result.status.value == "passed" for result in results),
        "failed": sum(result.status.value == "failed" for result in results),
        "errors": sum(result.status.value == "error" for result in results),
        "metrics": metric_summary,
        "targets": {
            name: {
                "met": sum(status),
                "total": len(status),
                "pass_rate": sum(status) / len(status),
            }
            for name, status in target_status.items()
        },
    }
