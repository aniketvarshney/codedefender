import asyncio
import base64
from dataclasses import dataclass
from urllib.parse import quote, urlsplit

import httpx

from app.core.config import settings


GITHUB_API = "https://api.github.com"

MAX_FILES = 8
MAX_FILE_BYTES = 25_000
MAX_TOTAL_SOURCE_CHARS = 35_000

# Retry policy: two retries after the initial request.
GITHUB_MAX_RETRIES = 2
GITHUB_RETRY_BACKOFF_SECONDS = 0.5

# Retry only selected temporary HTTP failures.
# Do not automatically retry 403, 404, or 429.
GITHUB_RETRYABLE_STATUS_CODES = {
    408,
    500,
    502,
    503,
    504,
}

# Explicit timeout for each phase of an HTTP request.
GITHUB_TIMEOUT = httpx.Timeout(
    connect=3.05,
    read=15.0,
    write=10.0,
    pool=5.0,
)

IGNORED_DIRECTORIES = {
    ".git",
    ".venv",
    "venv",
    "node_modules",
    "__pycache__",
    ".pytest_cache",
    ".mypy_cache",
    "site-packages",
    "build",
    "dist",
}


class RepositoryFetchError(Exception):
    def __init__(self, status_code: int, detail: str):
        self.status_code = status_code
        self.detail = detail
        super().__init__(detail)


@dataclass(frozen=True)
class SourceFile:
    path: str
    sha: str
    content: str


@dataclass(frozen=True)
class RepositorySource:
    owner: str
    repo_name: str
    repo_url: str
    default_branch: str
    commit_sha: str
    files: list[SourceFile]
    tree_truncated: bool


def parse_repository_url(github_url: str) -> tuple[str, str]:
    """Extract the owner and repository from a validated GitHub URL."""

    parsed = urlsplit(github_url)
    parts = parsed.path.strip("/").split("/")

    if (
        parsed.scheme != "https"
        or parsed.netloc.lower() != "github.com"
        or len(parts) != 2
    ):
        raise RepositoryFetchError(
            422,
            "Provide a public GitHub repository URL.",
        )

    owner, repo_name = parts

    if repo_name.lower().endswith(".git"):
        repo_name = repo_name[:-4]

    return owner, repo_name


def _github_priority(path: str) -> tuple[int, int, str]:
    """Prioritize application code over boilerplate and tests."""

    parts = path.lower().split("/")
    filename = parts[-1]

    score = 0

    if filename in {"main.py", "app.py", "api.py"}:
        score += 10

    if any(
        part in {
            "app",
            "src",
            "api",
            "routes",
            "routers",
            "services",
            "models",
        }
        for part in parts[:-1]
    ):
        score += 5

    if any("test" in part for part in parts):
        score -= 10

    if filename == "__init__.py":
        score -= 5

    return (-score, len(path), path)


def _raise_for_github_response(response: httpx.Response) -> None:
    """Translate GitHub HTTP errors into safe application errors."""

    if response.status_code < 400:
        return

    if response.status_code == 404:
        raise RepositoryFetchError(
            404,
            "Repository or requested source was not found. "
            "Check that the repository is public.",
        )

    if response.status_code == 429:
        raise RepositoryFetchError(
            429,
            "GitHub API rate limit reached. Try again later.",
        )

    if response.status_code == 403:
        remaining = response.headers.get(
            "X-RateLimit-Remaining"
        )

        if remaining == "0":
            raise RepositoryFetchError(
                429,
                "GitHub API rate limit reached. Try again later.",
            )

        raise RepositoryFetchError(
            403,
            "GitHub denied the request. Check repository access "
            "or the GitHub API rate limit.",
        )

    if response.status_code == 408:
        raise RepositoryFetchError(
            504,
            "GitHub request timed out.",
        )

    raise RepositoryFetchError(
        502,
        f"GitHub API returned HTTP {response.status_code}.",
    )


async def _get_json(
    client: httpx.AsyncClient,
    url: str,
    params: dict | None = None,
) -> dict:
    """
    Make a GitHub GET request with bounded retries and backoff.

    Retries:
    - Request timeouts
    - Temporary network errors
    - Selected temporary HTTP responses

    Does not retry invalid repositories or rate-limit responses.
    """

    for attempt in range(GITHUB_MAX_RETRIES + 1):
        try:
            response = await client.get(
                url,
                params=params,
            )

        except httpx.TimeoutException as exc:
            if attempt < GITHUB_MAX_RETRIES:
                delay = (
                    GITHUB_RETRY_BACKOFF_SECONDS
                    * (2**attempt)
                )
                await asyncio.sleep(delay)
                continue

            raise RepositoryFetchError(
                504,
                "GitHub request timed out after retries.",
            ) from exc

        except httpx.RequestError as exc:
            if attempt < GITHUB_MAX_RETRIES:
                delay = (
                    GITHUB_RETRY_BACKOFF_SECONDS
                    * (2**attempt)
                )
                await asyncio.sleep(delay)
                continue

            raise RepositoryFetchError(
                502,
                "Unable to connect to GitHub after retries.",
            ) from exc

        # Retry selected temporary HTTP errors.
        if (
            response.status_code
            in GITHUB_RETRYABLE_STATUS_CODES
            and attempt < GITHUB_MAX_RETRIES
        ):
            delay = (
                GITHUB_RETRY_BACKOFF_SECONDS
                * (2**attempt)
            )
            await asyncio.sleep(delay)
            continue

        # Handle final responses and non-retryable errors.
        _raise_for_github_response(response)

        try:
            data = response.json()
        except ValueError as exc:
            raise RepositoryFetchError(
                502,
                "GitHub returned an invalid JSON response.",
            ) from exc

        if not isinstance(data, dict):
            raise RepositoryFetchError(
                502,
                "GitHub returned an unexpected response format.",
            )

        return data

    # The loop always returns or raises. This is a defensive fallback.
    raise RepositoryFetchError(
        502,
        "Unable to retrieve repository data from GitHub.",
    )


def _select_python_entries(tree: list[dict]) -> list[dict]:
    """Select eligible Python files, prioritizing application code."""

    eligible = []

    for entry in tree:
        if entry.get("type") != "blob":
            continue

        if entry.get("mode") == "120000":
            continue

        path = entry.get("path", "")
        parts = path.lower().split("/")

        if not path.endswith(".py"):
            continue

        if any(
            part in IGNORED_DIRECTORIES
            for part in parts
        ):
            continue

        size = entry.get("size", 0)

        if not isinstance(size, int):
            continue

        if size < 1 or size > MAX_FILE_BYTES:
            continue

        eligible.append(entry)

    eligible.sort(
        key=lambda entry: _github_priority(entry["path"])
    )

    return eligible[:MAX_FILES]


async def fetch_repository_source(
    github_url: str,
) -> RepositorySource:
    """
    Fetch a bounded selection of Python files from a public
    GitHub repository without executing repository code.
    """

    owner, repo_name = parse_repository_url(github_url)

    repo_api_url = (
        f"{GITHUB_API}/repos/{owner}/{repo_name}"
    )

    headers = {
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "CodeDefender",
    }

    if settings.github_token:
        headers["Authorization"] = (
            f"Bearer {settings.github_token}"
        )

    async with httpx.AsyncClient(
        headers=headers,
        timeout=GITHUB_TIMEOUT,
        follow_redirects=False,
    ) as client:

        # 1. Read repository metadata.
        metadata = await _get_json(
            client,
            repo_api_url,
        )

        if metadata.get("private"):
            raise RepositoryFetchError(
                403,
                "This initial version supports public repositories only.",
            )

        default_branch = metadata.get("default_branch")

        if not default_branch:
            raise RepositoryFetchError(
                422,
                "Repository has no default branch.",
            )

        # 2. Resolve the default branch to a commit and tree SHA.
        branch_path = quote(default_branch, safe="")

        commit_data = await _get_json(
            client,
            f"{repo_api_url}/commits/{branch_path}",
        )

        commit_sha = commit_data.get("sha")

        tree_sha = (
            commit_data.get("commit", {})
            .get("tree", {})
            .get("sha")
        )

        if not commit_sha or not tree_sha:
            raise RepositoryFetchError(
                502,
                "Could not resolve the repository commit or tree.",
            )

        # 3. Fetch the repository tree.
        tree_data = await _get_json(
            client,
            f"{repo_api_url}/git/trees/{tree_sha}",
            params={"recursive": "1"},
        )

        entries = _select_python_entries(
            tree_data.get("tree", [])
        )

        if not entries:
            raise RepositoryFetchError(
                422,
                "No eligible Python source files were found. "
                "This initial version supports Python repositories.",
            )

        # 4. Download bounded source files by Git blob SHA.
        source_files: list[SourceFile] = []
        total_chars = 0

        for entry in entries:
            if total_chars >= MAX_TOTAL_SOURCE_CHARS:
                break

            blob = await _get_json(
                client,
                f"{repo_api_url}/git/blobs/{entry['sha']}",
            )

            if blob.get("encoding") != "base64":
                continue

            try:
                raw = base64.b64decode(
                    blob.get("content", "")
                )

                content = raw.decode(
                    "utf-8",
                    errors="replace",
                )

            except (ValueError, UnicodeError):
                continue

            remaining = (
                MAX_TOTAL_SOURCE_CHARS - total_chars
            )

            content = content[:remaining]

            if not content.strip():
                continue

            source_files.append(
                SourceFile(
                    path=entry["path"],
                    sha=entry["sha"],
                    content=content,
                )
            )

            total_chars += len(content)

        if not source_files:
            raise RepositoryFetchError(
                422,
                "Could not retrieve readable Python source files.",
            )

    return RepositorySource(
        owner=owner,
        repo_name=repo_name,
        repo_url=f"https://github.com/{owner}/{repo_name}",
        default_branch=default_branch,
        commit_sha=commit_sha,
        files=source_files,
        tree_truncated=tree_data.get("truncated", False),
    )