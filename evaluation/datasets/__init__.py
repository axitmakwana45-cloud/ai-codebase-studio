from __future__ import annotations

from evaluation.schemas import (
    BenchmarkDataset,
    DatasetSplit,
    DifficultyLevel,
    EvaluationCase,
    EvaluationCategory,
    RepositorySnapshot,
)


def repository(
    full_name: str,
    commit_sha: str,
    language: str,
) -> RepositorySnapshot:
    return RepositorySnapshot(
        repository_full_name=full_name,
        commit_sha=commit_sha,
        language=language,
    )


BENCHMARK_REPOSITORIES = (
    repository("fastapi/fastapi", "0" * 40, "python"),
    repository("pallets/flask", "0" * 40, "python"),
    repository("psf/requests", "0" * 40, "python"),
    repository("encode/httpx", "0" * 40, "python"),
)


def rag_dataset() -> BenchmarkDataset:
    examples = (
        ("rag-001", "Where is JWT access token creation implemented?", ("B",)),
        ("rag-002", "How does user registration work?", ("C",)),
        ("rag-003", "Where is password validation implemented?", ("A", "E")),
        ("rag-004", "How are payments processed?", ("D",)),
        ("rag-005", "How is the database session created and closed?", ("F",)),
    )
    cases = []
    for case_id, query, chunk_ids in examples:
        cases.append(
            EvaluationCase(
                case_id=case_id,
                category=EvaluationCategory.RAG_RETRIEVAL,
                difficulty=DifficultyLevel.EASY,
                split=DatasetSplit.BENCHMARK,
                repository=repository(
                    "internal/synthetic-rag",
                    "1" * 40,
                    "python",
                ),
                description=query,
                input_data={"query": query},
                expected_output={"relevant_chunk_ids": list(chunk_ids)},
                tags=["retrieval", "ground-truth"],
                ground_truth_verified=True,
            )
        )
    return BenchmarkDataset(
        name="rag-retrieval-benchmark",
        version="1.0.0",
        description="Manually verified synthetic RAG retrieval benchmark.",
        category=EvaluationCategory.RAG_RETRIEVAL,
        cases=cases,
    )


def code_intelligence_dataset() -> BenchmarkDataset:
    source = (
        "def validate(value: int) -> bool:\n"
        "    if value > 0:\n"
        "        return True\n"
        "    return False\n"
    )
    case = EvaluationCase(
        case_id="ci-001",
        category=EvaluationCategory.CODE_INTELLIGENCE,
        difficulty=DifficultyLevel.EASY,
        split=DatasetSplit.BENCHMARK,
        repository=repository(
            "internal/synthetic-code-intelligence",
            "2" * 40,
            "python",
        ),
        description="Parse a simple Python function and extract symbols.",
        input_data={"source": source, "language": "python", "path": "sample.py"},
        expected_output={
            "functions": ["validate"],
            "classes": [],
            "imports": [],
            "cyclomatic_complexity": 2,
        },
        tags=["python", "parser", "functions", "complexity"],
        ground_truth_verified=True,
    )
    return BenchmarkDataset(
        name="code-intelligence-benchmark",
        version="1.0.0",
        description="Synthetic code intelligence parser ground truth.",
        category=EvaluationCategory.CODE_INTELLIGENCE,
        cases=[case],
    )


DATASETS = {
    "rag_retrieval": rag_dataset,
    "code_intelligence": code_intelligence_dataset,
}


def get_dataset(name: str) -> BenchmarkDataset:
    if name not in DATASETS:
        raise KeyError(f"Unknown evaluation dataset: {name}")
    return DATASETS[name]()


__all__ = [
    "BENCHMARK_REPOSITORIES",
    "DATASETS",
    "rag_dataset",
    "code_intelligence_dataset",
    "get_dataset",
]
