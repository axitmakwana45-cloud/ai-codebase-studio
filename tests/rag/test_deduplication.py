
from app.services.rag.deduplication import (
    content_fingerprint,
    deduplicate_by_content,
)


def test_python_functions_with_different_signatures_are_duplicates():

    source_1 = """
    def is_authenticated(request: Request, db: Session):
        user = db.query(User).first()
        return user is not None
    """

    source_2 = """
    def is_authenticated(
        request: Request,
        db: Session = Depends(get_db),
    ):
        user = db.query(User).first()
        return user is not None
    """

    assert (
        content_fingerprint(source_1)
        == content_fingerprint(source_2)
    )

    results = [
        {
            "id": "source_1",
            "content": source_1,
        },
        {
            "id": "source_2",
            "content": source_2,
        },
    ]

    result = deduplicate_by_content(
        results,
        get_content=lambda item: item["content"],
    )

    assert len(result.results) == 1

    assert result.duplicates_removed == 1

    assert result.results[0]["id"] == "source_1"
