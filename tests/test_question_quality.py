import pytest

from app.services.question_generator import (
    _is_textbook_style,
    _question_quality_issue,
)


def test_allows_a_different_question_about_a_previously_seen_symbol():
    previous_question = (
        "What issue arises from annotating the second parameter "
        "of error_message_detail as sys instead of a module type?"
    )

    new_question = (
        "How should error_message_detail behave when no exception "
        "is being handled?"
    )

    assert (
        _question_quality_issue(
            new_question,
            [previous_question],
        )
        is None
    )


def test_rejects_an_exact_duplicate_question():
    question = (
        "How should error_message_detail behave when no exception "
        "is being handled?"
    )

    assert (
        _question_quality_issue(
            question,
            [question],
        )
        is not None
    )


def test_rejects_a_compound_question():
    question = (
        "What is wrong with this annotation, and how would you refactor it?"
    )

    issue = _question_quality_issue(
        question,
        [],
    )

    assert issue is not None
    assert "multiple tasks" in issue


# ---------------------------------------------------------
# Textbook-style detection
# ---------------------------------------------------------


@pytest.mark.parametrize(
    "question",
    [
        "What is a decorator in Python?",
        "What is the purpose of this function?",
        "Define the term middleware?",
        "Explain the concept of dependency injection?",
        "Describe the purpose of the __init__ method?",
        "What does this function do?",
        "What are the advantages of using asyncio?",
        "What type of error does this raise?",
        "List the steps involved in processing a request?",
        "Suppose error_message_detail only accepts a single positional argument. What exception will be raised?",
        "What exception will be raised by the call in init?",
        "Suppose calculate_total only takes one argument. What exception will be raised?",
    ],
)
def test_rejects_textbook_style_questions(question):
    issue = _question_quality_issue(question, [])

    assert issue is not None
    assert "textbook" in issue.lower()


def test_rejects_contrived_hypothetical_user_question():
    question = (
        "Suppose error_message_detail only accepts a single positional argument. "
        "What exception will be raised by the call in init, and how would you change the code to handle this correctly?"
    )
    issue = _question_quality_issue(question, [])

    assert issue is not None
    # Can be caught as textbook style (suppose / what exception) or compound
    assert "textbook" in issue.lower() or "multiple tasks" in issue.lower()


@pytest.mark.parametrize(
    "question",
    [
        (
            "If this endpoint receives a malformed payload, "
            "what does the caller actually see?"
        ),
        (
            "I'm reviewing this PR — convince me the error "
            "handling in fetch_data is production-ready?"
        ),
        (
            "If two requests hit update_balance concurrently "
            "for the same account, what's the worst-case outcome?"
        ),
        (
            "Why did the author choose first() here instead of "
            "one_or_none(), and when would that choice cause problems?"
        ),
        (
            "If the database connection drops mid-transaction in "
            "process_webhook, what state does the caller end up in?"
        ),
    ],
)
def test_allows_scenario_driven_questions(question):
    assert _question_quality_issue(question, []) is None


def test_textbook_detector_standalone():
    assert _is_textbook_style("What is a decorator?") is True
    assert _is_textbook_style("Define polymorphism?") is True
    assert _is_textbook_style(
        "Explain the concept of inheritance?"
    ) is True

    assert _is_textbook_style(
        "If the cache expires mid-request, what does the "
        "caller observe?"
    ) is False
    assert _is_textbook_style(
        "Looking at fetch_data, what failure mode would you "
        "flag in a code review?"
    ) is False


# ---------------------------------------------------------
# Word limit increase to 50
# ---------------------------------------------------------


def test_allows_question_up_to_50_words():
    # 45-word scenario-framed question should pass
    question = (
        "If the external notification service is down and "
        "process_webhook retries three times before giving up, "
        "does the database record end up in a consistent state "
        "or could the caller see a partially committed transaction "
        "that masks the real failure from the monitoring dashboard?"
    )

    issue = _question_quality_issue(question, [])

    # Should not fail on word count (may fail on other checks
    # like compound patterns, but not word count)
    if issue is not None:
        assert "too long" not in issue


def test_rejects_question_over_50_words():
    # Build a question clearly over 50 words
    long_question = " ".join(
        ["word"] * 51
    ) + "?"

    issue = _question_quality_issue(long_question, [])

    assert issue is not None
    assert "too long" in issue