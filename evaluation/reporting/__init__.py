from __future__ import annotations

import csv
import json
from pathlib import Path
from typing import Iterable

from pydantic import BaseModel


def model_dump_json(model: BaseModel) -> dict:
    return model.model_dump(mode="json")


def write_json(path: str | Path, payload: object) -> Path:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(payload, BaseModel):
        payload = payload.model_dump(mode="json")
    target.write_text(
        json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=False),
        encoding="utf-8",
    )
    return target


def write_csv(
    path: str | Path,
    rows: Iterable[dict],
    *,
    fieldnames: list[str] | None = None,
) -> Path:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    materialized = list(rows)
    if fieldnames is None:
        fieldnames = sorted(
            {
                key
                for row in materialized
                for key in row
            }
        )
    with target.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(materialized)
    return target


def write_markdown_report(
    path: str | Path,
    *,
    title: str,
    summaries: Iterable[dict],
) -> Path:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    lines = [
        f"# {title}",
        "",
        "## Summary",
        "",
        "| Dataset | Category | Approach | Cases | Passed | Failed | Errors |",
        "|---|---|---|---:|---:|---:|---:|",
    ]
    materialized = list(summaries)
    for summary in materialized:
        lines.append(
            "| {dataset_name} | {category} | {approach} | {cases} | "
            "{passed} | {failed} | {errors} |".format(**summary)
        )
    lines.extend(["", "## Metric Details", ""])
    for summary in materialized:
        lines.append(
            f"### {summary['dataset_name']} - {summary['approach']}"
        )
        lines.append("")
        lines.append("| Metric | Mean | Count |")
        lines.append("|---|---:|---:|")
        for name, values in summary.get("metrics", {}).items():
            lines.append(
                f"| {name} | {values['mean']:.6f} | {values['count']} |"
            )
        lines.append("")
    target.write_text("\n".join(lines), encoding="utf-8")
    return target


__all__ = [
    "model_dump_json",
    "write_json",
    "write_csv",
    "write_markdown_report",
]