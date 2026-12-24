
from __future__ import annotations

import datetime as dt
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request

from collections import Counter
from pathlib import Path


# ============================================================
# CONFIGURATION
# ============================================================

USERNAME = os.environ.get("GITHUB_USERNAME", "Pelmeni6")
TOKEN = os.environ.get("GH_STATS_TOKEN", "").strip()

DAYS_WINDOW = int(os.environ.get("DAYS_WINDOW", "90"))

API_URL = "https://api.github.com"

README_PATH = Path("README.md")

START_MARKER = "<!-- STATS:START -->"
END_MARKER = "<!-- STATS:END -->"

PER_PAGE = 100


# ============================================================
# GITHUB API
# ============================================================

def gh_get(url: str) -> list | dict:
    """Выполняет GET-запрос к GitHub API."""

    if not TOKEN:
        raise RuntimeError(
            "GH_STATS_TOKEN не задан. "
            "Добавь токен в GitHub Secrets."
        )

    request = urllib.request.Request(
        url,
        headers={
            "Authorization": f"Bearer {TOKEN}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "profile-stats-action",
        },
    )

    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            return json.loads(response.read().decode("utf-8"))

    except urllib.error.HTTPError as error:
        body = error.read().decode("utf-8", errors="replace")

        raise RuntimeError(
            f"GitHub API error {error.code}: {body}"
        ) from error

    except urllib.error.URLError as error:
        raise RuntimeError(
            f"GitHub API connection error: {error}"
        ) from error


def paginated_get(url: str):
    """Получает все страницы API."""

    page = 1

    while True:
        separator = "&" if "?" in url else "?"

        data = gh_get(
            f"{url}{separator}per_page={PER_PAGE}&page={page}"
        )

        if not isinstance(data, list):
            raise RuntimeError("Unexpected GitHub API response.")

        if not data:
            break

        yield from data

        if len(data) < PER_PAGE:
            break

        page += 1


# ============================================================
# REPOSITORIES
# ============================================================

def get_all_repos() -> list[dict]:
    """Получает все принадлежащие пользователю репозитории."""

    params = urllib.parse.urlencode({
        "visibility": "all",
        "affiliation": "owner",
        "sort": "updated",
        "direction": "desc",
    })

    url = f"{API_URL}/user/repos?{params}"

    repos = list(paginated_get(url))

    # Не учитываем форки
    return [
        repo for repo in repos
        if not repo.get("fork", False)
    ]


# ============================================================
# STATISTICS HELPERS
# ============================================================

def make_bar(pct: float, width: int = 16) -> str:
    """Создаёт текстовый график."""

    pct = max(0.0, min(100.0, pct))

    filled = round((pct / 100) * width)

    return "█" * filled + "░" * (width - filled)


def get_languages(owner: str, name: str) -> dict:
    """Получает объём кода по языкам."""

    url = f"{API_URL}/repos/{owner}/{name}/languages"

    result = gh_get(url)

    if not isinstance(result, dict):
        raise RuntimeError("Invalid languages response.")

    return result


def get_repo_commits(
    owner: str,
    name: str,
    since: str,
) -> list[dict]:
    """Получает коммиты пользователя за заданный период."""

    params = urllib.parse.urlencode({
        "author": USERNAME,
        "since": since,
    })

    url = f"{API_URL}/repos/{owner}/{name}/commits?{params}"

    return list(paginated_get(url))


# ============================================================
# README GENERATION
# ============================================================

def generate_stats_block() -> str:

    now = dt.datetime.now(dt.timezone.utc)

    since = (
        now - dt.timedelta(days=DAYS_WINDOW)
    ).isoformat().replace("+00:00", "Z")

    repos = get_all_repos()

    total_stars = 0
    total_forks = 0
    open_issues = 0
    private_count = 0

    recent_commits = 0

    lang_bytes: Counter[str] = Counter()
    weekday_commits: Counter[int] = Counter()

    repo_commit_counts = []

    print(f"Found {len(repos)} repositories.")

    # --------------------------------------------------------
    # Process repositories
    # --------------------------------------------------------

    for index, repo in enumerate(repos, start=1):

        owner = repo["owner"]["login"]
        name = repo["name"]
        full_name = repo["full_name"]

        print(f"[{index}/{len(repos)}] Processing {full_name}")

        total_stars += repo.get("stargazers_count", 0)
        total_forks += repo.get("forks_count", 0)

        # GitHub counts open PRs in open_issues_count too.
        open_issues += repo.get("open_issues_count", 0)

        if repo.get("private"):
            private_count += 1

        # ----------------------------------------------------
        # Languages
        # ----------------------------------------------------

        languages = get_languages(owner, name)

        for language, size in languages.items():
            lang_bytes[language] += size

        # ----------------------------------------------------
        # Commits
        # ----------------------------------------------------

        commits = get_repo_commits(owner, name, since)

        commit_count = len(commits)
        recent_commits += commit_count

        for commit in commits:

            date_str = (
                commit.get("commit", {})
                .get("author", {})
                .get("date")
            )

            if not date_str:
                continue

            timestamp = dt.datetime.fromisoformat(
                date_str.replace("Z", "+00:00")
            )

            weekday_commits[timestamp.weekday()] += 1

        repo_commit_counts.append(
            (commit_count, full_name, repo["html_url"])
        )

    # --------------------------------------------------------
    # Build README
    # --------------------------------------------------------

    lines = [
        (
            f"_Обновлено: {now.strftime('%Y-%m-%d %H:%M UTC')} · "
            f"Окно коммитов: {DAYS_WINDOW} дн. · "
            f"Приватных репозиториев: {private_count}_"
        ),
        "",
        "| Репозитории | Звёзды | Форки | Открытые Issues/PR | Коммиты |",
        "| :---: | :---: | :---: | :---: | :---: |",
        (
            f"| {len(repos)} | {total_stars} | "
            f"{total_forks} | {open_issues} | "
            f"{recent_commits} |"
        ),
        "",
        "### Языки программирования",
        "",
        "| Язык | Доля | График |",
        "| --- | ---: | --- |",
    ]

    # --------------------------------------------------------
    # Languages table
    # --------------------------------------------------------

    total_bytes = sum(lang_bytes.values()) or 1

    for language, size in lang_bytes.most_common(8):

        percentage = size / total_bytes * 100

        lines.append(
            f"| {language} | {percentage:.1f}% | "
            f"`{make_bar(percentage)}` |"
        )

    # --------------------------------------------------------
    # Weekday commits
    # --------------------------------------------------------

    day_names = [
        "Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Вс"
    ]

    max_day = max(weekday_commits.values(), default=0) or 1

    lines.extend([
        "",
        f"### Коммиты по дням недели ({DAYS_WINDOW} дн.)",
        "",
        "| День | Коммиты | Активность |",
        "| --- | ---: | --- |",
    ])

    for index, day in enumerate(day_names):

        count = weekday_commits[index]

        percentage = count / max_day * 100

        lines.append(
            f"| {day} | {count} | "
            f"`{make_bar(percentage, 12)}` |"
        )

    # --------------------------------------------------------
    # Top repositories
    # --------------------------------------------------------

    top_repos = sorted(
        repo_commit_counts,
        key=lambda item: item[0],
        reverse=True,
    )[:5]

    lines.extend([
        "",
        f"### Самые активные репозитории ({DAYS_WINDOW} дн.)",
        "",
        "| Репозиторий | Коммиты |",
        "| --- | ---: |",
    ])

    for count, full_name, url in top_repos:

        lines.append(
            f"| [{full_name}]({url}) | {count} |"
        )

    return "\n".join(lines)


# ============================================================
# README UPDATE
# ============================================================

def update_readme(block: str) -> None:
    """Обновляет только область между маркерами."""

    if not README_PATH.exists():
        raise FileNotFoundError(
            f"README not found: {README_PATH}"
        )

    readme = README_PATH.read_text(encoding="utf-8")

    start_count = readme.count(START_MARKER)
    end_count = readme.count(END_MARKER)

    if start_count == 0 and end_count == 0:

        new_readme = (
            readme.rstrip()
            + "\n\n## Статистика\n\n"
            + START_MARKER
            + "\n"
            + block
            + "\n"
            + END_MARKER
            + "\n"
        )

    elif start_count == 1 and end_count == 1:

        start = readme.index(START_MARKER)
        end = readme.index(END_MARKER)

        if end < start:
            raise ValueError(
                "README markers are in the wrong order."
            )

        end += len(END_MARKER)

        new_readme = (
            readme[:start]
            + START_MARKER
            + "\n"
            + block
            + "\n"
            + END_MARKER
            + readme[end:]
        )

    else:
        raise ValueError(
            "README contains duplicated or incomplete markers."
        )

    if new_readme != readme:

        README_PATH.write_text(
            new_readme,
            encoding="utf-8",
        )

        print("README successfully updated.")

    else:
        print("README is already up to date.")


# ============================================================
# MAIN
# ============================================================

def main() -> None:

    if not USERNAME:
        raise RuntimeError("GITHUB_USERNAME is empty.")

    if not TOKEN:
        raise RuntimeError(
            "GH_STATS_TOKEN is missing."
        )

    if DAYS_WINDOW <= 0:
        raise RuntimeError(
            "DAYS_WINDOW must be greater than zero."
        )

    print("Starting GitHub profile statistics update...")
    print(f"Username: {USERNAME}")
    print(f"Period: {DAYS_WINDOW} days")

    block = generate_stats_block()

    update_readme(block)

    print("Statistics update completed successfully.")


if __name__ == "__main__":

    try:
        main()

    except Exception as error:

        print(
            f"ERROR: {error}",
            file=sys.stderr,
        )

        sys.exit(1)
