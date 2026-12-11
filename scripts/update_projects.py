#!/usr/bin/env python3
"""Fetch latest public GitHub repositories and update README.md."""

from __future__ import annotations

import datetime as dt
import json
import os
import re
import sys
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

START_MARKER = "<!-- PROJECTS:START -->"
END_MARKER = "<!-- PROJECTS:END -->"
NEW_REPO_DAYS = 14


def fetch_repos(username: str, token: str | None = None) -> list[dict[str, Any]]:
    """Fetch public repositories for a GitHub user sorted by most recent push."""
    repos: list[dict[str, Any]] = []
    page = 1
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": f"{username}-profile-updater",
    }
    if token:
        headers["Authorization"] = f"Bearer {token}"

    while True:
        url = (
            f"https://api.github.com/users/{username}/repos"
            f"?type=owner&sort=pushed&direction=desc&per_page=100&page={page}"
        )
        req = urllib.request.Request(url, headers=headers)
        with urllib.request.urlopen(req, timeout=20) as resp:
            batch = json.loads(resp.read().decode("utf-8"))
        if not batch:
            break
        repos.extend(batch)
        if len(batch) < 100:
            break
        page += 1

    return repos


def sanitize_cell(text: str, max_len: int = 90) -> str:
    """Escape Markdown table pipes and collapse whitespace."""
    cleaned = re.sub(r"\s+", " ", text or "").strip().replace("|", "\\|")
    if len(cleaned) > max_len:
        return cleaned[: max_len - 1].rstrip() + "…"
    return cleaned or "No description provided."


def format_projects_table(
    repos: list[dict[str, Any]],
    username: str,
    max_projects: int = 6,
    now: dt.datetime | None = None,
) -> str:
    """Build a Markdown table of the latest non-fork, non-profile repositories."""
    current_time = now or dt.datetime.now(dt.timezone.utc)
    filtered = [
        repo
        for repo in repos
        if not repo.get("fork")
        and not repo.get("archived")
        and repo.get("name", "").lower() != username.lower()
    ]
    filtered.sort(key=lambda r: r.get("pushed_at") or r.get("created_at") or "", reverse=True)
    selected = filtered[:max_projects]

    if not selected:
        return "_No public repositories found yet._"

    lines = [
        "| Project | Description | Stack | Stars | Updated |",
        "| :--- | :--- | :--- | :---: | :---: |",
    ]

    for repo in selected:
        name = repo["name"]
        url = repo["html_url"]
        homepage = (repo.get("homepage") or "").strip()
        desc = sanitize_cell(repo.get("description") or "")
        lang = repo.get("language") or "—"
        stars = repo.get("stargazers_count", 0)
        pushed_raw = repo.get("pushed_at") or repo.get("created_at") or ""
        updated = pushed_raw[:10] if pushed_raw else "—"

        badge = ""
        created_raw = repo.get("created_at") or ""
        if created_raw:
            try:
                created_dt = dt.datetime.fromisoformat(created_raw.replace("Z", "+00:00"))
                if (current_time - created_dt).days <= NEW_REPO_DAYS:
                    badge = " 🆕"
            except ValueError:
                pass

        project_cell = f"[**{name}**]({url}){badge}"
        if homepage.startswith(("http://", "https://")):
            project_cell += f" · [Live]({homepage})"

        lines.append(f"| {project_cell} | {desc} | `{lang}` | ⭐ {stars} | {updated} |")

    return "\n".join(lines)


def update_readme(readme_path: Path, section_body: str) -> bool:
    """Replace content between project markers in README.md. Returns True if changed."""
    content = readme_path.read_text(encoding="utf-8")
    pattern = re.compile(
        rf"({re.escape(START_MARKER)}\n)(.*?)(\n{re.escape(END_MARKER)})",
        re.DOTALL,
    )
    if not pattern.search(content):
        raise ValueError(f"Markers {START_MARKER} / {END_MARKER} not found in {readme_path}")

    updated = pattern.sub(rf"\1{section_body}\3", content, count=1)
    if updated == content:
        return False

    readme_path.write_text(updated, encoding="utf-8")
    return True


def main() -> int:
    username = os.environ.get("GITHUB_USERNAME", "rishi9922")
    token = os.environ.get("GITHUB_TOKEN") or None
    readme_path = Path(os.environ.get("README_PATH", "README.md"))
    max_projects = int(os.environ.get("MAX_PROJECTS", "6"))

    try:
        repos = fetch_repos(username, token)
    except urllib.error.URLError as exc:
        print(f"Failed to fetch repositories for {username}: {exc}", file=sys.stderr)
        return 1

    table = format_projects_table(repos, username=username, max_projects=max_projects)
    changed = update_readme(readme_path, table)
    print("README.md updated with latest projects." if changed else "README.md already up to date.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
