import pytest

from fastapi.testclient import TestClient

from app.main import app
from app.services.repository_analyzer import (
    RepositorySource,
    SourceFile,
)


@pytest.fixture
def client():
    with TestClient(app) as test_client:
        yield test_client


def test_interview_preview_returns_question(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    repository = RepositorySource(
        owner="example",
        repo_name="sample-project",
        repo_url="https://github.com/example/sample-project",
        default_branch="main",
        commit_sha="abc123",
        files=[
            SourceFile(
                path="app/calculator.py",
                sha="def456",
                content=(
                    "def calculate_total(items):\n"
                    "    total = 0\n"
                    "    for item in items:\n"
                    "        total += item['price']\n"
                    "    return total\n"
                ),
            )
        ],
        tree_truncated=False,
    )

    async def fake_fetch_repository_source(github_url: str):
        assert github_url == (
            "https://github.com/example/sample-project"
        )
        return repository

    async def fake_generate_first_question(
        repository,
        evidence,
        difficulty,
        focus,
        previous_questions=None,
    ):
        assert evidence.path == "app/calculator.py"
        assert evidence.symbol == "calculate_total"

        return {
            "question": (
                "How does calculate_total compute the total, "
                "and what would happen if an item had no price?"
            ),
            "focus_area": "Python data handling and error cases",
        }

    monkeypatch.setattr(
        "app.api.interviews.fetch_repository_source",
        fake_fetch_repository_source,
    )

    monkeypatch.setattr(
        "app.api.interviews.generate_first_question",
        fake_generate_first_question,
    )

    response = client.post(
        "/api/v1/interviews/preview",
        json={
            "github_url": (
                "https://github.com/example/sample-project"
            ),
            "difficulty": "intermediate",
            "focus": "python",
        },
    )

    assert response.status_code == 200

    data = response.json()

    assert data["repository_url"] == (
        "https://github.com/example/sample-project"
    )
    assert data["question"].startswith(
        "How does calculate_total"
    )
    assert data["evidence"]["path"] == "app/calculator.py"
    assert data["evidence"]["symbol"] == "calculate_total"


def test_interview_preview_rejects_invalid_url(
    client: TestClient,
) -> None:
    response = client.post(
        "/api/v1/interviews/preview",
        json={
            "github_url": (
                "https://example.com/some-repository"
            ),
            "difficulty": "intermediate",
            "focus": "python",
        },
    )

    assert response.status_code == 422