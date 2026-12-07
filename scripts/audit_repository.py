"""Capture real question generation and reference-answer scoring for manual audit."""
import argparse
import asyncio
import json
import time
from unittest.mock import patch
from app.services import question_generator, answer_evaluator
from app.core.llm_http import post_chat_completion
from dataclasses import asdict
from pathlib import Path
from datetime import datetime, timezone

from app.services.repository_analyzer import fetch_repository_source
from app.services.question_generator import (
    generate_question_for_evidence, select_code_candidates, LLMServiceError,
    LLMConfigurationError,
)
from app.services.answer_evaluator import (
    AnswerEvaluatorError, AnswerEvaluatorConfigurationError,
)
from scripts.evaluate_interviewer import load_cases, evaluate_case


async def audit(url: str, count: int, output: Path, delay: float = 25) -> int:
    last_call = None

    async def paced_request(**kwargs):
        nonlocal last_call
        if last_call is not None:
            await asyncio.sleep(max(0, delay - (time.monotonic() - last_call)))
        last_call = time.monotonic()
        return await post_chat_completion(**kwargs)

    with patch.object(question_generator, "post_chat_completion", paced_request), \
         patch.object(answer_evaluator, "post_chat_completion", paced_request):
        return await _audit(url, count, output)


async def _audit(url: str, count: int, output: Path) -> int:
    output.parent.mkdir(parents=True, exist_ok=True)
    failures = 0
    with output.open("x", encoding="utf-8") as log:
        def record(kind, **data):
            log.write(json.dumps({"kind": kind, **data}) + "\n")
            log.flush()

        record("run", repository=url, timestamp=datetime.now(timezone.utc).isoformat())
        try:
            repo = await fetch_repository_source(url)
        except Exception as exc:
            record("repository_error", error=str(exc))
            failures += 1
        else:
            candidates = select_code_candidates(repo, max_candidates=count)
            record("repository", commit_sha=repo.commit_sha, candidates=len(candidates))
            if not candidates:
                failures += 1
            previous = []
            for difficulty in ("junior", "intermediate", "advanced"):
                for evidence in candidates:
                    try:
                        original = question_generator._request_question

                        async def capture_draft(**kwargs):
                            draft = await original(**kwargs)
                            record("question_draft", difficulty=difficulty,
                                   evidence=asdict(evidence), **draft,
                                   quality_issue=question_generator._question_quality_issue(
                                       draft["question"], kwargs["previous_questions"]))
                            return draft

                        print(f"Generating {difficulty} question for {evidence.symbol}", flush=True)
                        with patch.object(question_generator, "_request_question", capture_draft):
                            generated = await generate_question_for_evidence(
                                repo.owner, repo.repo_name, evidence, difficulty,
                                "mixed", previous_questions=previous,
                            )
                    except (LLMServiceError, LLMConfigurationError) as exc:
                        record("question_error", difficulty=difficulty, error=str(exc))
                        failures += 1
                        break
                    previous.append(generated["question"])
                    record("question", difficulty=difficulty, evidence=asdict(evidence),
                           **generated)
        for case in load_cases():
            print(f"Evaluating {case['case_id']}", flush=True)
            try:
                record("evaluation", **await evaluate_case(case))
            except (AnswerEvaluatorError, AnswerEvaluatorConfigurationError) as exc:
                record("evaluation_error", case_id=case["case_id"], error=str(exc))
                failures += 1
                break
        record("summary", failures=failures)
    print(f"Audit saved to {output}; failures: {failures}")
    return int(bool(failures))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("repository")
    parser.add_argument("--count", type=int, default=3)
    parser.add_argument("--output", type=Path, default=Path("artifacts/repository_audit.jsonl"))
    parser.add_argument("--delay", type=float, default=25, help="Minimum seconds between LLM requests")
    args = parser.parse_args()
    if args.delay < 0:
        parser.error("--delay must not be negative")
    if args.output.exists():
        parser.error("Output already exists; choose a new --output path to preserve results")
    if not 1 <= args.count <= 8:
        parser.error("--count must be between 1 and 8")
    raise SystemExit(asyncio.run(audit(args.repository, args.count, args.output, args.delay)))
