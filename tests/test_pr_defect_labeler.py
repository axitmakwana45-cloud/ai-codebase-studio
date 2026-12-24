from unittest.mock import MagicMock

import pytest

from app.services.ml.dataset_cleaner import (
    DatasetValidationResult,
)

from app.services.ml.evidence_validator import (
    EvidenceValidationResult,
)

from app.services.ml.defect_labeler import (
    PRDefectLabeler,
)

@pytest.fixture
def sample():

    sample = MagicMock()

    sample.label_evidence = {
        "candidates": [],
        "coverage_verified": False,
    }

    return sample

@pytest.fixture
def cleaner():

    cleaner = MagicMock()

    cleaner.validate.return_value = (
        DatasetValidationResult(
            is_valid=True,
        )
    )

    return cleaner

@pytest.fixture
def validator():

    validator = MagicMock()

    validator.validate.return_value = (
        EvidenceValidationResult()
    )

    return validator

@pytest.fixture
def labeler(cleaner, validator):

    return PRDefectLabeler(
        cleaner=cleaner,
        evidence_validator=validator,
    )

def test_positive_label(
    labeler,
    validator,
    sample,
):

    validator.validate.return_value = (
        EvidenceValidationResult(
            strong_candidates=(
                {"number": 125},
            ),
        )
    )

    result = labeler.label(sample)

    assert result.defect_label == 1
    assert result.is_excluded is False

def test_verified_negative_label(
    labeler,
    validator,
    sample,
):

    validator.validate.return_value = (
        EvidenceValidationResult(
            coverage_verified=True,
        )
    )

    result = labeler.label(sample)

    assert result.defect_label == 0
    assert result.is_excluded is False

def test_unverified_negative_excluded(
    labeler,
    sample,
):

    result = labeler.label(sample)

    assert result.defect_label is None
    assert result.is_excluded is True

    assert result.exclusion_reason == (
        "unverified_evidence_coverage"
    )

def test_weak_negative_label(
    cleaner,
    validator,
    sample,
):

    labeler = PRDefectLabeler(
        cleaner=cleaner,
        evidence_validator=validator,
        mode="weak",
    )

    result = labeler.label(sample)

    assert result.defect_label == 0
    assert result.confidence == "low"
    assert result.is_excluded is False

def test_ambiguous_evidence_excluded(
    labeler,
    validator,
    sample,
):

    validator.validate.return_value = (
        EvidenceValidationResult(
            weak_candidates=(
                {"number": 125},
            ),
        )
    )

    result = labeler.label(sample)

    assert result.defect_label is None
    assert result.is_excluded is True

    assert result.exclusion_reason == (
        "ambiguous_defect_evidence"
    )

def test_invalid_sample_excluded(
    labeler,
    cleaner,
    sample,
):

    cleaner.validate.return_value = (
        DatasetValidationResult(
            is_valid=False,
            errors=("incomplete_file_collection",),
        )
    )

    result = labeler.label(sample)

    assert result.defect_label is None
    assert result.is_excluded is True

    assert result.exclusion_reason == (
        "incomplete_file_collection"
    )

def test_rejected_evidence_excluded(
    labeler,
    validator,
    sample,
):

    validator.validate.return_value = (
        EvidenceValidationResult(
            rejected_candidates=(
                {"number": 125},
            ),
        )
    )

    result = labeler.label(sample)

    assert result.defect_label is None
    assert result.is_excluded is True

def test_invalid_labeling_mode():

    with pytest.raises(ValueError):

        PRDefectLabeler(mode="invalid")

def test_malformed_evidence_excluded(
    labeler,
    sample,
):

    sample.label_evidence = {
        "candidates": "invalid",
    }

    result = labeler.label(sample)

    assert result.defect_label is None
    assert result.is_excluded is True

def test_conflicting_evidence_excluded(
    labeler,
    validator,
    sample,
):

    validator.validate.return_value = (
        EvidenceValidationResult(
            strong_candidates=(
                {"number": 125},
            ),
            weak_candidates=(
                {"number": 126},
            ),
        )
    )

    result = labeler.label(sample)

    assert result.defect_label is None
    assert result.is_excluded is True