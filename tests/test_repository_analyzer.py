import asyncio
import base64
from unittest.mock import AsyncMock, patch

import httpx
import pytest

from app.services.repository_analyzer import (
    MAX_FILE_BYTES,
    RepositoryFetchError,
    _select_python_entries,
    fetch_repository_source,
    parse_repository_url,
)


def make_response(status_code, url, json_data, headers=None):
    request = httpx.Request("GET", url)
    return httpx.Response(
        status_code,
        json=json_data,
        headers=headers,
        request=request,
    )


def make_mock_client(responses):
    client = AsyncMock()
    client.__aenter__.return_value = client
    client.__aexit__.return_value = False
    client.get = AsyncMock(side_effect=responses)
    return client


def test_parse_github_repository_url():
    owner, repo_name = parse_repository_url(
        "https://github.com/FASTAPI/FastAPI.git"
    )

    assert owner == "FASTAPI"
    assert repo_name == "FastAPI"


@pytest.mark.parametrize(
    "url",
    [
        "http://github.com/user/repo",
        "https://example.com/user/repo",
        "https://github.com/user",
        "https://github.com/user/repo/extra",
    ],
)
def test_parse_invalid_repository_url(url):
    with pytest.raises(RepositoryFetchError) as exc_info:
        parse_repository_url(url)

    assert exc_info.value.status_code == 422


def test_select_python_entries_filters_and_prioritizes():
    tree = [
        {
            "type": "blob",
            "mode": "100644",
            "path": "utils.py",
            "size": 100,
            "sha": "utils-sha",
        },
        {
            "type": "blob",
            "mode": "100644",
            "path": "src/main.py",
            "size": 100,
            "sha": "main-sha",
        },
        {
            "type": "blob",
            "mode": "100644",
            "path": "README.md",
            "size": 100,
            "sha": "readme-sha",
        },
        {
            "type": "blob",
            "mode": "100644",
            "path": "venv/lib/ignored.py",
            "size": 100,
            "sha": "ignored-sha",
        },
        {
            "type": "blob",
            "mode": "120000",
            "path": "src/link.py",
            "size": 100,
            "sha": "link-sha",
        },
        {
            "type": "blob",
            "mode": "100644",
            "path": "src/empty.py",
            "size": 0,
            "sha": "empty-sha",
        },
        {
            "type": "blob",
            "mode": "100644",
            "path": "src/large.py",
            "size": MAX_FILE_BYTES + 1,
            "sha": "large-sha",
        },
    ]

    selected = _select_python_entries(tree)
    paths = [entry["path"] for entry in selected]

    assert paths[0] == "src/main.py"
    assert "utils.py" in paths
    assert "README.md" not in paths
    assert "venv/lib/ignored.py" not in paths
    assert "src/link.py" not in paths
    assert "src/empty.py" not in paths
    assert "src/large.py" not in paths


def test_fetch_repository_source_success():
    repo_api = (
        "https://api.github.com/repos/example/project"
    )
    source_code = "def main():\n    return 42\n"
    encoded_source = base64.b64encode(
        source_code.encode("utf-8")
    ).decode("ascii")

    responses = [
        make_response(
            200,
            repo_api,
            {
                "private": False,
                "default_branch": "main",
            },
        ),
        make_response(
            200,
            f"{repo_api}/commits/main",
            {
                "sha": "commit-sha",
                "commit": {
                    "tree": {
                        "sha": "tree-sha",
                    }
                },
            },
        ),
        make_response(
            200,
            f"{repo_api}/git/trees/tree-sha",
            {
                "truncated": False,
                "tree": [
                    {
                        "type": "blob",
                        "mode": "100644",
                        "path": "src/main.py",
                        "size": len(source_code.encode("utf-8")),
                        "sha": "blob-sha",
                    }
                ],
            },
        ),
        make_response(
            200,
            f"{repo_api}/git/blobs/blob-sha",
            {
                "encoding": "base64",
                "content": encoded_source,
            },
        ),
    ]

    client = make_mock_client(responses)

    with patch(
        "app.services.repository_analyzer.httpx.AsyncClient",
        return_value=client,
    ):
        repository = asyncio.run(
            fetch_repository_source(
                "https://github.com/example/project"
            )
        )

    assert repository.owner == "example"
    assert repository.repo_name == "project"
    assert repository.default_branch == "main"
    assert repository.commit_sha == "commit-sha"
    assert repository.tree_truncated is False

    assert len(repository.files) == 1
    assert repository.files[0].path == "src/main.py"
    assert repository.files[0].content == source_code

    assert client.get.await_count == 4


def test_fetch_private_repository_is_rejected():
    repo_api = (
        "https://api.github.com/repos/example/private-project"
    )

    client = make_mock_client(
        [
            make_response(
                200,
                repo_api,
                {
                    "private": True,
                    "default_branch": "main",
                },
            )
        ]
    )

    with patch(
        "app.services.repository_analyzer.httpx.AsyncClient",
        return_value=client,
    ):
        with pytest.raises(RepositoryFetchError) as exc_info:
            asyncio.run(
                fetch_repository_source(
                    "https://github.com/example/private-project"
                )
            )

    assert exc_info.value.status_code == 403
    assert client.get.await_count == 1


def test_fetch_repository_without_eligible_files_is_rejected():
    repo_api = (
        "https://api.github.com/repos/example/project"
    )

    responses = [
        make_response(
            200,
            repo_api,
            {
                "private": False,
                "default_branch": "main",
            },
        ),
        make_response(
            200,
            f"{repo_api}/commits/main",
            {
                "sha": "commit-sha",
                "commit": {
                    "tree": {
                        "sha": "tree-sha",
                    }
                },
            },
        ),
        make_response(
            200,
            f"{repo_api}/git/trees/tree-sha",
            {
                "truncated": False,
                "tree": [
                    {
                        "type": "blob",
                        "mode": "100644",
                        "path": "README.md",
                        "size": 100,
                        "sha": "readme-sha",
                    },
                    {
                        "type": "blob",
                        "mode": "100644",
                        "path": "src/empty.py",
                        "size": 0,
                        "sha": "empty-sha",
                    },
                ],
            },
        ),
    ]

    client = make_mock_client(responses)

    with patch(
        "app.services.repository_analyzer.httpx.AsyncClient",
        return_value=client,
    ):
        with pytest.raises(RepositoryFetchError) as exc_info:
            asyncio.run(
                fetch_repository_source(
                    "https://github.com/example/project"
                )
            )

    assert exc_info.value.status_code == 422
    assert client.get.await_count == 3
