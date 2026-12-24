from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from app.services.ml.evidence_validator import (
    PREvidenceValidator,
)

@pytest.fixture
def validator():

    return PREvidenceValidator()

@pytest.fixture
def sample():

    merged_at = datetime.now(timezone.utc) - timedelta(
        days=100
    )

    return SimpleNamespace(
        pr_number=100,
        merged_at=merged_at,
        observation_end_at=merged_at + timedelta(days=90),
        label_evidence={
            "candidates": [],
            "coverage_verified": False,
        },
    )

def build_candidate(
    sample,
    title,
    *,
    days=10,
    number=125,
):

    return {
        "number": number,
        "title": title,
        "body": "",
        "type": "issue",
        "created_at": (
            sample.merged_at + timedelta(days=days)
        ).isoformat(),
    }

@pytest.mark.parametrize(
    "title",
    [
        "Fix regression introduced by #100",
        "Bug introduced in #100",
        "Regression from #100",
        "#100 caused a crash",
        "Revert #100 because it causes a crash",
    ],
)
def test_strong_evidence(
    validator,
    sample,
    title,
):

    sample.label_evidence["candidates"] = [
        build_candidate(sample, title)
    ]

    result = validator.validate(sample)

    assert result.has_strong_evidence is True
    assert len(result.strong_candidates) == 1

def test_weak_reference(validator, sample):

    sample.label_evidence["candidates"] = [
        build_candidate(
            sample,
            "Fix bug related to #100",
        )
    ]

    result = validator.validate(sample)

    assert result.has_strong_evidence is False
    assert len(result.weak_candidates) == 1

def test_uncertain_attribution(validator, sample):

    sample.label_evidence["candidates"] = [
        build_candidate(
            sample,
            "Maybe regression introduced by #100",
        )
    ]

    result = validator.validate(sample)

    assert result.has_strong_evidence is False
    assert len(result.weak_candidates) == 1

def test_negated_attribution(validator, sample):

    sample.label_evidence["candidates"] = [
        build_candidate(
            sample,
            "Regression was not introduced by #100",
        )
    ]

    result = validator.validate(sample)

    assert result.has_strong_evidence is False

def test_evidence_before_merge(validator, sample):

    sample.label_evidence["candidates"] = [
        build_candidate(
            sample,
            "Regression introduced by #100",
            days=-5,
        )
    ]

    result = validator.validate(sample)

    assert len(result.rejected_candidates) == 1

def test_evidence_after_window(validator, sample):

    sample.label_evidence["candidates"] = [
        build_candidate(
            sample,
            "Regression introduced by #100",
            days=100,
        )
    ]

    result = validator.validate(sample)

    assert len(result.rejected_candidates) == 1

def test_missing_reference(validator, sample):

    sample.label_evidence["candidates"] = [
        build_candidate(
            sample,
            "Fix regression introduced by #200",
        )
    ]

    result = validator.validate(sample)

    assert len(result.rejected_candidates) == 1

def test_partial_pr_number_not_matched(
    validator,
    sample,
):

    sample.label_evidence["candidates"] = [
        build_candidate(
            sample,
            "Regression introduced by #1000",
        )
    ]

    result = validator.validate(sample)

    assert result.has_strong_evidence is False
    assert len(result.rejected_candidates) == 1

def test_no_evidence(validator, sample):

    result = validator.validate(sample)

    assert result.has_strong_evidence is False
    assert result.coverage_verified is False

def test_self_reference_rejected(validator, sample):

    sample.label_evidence["candidates"] = [
        build_candidate(
            sample,
            "Regression introduced by #100",
            number=100,
        )
    ]

    result = validator.validate(sample)

    assert len(result.rejected_candidates) == 1