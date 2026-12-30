"""Read what my public GitHub repositories show, through the official GitHub API.

Only my own repositories count, not forks. Without a key GitHub allows 60 API requests an hour, so at
most `MAX_REPOS` of the most recently changed ones are read, with two API requests each. File contents
come from GitHub's raw file address, which is not part of that allowance.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from typing import Any

from career_buddy import clock
from career_buddy.classify import skills as skill_dictionary
from career_buddy.http import FetchError, PoliteClient

API, RAW = "https://api.github.com", "https://raw.githubusercontent.com"
MAX_REPOS = 20
CODE_FILES = 4  # source files opened per repository, to see what they import
MAX_CHARS = 200_000
MIN_LANGUAGE_SHARE, MIN_LANGUAGE_BYTES = 0.05, 500
_USER = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})")
_SKIPPED_FOLDERS = re.compile(
    r"(?i)(?:^|/)(?:node_modules|venv|\.venv|site-packages|dist|build|vendor|\.git)/"
)
_PY_IMPORT = re.compile(r"(?m)^\s*(?:import|from)\s+([A-Za-z_]\w*)")
_JS_IMPORT = re.compile(r"""(?:from\s+|require\(\s*|import\s+)['"](@?[\w-]+(?:/[\w-]+)?)""")

# Package names that differ from the name of the skill.
PACKAGES = {
    "sklearn": "scikit_learn", "torch": "pytorch", "cv2": "opencv", "opencv-python": "opencv",
    "psycopg2": "postgresql", "psycopg2-binary": "postgresql", "psycopg": "postgresql",
    "pymongo": "mongodb", "mongoose": "mongodb", "pyspark": "spark", "sqlite3": "sqlite",
    "mysql-connector-python": "mysql", "pymysql": "mysql", "boto3": "aws", "tf": "tensorflow",
    "react-dom": "react", "react-native": "react_native", "next": "nextjs", "vue": "vue",
    "@angular/core": "angular", "apache-airflow": "airflow", "transformers": "transformers",
    "dbt-core": "dbt", "openai": "openai_api", "langchain": "langchain", "xgboost": "xgboost",
    "nltk": "nlp", "spacy": "nlp", "tailwindcss": "tailwind", "bs4": "", "express": "express",
}  # fmt: skip
# A file that shows a tool in use, whatever is inside it.
FILE_SIGNS = (
    (re.compile(r"(?i)(?:^|/)(?:dockerfile|docker-compose\.ya?ml|compose\.ya?ml)$"), "docker"),
    (re.compile(r"(?i)^\.github/workflows/.+\.ya?ml$"), "github_actions"),
    (re.compile(r"(?i)\.sql$"), "sql"),
    (re.compile(r"(?i)\.tf$"), "terraform"),
    (re.compile(r"(?i)\.ipynb$"), "jupyter"),
    (re.compile(r"(?i)\.pbix$"), "power_bi"),
    (re.compile(r"(?i)\.twbx?$"), "tableau"),
)
_MANIFESTS = ("requirements.txt", "pyproject.toml", "package.json", "environment.yml", "Pipfile")


class GitHubProblem(ValueError):
    """Reading failed. The message is written for me."""


def username(text: str) -> str:
    """The user name in 'octocat', '@octocat' or a github.com link."""
    cleaned = re.sub(r"(?i)^\s*(?:https?://)?(?:www\.)?github\.com/", "", text.strip()).strip("@/ ")
    name = cleaned.split("/")[0].split("?")[0]
    if not _USER.fullmatch(name):
        raise GitHubProblem("Enter a GitHub user name or a link such as github.com/your-name.")
    return name


def package_skill(package: str) -> str | None:
    """Skill id for a package or import name."""
    name = package.strip().lower()
    if name in PACKAGES:
        return PACKAGES[name] or None
    return skill_dictionary.resolve(name) or skill_dictionary.resolve(
        name.replace("-", " ").replace("_", " ")
    )


def manifest_packages(path: str, text: str) -> list[str]:
    """Package names listed in a dependency file."""
    name = path.rsplit("/", 1)[-1]
    if name == "package.json":
        try:
            content = json.loads(text)
        except ValueError:
            return []
        groups = [content.get(key) for key in ("dependencies", "devDependencies")]
        return [package for group in groups if isinstance(group, dict) for package in group]
    if name == "pyproject.toml":
        return re.findall(r"""["']([A-Za-z][\w.-]*)(?:\[[^\]]*\])?\s*(?:[<>=~!;][^"']*)?["']""", text)
    # requirements.txt, environment.yml and Pipfile: one package at the start of a line.
    return re.findall(r"(?m)^\s*-?\s*([A-Za-z][\w.-]*)", text)


def imported(path: str, text: str) -> list[str]:
    """Names a source file or notebook imports."""
    if path.endswith(".ipynb"):
        try:
            cells = json.loads(text).get("cells", [])
        except (ValueError, AttributeError):
            return []
        text = "\n".join("".join(c.get("source", [])) for c in cells if c.get("cell_type") == "code")
    pattern = _JS_IMPORT if re.search(r"\.[jt]sx?$", path) else _PY_IMPORT
    return sorted(set(pattern.findall(text)))


def _first_sentence(readme: str) -> str:
    """The first plain sentence of a README, which is usually my own description of the project."""
    for line in readme.splitlines():
        text = re.sub(r"!?\[([^\]]*)\]\([^)]*\)", r"\1", line).strip(" >*_`")
        if len(text) > 40 and not re.match(r"[#|<\-=\d!\[]", line.strip()):
            return re.split(r"(?<=[.!?])\s", text)[0][:220]
    return ""


def _read_repo(client: PoliteClient, repo: dict[str, Any]) -> dict[str, Any]:
    full, branch = repo["full_name"], repo.get("default_branch") or "main"
    proof: dict[str, str] = {}
    languages = client.get_json(f"{API}/repos/{full}/languages")
    total = sum(languages.values()) or 1
    for language, size in languages.items():
        skill = skill_dictionary.resolve(language)
        if skill and size >= MIN_LANGUAGE_BYTES and size / total >= MIN_LANGUAGE_SHARE:
            proof[skill] = f"{size / total:.0%} of the code is {language}"

    tree = client.get_json(f"{API}/repos/{full}/git/trees/{branch}", params={"recursive": "1"})
    paths = [
        item["path"]
        for item in tree.get("tree", [])
        if item.get("type") == "blob" and not _SKIPPED_FOLDERS.search(item["path"])
    ]
    for path in paths:
        for sign, skill in FILE_SIGNS:
            if sign.search(path):
                proof.setdefault(skill, f"the file {path}")

    def raw(path: str) -> str:
        try:
            return client.get(f"{RAW}/{full}/{branch}/{path}", attempts=1).text[:MAX_CHARS]
        except FetchError:
            return ""

    code = [p for p in paths if re.search(r"\.(?:py|ipynb|jsx?|tsx?)$", p) and "test" not in p.lower()]
    for path in sorted(code, key=lambda p: (p.count("/"), p))[:CODE_FILES]:
        for name in imported(path, raw(path)):
            if skill := package_skill(name):
                proof.setdefault(skill, f"{path} imports {name}")
    for path in [p for p in paths if p.rsplit("/", 1)[-1] in _MANIFESTS and p.count("/") <= 1][:2]:
        for package in manifest_packages(path, raw(path)):
            if skill := package_skill(package):
                proof.setdefault(skill, f"{path} lists {package}")
    readme_path = next((p for p in paths if re.fullmatch(r"(?i)readme(?:\.\w+)?", p)), None)
    readme = raw(readme_path) if readme_path else ""
    words = "\n".join([repo.get("description") or "", " ".join(repo.get("topics") or []), readme])
    return {
        "name": repo["name"],
        "url": repo["html_url"],
        "description": (repo.get("description") or _first_sentence(readme)).strip(),
        "pushed_at": repo.get("pushed_at"),
        "proof": proof,
        "mentioned": sorted(set(skill_dictionary.find_skills(words)) - set(proof)),
    }


def read(
    text: str, client: PoliteClient | None = None, progress: Callable[[float, str], None] = lambda *_: None
) -> dict[str, Any]:
    """My public repositories with the skills their files show, and where each one shows."""
    user = username(text)
    client = client or PoliteClient()
    try:
        repos = client.get_json(
            f"{API}/users/{user}/repos", params={"per_page": "100", "sort": "pushed", "type": "owner"}
        )
    except FetchError as exc:
        raise GitHubProblem(_explain(exc, user)) from exc
    own = [repo for repo in repos if not repo.get("fork") and repo.get("size")]
    chosen, found, unread = own[:MAX_REPOS], [], []
    for index, repo in enumerate(chosen):
        progress(index / len(chosen), repo["name"])
        try:
            found.append(_read_repo(client, repo))
        except FetchError as exc:
            if exc.status in (403, 429):  # the hourly allowance is used up, so stop asking
                unread += [later["name"] for later in chosen[index:]]
                break
            unread.append(repo["name"])
    if chosen and not found:
        raise GitHubProblem(_explain(None, user))
    return {
        "user": user,
        "read_at": clock.utcnow().isoformat(),
        "repos": found,
        "own": len(own),
        "forks": sum(bool(repo.get("fork")) for repo in repos),
        "unread": unread,
    }


def _explain(error: FetchError | None, user: str) -> str:
    if error is not None and error.status == 404:
        return f"GitHub has no user called {user}."
    if error is None or error.status in (403, 429):
        return "GitHub allows 60 requests an hour without a key, and they are used up. Try again in an hour."
    return f"GitHub could not be read just now ({error.status or 'no answer'}). Try again in a few minutes."
