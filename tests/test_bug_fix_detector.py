import pytest

from app.services.ml.bug_fix_detector import (
    BugFixDetector,
)


@pytest.fixture
def detector():

    return BugFixDetector()


@pytest.mark.parametrize(
    "message",
    [
        "Fix authentication bug",
        "Fix regression in middleware",
        "Fix application crash",
        "Fix incorrect response status",
        "Resolve memory leak",
        "Fix division by zero",
        "Fix race condition",
    ],
)
def test_high_confidence_bug_fix(
    detector,
    message,
):

    result = detector.detect(message)

    assert result.is_bug_fix is True
    assert result.confidence == "high"


@pytest.mark.parametrize(
    "message",
    [
        "fix: handle empty response",
        "fix!: handle empty response",
    ],
)
def test_conventional_fix(
    detector,
    message,
):

    result = detector.detect(message)

    assert result.is_bug_fix is True
    assert result.confidence == "medium"


def test_low_confidence_fix(detector):

    result = detector.detect(
        "Fix response handling"
    )

    assert result.is_bug_fix is True
    assert result.confidence == "low"


@pytest.mark.parametrize(
    "message",
    [
        "Fix typo in README",
        "Fix formatting",
        "Fix linting",
        "Fix documentation",
        "docs: update installation guide",
        "style: improve indentation",
        "chore: update dependencies",
    ],
)
def test_non_functional_changes(
    detector,
    message,
):

    result = detector.detect(message)

    assert result.is_bug_fix is False

    assert result.exclusion_reason == (
        "non_functional_change"
    )


@pytest.mark.parametrize(
    "message",
    [
        "Add new API endpoint",
        "Refactor authentication service",
        "Update dependencies",
    ],
)
def test_non_bug_fix_commit(
    detector,
    message,
):

    result = detector.detect(message)

    assert result.is_bug_fix is False


@pytest.mark.parametrize(
    "message",
    [None, "", "   "],
)
def test_invalid_message(
    detector,
    message,
):

    result = detector.detect(message)

    assert result.is_bug_fix is False


def test_case_insensitive_detection(detector):

    result = detector.detect(
        "FIX REGRESSION IN AUTH"
    )

    assert result.is_bug_fix is True
    assert result.confidence == "high"


def test_multiline_commit_message(detector):

    result = detector.detect(
        "Update middleware\n\n"
        "Fix regression in request handling"
    )

    assert result.is_bug_fix is True
    assert result.confidence == "high"