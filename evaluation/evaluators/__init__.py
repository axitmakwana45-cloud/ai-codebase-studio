from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Sequence
from typing import Any

from evaluation.schemas import (
    EvaluationCase,
    EvaluationCaseResult,
    EvaluationStatus,
)


class BaseEvaluator(ABC):
    @abstractmethod
    async def evaluate_case(
        self,
        case: EvaluationCase,
    ) -> EvaluationCaseResult:
        raise NotImplementedError

    async def evaluate_all(
        self,
        cases: Sequence[EvaluationCase],
    ) -> list[EvaluationCaseResult]:
        results = []
        for case in cases:
            results.append(await self.evaluate_case(case))
        return results


__all__ = ["BaseEvaluator"]