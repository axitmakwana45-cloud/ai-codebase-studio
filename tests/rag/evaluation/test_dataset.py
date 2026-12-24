
from tests.rag.evaluation.dataset import (
    CODE_CHUNKS,
    EVALUATION_DATASET,
)


def test_dataset_is_not_empty():
    assert EVALUATION_DATASET


def test_each_example_has_query():
    for example in EVALUATION_DATASET:
        assert example.query.strip()


def test_each_example_has_relevant_chunks():
    for example in EVALUATION_DATASET:
        assert example.relevant_chunk_ids


def test_relevant_chunks_exist():
    for example in EVALUATION_DATASET:
        for chunk_id in example.relevant_chunk_ids:
            assert chunk_id in CODE_CHUNKS


def test_dataset_contains_five_queries():
    assert len(EVALUATION_DATASET) == 5


def test_code_chunks_have_content():
    for chunk in CODE_CHUNKS.values():
        assert chunk["content"].strip()
        assert chunk["file_path"].strip()
