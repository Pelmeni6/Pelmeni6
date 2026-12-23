import datetime as dt
import json
import os
import urllib.request
from collections import Counter
from pathlib import Path

USERNAME = os.environ["GITHUB_USERNAME"]
TOKEN = os.environ["GITHUB_TOKEN"]
DAYS_WINDOW = int(os.environ.get("DAYS_WINDOW", "90"))
README_PATH = Path("README.md")

START_MARKER = "<!-- STATS:START -->"
END_MARKER = "<!-- STATS:END -->"


def gh_get(url: str):
    req = urllib.request.Request(
        url,
        headers={
            "Authorization": f"Bearer {TOKEN}",
            "Accept": "application/vnd.github+json",
            "User-Agent": "profile-stats-action",
        },
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.loads(resp.read().decode("utf-8"))


def get_all_repos() -> list[dict]:
    repos = []
    page = 1
    while True:
        batch = gh_get(
            f"https://api.github.com/user/repos?per_page=100&page={page}&affiliation=owner"
        )
        if not batch:
            break
        repos.extend(batch)
        page += 1
    return repos


def make_bar(pct: float, width: int = 16) -> str:
    filled = round((pct / 100) * width)
    return "█" * filled + "░" * (width - filled)


def main() -> None:
    since = (dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=DAYS_WINDOW)).isoformat()
    repos = [r for r in get_all_repos() if not r.get("fork")]

    total_stars = sum(r.get("stargazers_count", 0) for r in repos)
    total_forks = sum(r.get("forks_count", 0) for r in repos)
    open_issues = sum(r.get("open_issues_count", 0) for r in repos)
    private_count = sum(1 for r in repos if r.get("private"))

    lang_bytes: Counter[str] = Counter()
    weekday_commits: Counter[int] = Counter()
    recent_commits = 0
    repo_commit_counts: list[tuple[int, str, str]] = []

    for repo in repos:
        owner = repo["owner"]["login"]
        name = repo["name"]
        full_name = repo["full_name"]

        try:
            langs = gh_get(f"https://api.github.com/repos/{owner}/{name}/languages")
            for lang, size in langs.items():
                lang_bytes[lang] += size
        except Exception:
            pass

        commits_in_repo = 0
        page = 1
        while page <= 5:
            try:
                commits = gh_get(
                    f"https://api.github.com/repos/{owner}/{name}/commits"
                    f"?author={USERNAME}&since={since}&per_page=100&page={page}"
                )
            except Exception:
                commits = []
            if not commits:
                break
            commits_in_repo += len(commits)
            recent_commits += len(commits)
            for c in commits:
                date_str = c.get("commit", {}).get("author", {}).get("date")
                if date_str:
                    ts = dt.datetime.fromisoformat(date_str.replace("Z", "+00:00"))
                    weekday_commits[ts.weekday()] += 1
            if len(commits) < 100:
                break
            page += 1

        repo_commit_counts.append((commits_in_repo, full_name, repo["html_url"]))

    lines = [
        f"_Обновлено: {dt.datetime.now(dt.timezone.utc).strftime('%Y-%m-%d %H:%M UTC')} · "
        f"Окно коммитов: {DAYS_WINDOW} дн. · Приватных репо учтено: {private_count}_",
        "",
        "| Репозитории (без форков) | Звёзды | Форки | Открытые issues | Коммиты за окно |",
        "| :---: | :---: | :---: | :---: | :---: |",
        f"| {len(repos)} | {total_stars} | {total_forks} | {open_issues} | {recent_commits} |",
        "",
        "### Языки по объёму кода",
        "| Язык | Доля | График |",
        "| --- | ---: | --- |",
    ]

    total_bytes = sum(lang_bytes.values()) or 1
    for lang, size in lang_bytes.most_common(8):
        pct = (size / total_bytes) * 100
        lines.append(f"| {lang} | {pct:.1f}% | `{make_bar(pct)}` |")

    day_names = ["Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Вс"]
    max_day = max(weekday_commits.values(), default=1) or 1
    lines.extend([
        "",
        f"### Коммиты по дням недели (последние {DAYS_WINDOW} дн.)",
        "| День | Коммиты | Профиль |",
        "| --- | ---: | --- |",
    ])
    for idx, label in enumerate(day_names):
        cnt = weekday_commits[idx]
        pct = (cnt / max_day) * 100
        lines.append(f"| {label} | {cnt} | `{make_bar(pct, width=12)}` |")

    top_repos = sorted(repo_commit_counts, reverse=True)[:5]
    lines.extend([
        "",
        f"### Самые активные репозитории ({DAYS_WINDOW} дн.)",
        "| Репозиторий | Коммиты |",
        "| --- | ---: |",
    ])
    for cnt, full_name, url in top_repos:
        lines.append(f"| [{full_name}]({url}) | {cnt} |")

    block = f"{START_MARKER}\n" + "\n".join(lines) + f"\n{END_MARKER}"

    readme = README_PATH.read_text(encoding="utf-8")
    if START_MARKER in readme and END_MARKER in readme:
        prefix = readme.split(START_MARKER)[0]
        suffix = readme.split(END_MARKER)[1]
        new_readme = prefix + block + suffix
    else:
        new_readme = readme.rstrip() + "\n\n## Статистика\n\n" + block + "\n"

    README_PATH.write_text(new_readme, encoding="utf-8")


if __name__ == "__main__":
    main()