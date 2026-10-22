import argparse
import asyncio
import json
import statistics

from pathlib import Path
from typing import Any

from app.services.answer_evaluator import (
    AnswerEvaluatorConfigurationError,
    AnswerEvaluatorError,
    evaluate_answer,
)


ROOT = Path(__file__).resolve().parents[1]

DATASET_PATH = ROOT / "evals" / "interview_cases.jsonl"

OUTPUT_DIRECTORY = ROOT / "artifacts"

OUTPUT_PATH = OUTPUT_DIRECTORY / "interview_evaluation_results.jsonl"

DIMENSIONS = (
    "technical_correctness",
    "reasoning",
    "code_specificity",
    "tradeoff_awareness",
)


def load_cases() -> list[dict[str, Any]]:
    """Load the JSONL benchmark dataset."""

    if not DATASET_PATH.exists():
        raise FileNotFoundError(
            f"Evaluation dataset not found: {DATASET_PATH}"
        )

    cases = []

    with DATASET_PATH.open("r", encoding="utf-8") as file:
        for line_number, line in enumerate(file, start=1):
            if not line.strip():
                continue

            try:
                case = json.loads(line)
            except json.JSONDecodeError as exc:
                raise ValueError(
                    f"Invalid JSON on dataset line {line_number}"
                ) from exc

            if not isinstance(case, dict):
                raise ValueError(
                    f"Line {line_number} must contain a JSON object."
                )

            expected = case.get("expected_rubric")

            if not isinstance(expected, dict):
                raise ValueError(
                    f"Case on line {line_number} is missing "
                    "expected_rubric."
                )

            for dimension in DIMENSIONS:
                value = expected.get(dimension)

                if (
                    not isinstance(value, int)
                    or isinstance(value, bool)
                    or not 0 <= value <= 5
                ):
                    raise ValueError(
                        f"Invalid expected score for {dimension} "
                        f"on line {line_number}."
                    )

            cases.append(case)

    return cases


async def evaluate_case(
    case: dict[str, Any],
) -> dict[str, Any]:
    """Run the existing answer evaluator on one benchmark case."""

    evaluation = await evaluate_answer(
        question=case["question"],
        answer=case["answer"],
        evidence_path=case["evidence_path"],
        evidence_excerpt=case["evidence_excerpt"],
        difficulty=case["difficulty"],
        focus=case["focus"],
        generate_follow_up=False,
    )

    predicted = evaluation.rubric.model_dump()
    expected = case["expected_rubric"]

    errors = {
        dimension: abs(
            predicted[dimension] - expected[dimension]
        )
        for dimension in DIMENSIONS
    }

    return {
        "case_id": case["case_id"],
        "predicted_rubric": predicted,
        "expected_rubric": expected,
        "absolute_errors": errors,
        "mean_absolute_error": statistics.fmean(
            errors.values()
        ),
        "strengths": evaluation.strengths,
        "gaps": evaluation.gaps,
        "feedback": evaluation.feedback,
    }


async def run_evaluation(
    limit: int | None = None,
) -> None:
    cases = load_cases()

    if limit is not None:
        cases = cases[:limit]

    if not cases:
        raise ValueError("The evaluation dataset contains no cases.")

    results = []
    failures = []

    # Execute sequentially to reduce bursts of API requests.
    for index, case in enumerate(cases, start=1):
        case_id = case.get("case_id", f"case_{index}")

        print(
            f"[{index}/{len(cases)}] Evaluating {case_id} ..."
        )

        try:
            result = await evaluate_case(case)
            results.append(result)

            print(
                "  MAE:",
                round(result["mean_absolute_error"], 3),
            )

        except (
            AnswerEvaluatorConfigurationError,
            AnswerEvaluatorError,
        ) as exc:
            failures.append(
                {
                    "case_id": case_id,
                    "error": str(exc),
                }
            )

            print("  Evaluation failed:", str(exc))

    OUTPUT_DIRECTORY.mkdir(
        parents=True,
        exist_ok=True,
    )

    # Write one JSON object per line for easy future analysis.
    with OUTPUT_PATH.open("w", encoding="utf-8") as file:
        for result in results:
            file.write(
                json.dumps(result, ensure_ascii=False) + "\n"
            )

    print("\n========== EVALUATION SUMMARY ==========")
    print(f"Cases requested: {len(cases)}")
    print(f"Cases completed: {len(results)}")
    print(f"Cases failed:    {len(failures)}")

    if results:
        all_errors = [
            result["absolute_errors"][dimension]
            for result in results
            for dimension in DIMENSIONS
        ]

        mae = statistics.fmean(all_errors)

        within_one = (
            sum(error <= 1 for error in all_errors)
            / len(all_errors)
            * 100
        )

        exact_agreement = (
            sum(error == 0 for error in all_errors)
            / len(all_errors)
            * 100
        )

        print(f"Mean absolute error: {mae:.3f} / 5")
        print(f"Within one point:    {within_one:.1f}%")
        print(f"Exact agreement:     {exact_agreement:.1f}%")

        print("\nPer-dimension results:")

        for dimension in DIMENSIONS:
            dimension_errors = [
                result["absolute_errors"][dimension]
                for result in results
            ]

            print(
                f"  {dimension}: "
                f"MAE={statistics.fmean(dimension_errors):.3f}"
            )

    if failures:
        print("\nFailed cases:")

        for failure in failures:
            print(
                f"  {failure['case_id']}: {failure['error']}"
            )

    print(f"\nDetailed results saved to: {OUTPUT_PATH}")


def main() -> None:
    parser = argparse.ArgumentParser(
        description=(
            "Evaluate CodeDefender's LLM interviewer against "
            "reference rubric labels."
        )
    )

    parser.add_argument(
        "--limit",
        type=int,
        default=None,
        help="Evaluate only the first N cases.",
    )

    args = parser.parse_args()

    if args.limit is not None and args.limit < 1:
        parser.error("--limit must be at least 1.")

    asyncio.run(
        run_evaluation(limit=args.limit)
    )


if __name__ == "__main__":
    main()