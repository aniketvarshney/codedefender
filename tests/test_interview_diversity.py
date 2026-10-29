from app.services.question_generator import (
    CodeEvidence,
    select_least_used_candidate,
)


def make_evidence(path: str, symbol: str) -> CodeEvidence:
    return CodeEvidence(
        path=path,
        symbol=symbol,
        start_line=1,
        end_line=5,
        excerpt=f"def {symbol}():\n    pass",
    )


def test_prefers_never_used_evidence_over_previously_used_evidence():
    previously_used = make_evidence(
        "app/errors.py",
        "error_message_detail",
    )

    unused = make_evidence(
        "app/auth.py",
        "create_token",
    )

    chosen = select_least_used_candidate(
        [previously_used, unused],
        {
            ("app/errors.py", "error_message_detail"): 3,
        },
    )

    assert chosen == unused


def test_selects_least_used_evidence_when_all_candidates_have_history():
    used_more = make_evidence(
        "app/errors.py",
        "error_message_detail",
    )

    used_less = make_evidence(
        "app/auth.py",
        "create_token",
    )

    chosen = select_least_used_candidate(
        [used_more, used_less],
        {
            ("app/errors.py", "error_message_detail"): 4,
            ("app/auth.py", "create_token"): 1,
        },
    )

    assert chosen == used_less


def test_ties_preserve_repository_candidate_ranking():
    first = make_evidence(
        "app/a.py",
        "first_function",
    )

    second = make_evidence(
        "app/b.py",
        "second_function",
    )

    chosen = select_least_used_candidate(
        [first, second],
        {},
    )

    assert chosen == first


def test_prefers_symbol_not_mentioned_in_past_questions():
    repeated = make_evidence(
        "app/errors.py",
        "error_message_detail",
    )

    fresh = make_evidence(
        "app/auth.py",
        "create_token",
    )

    chosen = select_least_used_candidate(
        [repeated, fresh],
        {},
        [
            "What issue arises from error_message_detail "
            "being annotated as sys?"
        ],
    )

    assert chosen == fresh