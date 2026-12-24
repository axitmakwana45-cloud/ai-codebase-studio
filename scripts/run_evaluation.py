import argparse
import asyncio
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from evaluation.datasets import get_dataset
from evaluation.evaluators.code_intelligence import CodeIntelligenceEvaluator
from evaluation.evaluators.rag import RAGEvaluator
from evaluation.reporting import write_markdown_report
from evaluation.runner import EvaluationRunner, summarize_results


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Run reproducible project evaluation benchmarks.",
    )
    parser.add_argument(
        "category",
        choices=["code_intelligence", "rag_retrieval", "all"],
    )
    parser.add_argument(
        "--output",
        default="evaluation_results",
    )
    arguments = parser.parse_args()

    runner = EvaluationRunner(output_directory=arguments.output)
    categories = (
        ("code_intelligence", "project-parser")
        if arguments.category == "code_intelligence"
        else (
            ("rag_retrieval", "ground-truth-rag")
            if arguments.category == "rag_retrieval"
            else (
                ("code_intelligence", "project-parser"),
                ("rag_retrieval", "ground-truth-rag"),
            )
        )
    )
    if isinstance(categories[0], str):
        categories = (categories,)

    summaries = []
    for dataset_name, approach in categories:
        dataset = get_dataset(dataset_name)
        if dataset_name == "code_intelligence":
            evaluator = CodeIntelligenceEvaluator()
        else:
            answers = {
                "Where is JWT access token creation implemented?": ["B"],
                "How does user registration work?": ["C"],
                "Where is password validation implemented?": ["A", "E"],
                "How are payments processed?": ["D"],
                "How is the database session created and closed?": ["F"],
            }
            evaluator = RAGEvaluator(lambda query: answers[query])

        metadata, results = asyncio.run(
            runner.run(
                dataset=dataset,
                evaluator=evaluator,
                approach=approach,
            )
        )
        summaries.append(summarize_results(metadata, results))

    report_path = write_markdown_report(
        Path(arguments.output) / "reports" / "phase-8-evaluation-report.md",
        title="Phase 8 - Evaluation Report",
        summaries=summaries,
    )
    print(report_path)


if __name__ == "__main__":
    main()
