from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from uuid import uuid4

import pytest

from app.services.ml.defect_attribution import (
    PRDefectAttributionService,
)

from app.services.ml.szz_service import (
    SZZAnalysisResult,
    SZZAttribution,
)

@pytest.fixture
def service():

    return PRDefectAttributionService()

@pytest.fixture
def sample():

    merged_at = datetime.now(
        timezone.utc
    ) - timedelta(days=100)

    return SimpleNamespace(
        id=uuid4(),
        pr_number=100,
        head_commit_sha="a" * 40,
        merge_commit_sha="b" * 40,
        raw_data={
            "commits": [
                {"sha": "c" * 40}
            ]
        },
        merged_at=merged_at,
        observation_end_at=(
            merged_at + timedelta(days=90)
        ),
        label_evidence={
            "candidates": []
        },
    )

@pytest.fixture
def analysis():

    return SZZAnalysisResult(
        fix_commit_sha="d" * 40,
        attributions=(
            SZZAttribution(
                fix_commit_sha="d" * 40,
                inducing_commit_sha="c" * 40,
                file_path="app/main.py",
                line_number=10,
            ),
        ),
    )

def test_extract_sample_shas(service, sample):

    shas = service.extract_sample_shas(sample)

    assert shas == {
        "a" * 40,
        "b" * 40,
        "c" * 40,
    }

def test_build_commit_index(service, sample):

    index = service.build_commit_index(
        [sample]
    )

    assert index["c" * 40] == [sample]

def test_valid_observation(service, sample):

    assert service.is_valid_observation(
        sample,
        fix_committed_at=(
            sample.merged_at + timedelta(days=20)
        ),
    )

def test_fix_before_merge(service, sample):

    assert not service.is_valid_observation(
        sample,
        fix_committed_at=(
            sample.merged_at - timedelta(days=1)
        ),
    )

def test_fix_after_observation_window(
    service,
    sample,
):

    assert not service.is_valid_observation(
        sample,
        fix_committed_at=(
            sample.merged_at + timedelta(days=91)
        ),
    )

def test_attribute_fix(
    service,
    sample,
    analysis,
):

    result = service.attribute_fix(
        analysis=analysis,
        commit_index=service.build_commit_index(
            [sample]
        ),
        fix_committed_at=(
            sample.merged_at + timedelta(days=20)
        ),
        fix_confidence="high",
        fix_message="Fix regression",
    )

    assert sample.id in result

    evidence = result[sample.id][0]

    assert evidence["days_after_merge"] == 20

    assert evidence["fix_confidence"] == "high"

    assert evidence["review_status"] == "unverified"

def test_unmatched_commit(
    service,
    sample,
    analysis,
):

    result = service.attribute_fix(
        analysis=analysis,
        commit_index={},
        fix_committed_at=(
            sample.merged_at + timedelta(days=20)
        ),
        fix_confidence="high",
        fix_message="Fix regression",
    )

    assert result == {}

def test_ambiguous_mapping(
    service,
    sample,
    analysis,
):

    result = service.attribute_fix(
        analysis=analysis,
        commit_index={
            "c" * 40: [sample, sample]
        },
        fix_committed_at=(
            sample.merged_at + timedelta(days=20)
        ),
        fix_confidence="high",
        fix_message="Fix regression",
    )

    assert result == {}

def test_save_evidence(service, sample):

    evidence = {
        "fix_commit_sha": "d" * 40,
        "inducing_commit_sha": "c" * 40,
        "file_path": "app/main.py",
        "line_number": 10,
    }

    updated = service.save_attributions(
        [sample],
        evidence_by_sample={
            sample.id: [evidence, evidence]
        },
    )

    assert updated == 1

    assert len(
        sample.label_evidence["szz_candidates"]
    ) == 1

    assert sample.label_evidence["candidates"] == []

    assert (
        sample.label_evidence["szz_coverage_verified"]
        is False
    )