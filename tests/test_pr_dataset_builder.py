from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from app.services.ml.defect_labeler import (
    DefectLabelResult,
)

from app.services.ml.dataset_builder import (
    PRDatasetBuilder,
)

@pytest.fixture
def samples():

    return [
        SimpleNamespace(
            repository_full_name="example/project",
            defect_label=None,
            is_excluded=False,
            exclusion_reason=None,
            labeled_at=None,
            label_evidence={},
        )
        for _ in range(3)
    ]

@pytest.fixture
def db(samples):

    db = MagicMock()

    db.scalars.return_value = iter(samples)

    return db

@pytest.fixture
def builder():

    labeler = MagicMock()

    labeler.mode = "strict"

    labeler.label.side_effect = [

        DefectLabelResult(
            defect_label=1,
            is_excluded=False,
            exclusion_reason=None,
            label_source="explicit_defect_attribution",
            confidence="heuristic",
            evidence={},
        ),

        DefectLabelResult(
            defect_label=0,
            is_excluded=False,
            exclusion_reason=None,
            label_source="no_observed_defect",
            confidence="coverage_based",
            evidence={},
        ),

        DefectLabelResult(
            defect_label=None,
            is_excluded=True,
            exclusion_reason="ambiguous_defect_evidence",
            label_source="ambiguous_attribution",
            confidence="unknown",
            evidence={},
        ),
    ]

    return PRDatasetBuilder(
        labeler=labeler
    )

def test_dataset_statistics(builder, db):

    report = builder.prepare_dataset(
        db,
        dry_run=True,
    )

    assert report["total_samples"] == 3
    assert report["usable_samples"] == 2
    assert report["positive_samples"] == 1
    assert report["negative_samples"] == 1
    assert report["excluded_samples"] == 1
    assert report["positive_rate_percent"] == 50.0
    assert report["has_both_classes"] is True

def test_dry_run_preserves_samples(
    builder,
    db,
    samples,
):

    builder.prepare_dataset(
        db,
        dry_run=True,
    )

    assert all(
        sample.defect_label is None
        for sample in samples
    )

    assert all(
        sample.is_excluded is False
        for sample in samples
    )

def test_apply_labels(
    builder,
    db,
    samples,
):

    builder.prepare_dataset(
        db,
        dry_run=False,
    )

    assert samples[0].defect_label == 1
    assert samples[1].defect_label == 0
    assert samples[2].defect_label is None

    assert samples[2].is_excluded is True

def test_labeled_timestamp(
    builder,
    db,
    samples,
):

    builder.prepare_dataset(
        db,
        dry_run=False,
    )

    assert samples[0].labeled_at is not None
    assert samples[1].labeled_at is not None
    assert samples[2].labeled_at is None

def test_label_metadata(
    builder,
    db,
    samples,
):

    builder.prepare_dataset(
        db,
        dry_run=False,
    )

    assert samples[0].label_evidence[
        "label_source"
    ] == "explicit_defect_attribution"

    assert samples[0].label_evidence[
        "confidence"
    ] == "heuristic"

def test_empty_dataset(builder, db):

    db.scalars.return_value = iter([])

    report = builder.prepare_dataset(
        db,
        dry_run=True,
    )

    assert report["total_samples"] == 0
    assert report["usable_samples"] == 0
    assert report["has_both_classes"] is False