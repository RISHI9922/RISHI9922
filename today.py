#!/usr/bin/env python3
"""Update dark_mode.svg and light_mode.svg with live GitHub profile stats."""

from __future__ import annotations

import json
import os
import re
import sys
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

TOTAL_WIDTH = 58
SVG_FILES = ("dark_mode.svg", "light_mode.svg")
GRAPHQL_URL = "https://api.github.com/graphql"


def github_rest(path: str, token: str | None) -> tuple[Any, dict[str, str]]:
    """Call GitHub REST API and return parsed JSON plus response headers."""
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": "RISHI9922-profile-builder",
    }
    if token:
        headers["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(f"https://api.github.com{path}", headers=headers)
    with urllib.request.urlopen(req, timeout=20) as resp:
        raw = resp.read().decode("utf-8")
        return (json.loads(raw) if raw else None), dict(resp.headers)


def github_graphql(query: str, variables: dict[str, Any], token: str) -> dict[str, Any]:
    """Execute a GitHub GraphQL query using GITHUB_TOKEN or ACCESS_TOKEN."""
    payload = json.dumps({"query": query, "variables": variables}).encode("utf-8")
    req = urllib.request.Request(
        GRAPHQL_URL,
        data=payload,
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
            "User-Agent": "RISHI9922-profile-builder",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=25) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    if "errors" in data:
        raise RuntimeError(f"GraphQL error: {data['errors']}")
    return data["data"]


def fetch_stats_graphql(username: str, token: str) -> dict[str, Any]:
    """Fetch complete GitHub stats including commits and LOC via GraphQL."""
    query = """
    query($login: String!, $cursor: String) {
      user(login: $login) {
        followers { totalCount }
        repositoriesContributedTo(first: 1, contributionTypes: [COMMIT, ISSUE, PULL_REQUEST, REPOSITORY]) {
          totalCount
        }
        contributionsCollection {
          totalCommitContributions
          restrictedContributionsCount
        }
        repositories(first: 50, after: $cursor, ownerAffiliations: OWNER, isFork: false, orderBy: {field: PUSHED_AT, direction: DESC}) {
          totalCount
          pageInfo { hasNextPage endCursor }
          nodes {
            name
            isArchived
            stargazerCount
            defaultBranchRef {
              target {
                ... on Commit {
                  history(first: 100) {
                    totalCount
                    nodes {
                      additions
                      deletions
                      author { user { login } }
                    }
                  }
                }
              }
            }
          }
        }
      }
    }
    """
    repos: list[dict[str, Any]] = []
    cursor: str | None = None
    user_meta: dict[str, Any] = {}

    while True:
        data = github_graphql(query, {"login": username, "cursor": cursor}, token)
        user = data["user"]
        user_meta = user
        conn = user["repositories"]
        repos.extend(conn["nodes"])
        if not conn["pageInfo"]["hasNextPage"]:
            break
        cursor = conn["pageInfo"]["endCursor"]

    stars = sum(r["stargazerCount"] for r in repos)
    latest_project = next(
        (r["name"] for r in repos if not r["isArchived"] and r["name"].lower() != username.lower()),
        "—",
    )

    add_loc = 0
    del_loc = 0
    repo_commit_sum = 0
    for r in repos:
        ref = r.get("defaultBranchRef")
        if not ref or not ref.get("target"):
            continue
        hist = ref["target"].get("history") or {}
        repo_commit_sum += hist.get("totalCount", 0)
        for c in hist.get("nodes") or []:
            author_login = ((c.get("author") or {}).get("user") or {}).get("login") or ""
            if not author_login or author_login.lower() == username.lower():
                add_loc += c.get("additions", 0)
                del_loc += c.get("deletions", 0)

    contrib_commits = (
        user_meta["contributionsCollection"]["totalCommitContributions"]
        + user_meta["contributionsCollection"]["restrictedContributionsCount"]
    )

    return {
        "repos": user_meta["repositories"]["totalCount"],
        "contributed": max(
            user_meta["repositories"]["totalCount"],
            user_meta["repositoriesContributedTo"]["totalCount"],
        ),
        "stars": stars,
        "commits": max(contrib_commits, repo_commit_sum),
        "followers": user_meta["followers"]["totalCount"],
        "latest_project": latest_project,
        "loc_add": add_loc,
        "loc_del": del_loc,
        "loc_net": add_loc - del_loc,
    }


def fetch_stats_rest(username: str, token: str | None = None) -> dict[str, Any]:
    """Fallback REST stats fetcher when running locally without a GraphQL token."""
    user, _ = github_rest(f"/users/{username}", token)
    repos, _ = github_rest(f"/users/{username}/repos?type=owner&per_page=100&sort=pushed", token)
    owned = [r for r in repos if not r.get("fork")]

    stars = sum(r.get("stargazers_count", 0) for r in owned)
    latest_project = next(
        (r["name"] for r in owned if not r.get("archived") and r["name"].lower() != username.lower()),
        "—",
    )

    total_commits = 0
    for r in owned:
        try:
            commits_data, headers = github_rest(
                f"/repos/{username}/{r['name']}/commits?per_page=1", token
            )
            link = headers.get("Link", "") or headers.get("link", "")
            m = re.search(r'page=(\d+)>; rel="last"', link)
            total_commits += int(m.group(1)) if m else len(commits_data or [])
        except urllib.error.HTTPError:
            pass

    return {
        "repos": user.get("public_repos", len(owned)),
        "contributed": user.get("public_repos", len(owned)),
        "stars": stars,
        "commits": total_commits,
        "followers": user.get("followers", 0),
        "latest_project": latest_project,
        "loc_add": None,
        "loc_del": None,
        "loc_net": None,
    }


def dots(count: int) -> str:
    """Return space-padded dot leader string."""
    return " " + ("." * max(2, count)) + " "


def update_svg_file(svg_path: Path, stats: dict[str, Any]) -> bool:
    """Update SVG elements by ID while preserving XML validity and dot alignment."""
    ET.register_namespace("", "http://www.w3.org/2000/svg")
    original = svg_path.read_text(encoding="utf-8")
    tree = ET.parse(svg_path)
    root = tree.getroot()

    by_id = {el.attrib["id"]: el for el in root.iter() if "id" in el.attrib}

    repos_s = f"{stats['repos']:,}"
    contrib_s = f"{stats['contributed']:,}"
    stars_s = f"{stats['stars']:,}"
    commits_s = f"{stats['commits']:,}"
    followers_s = f"{stats['followers']:,}"
    latest_s = stats["latest_project"]

    if "repo_data" in by_id:
        by_id["repo_data"].text = repos_s
    if "contrib_data" in by_id:
        by_id["contrib_data"].text = contrib_s
    if "star_data" in by_id:
        by_id["star_data"].text = stars_s
    if "repo_data_dots" in by_id and "star_data_dots" in by_id:
        r_dots_n = 3
        fixed = 2 + len("Repos:") + len(f"{repos_s} {{Contributed: {contrib_s}}} | Stars:")
        s_dots_n = TOTAL_WIDTH - fixed - (r_dots_n + 2) - (len(stars_s) + 2)
        by_id["repo_data_dots"].text = dots(r_dots_n)
        by_id["star_data_dots"].text = dots(s_dots_n)

    if "commit_data" in by_id:
        by_id["commit_data"].text = commits_s
    if "follower_data" in by_id:
        by_id["follower_data"].text = followers_s
    if "commit_data_dots" in by_id and "follower_data_dots" in by_id:
        f_dots_n = 12
        fixed = 2 + len("Commits:") + len(commits_s) + len(" | Followers:")
        c_dots_n = TOTAL_WIDTH - fixed - (f_dots_n + 2) - (len(followers_s) + 2)
        by_id["commit_data_dots"].text = dots(c_dots_n)
        by_id["follower_data_dots"].text = dots(f_dots_n)

    if "latest_data" in by_id:
        by_id["latest_data"].text = latest_s
    if "latest_data_dots" in by_id:
        left_len = 2 + len("Latest.Project:")
        by_id["latest_data_dots"].text = dots(TOTAL_WIDTH - left_len - len(latest_s) - 2)

    if stats["loc_net"] is not None:
        loc_net_s = f"{stats['loc_net']:,}"
        loc_add_s = f"{stats['loc_add']:,}"
        loc_del_s = f"{stats['loc_del']:,}"
        if "loc_data" in by_id:
            by_id["loc_data"].text = loc_net_s
        if "loc_add" in by_id:
            by_id["loc_add"].text = loc_add_s
        if "loc_del" in by_id:
            by_id["loc_del"].text = loc_del_s
        if "loc_data_dots" in by_id:
            right_plain = f"{loc_net_s} ( {loc_add_s}++, {loc_del_s}-- )"
            left_len = 2 + len("Lines of Code:")
            by_id["loc_data_dots"].text = dots(TOTAL_WIDTH - left_len - len(right_plain) - 2)

    rendered = ET.tostring(root, encoding="unicode", xml_declaration=True)
    # Preserve clean UTF-8 declaration format
    rendered = rendered.replace(
        "<?xml version='1.0' encoding='utf-8'?>",
        "<?xml version='1.0' encoding='UTF-8'?>",
    ) + "\n"

    if rendered == original:
        return False
    svg_path.write_text(rendered, encoding="utf-8")
    return True


def main() -> int:
    username = os.environ.get("USER_NAME") or os.environ.get("GITHUB_REPOSITORY_OWNER") or "RISHI9922"
    token = os.environ.get("ACCESS_TOKEN") or os.environ.get("GITHUB_TOKEN") or None
    base_dir = Path(os.environ.get("PROFILE_DIR", "."))

    if token:
        try:
            stats = fetch_stats_graphql(username, token)
        except Exception as exc:
            print(f"GraphQL fallback to REST ({exc})", file=sys.stderr)
            stats = fetch_stats_rest(username, token)
    else:
        stats = fetch_stats_rest(username)

    changed_any = False
    for name in SVG_FILES:
        svg_path = base_dir / name
        if svg_path.exists() and update_svg_file(svg_path, stats):
            changed_any = True
            print(f"Updated {svg_path}")
        else:
            print(f"No changes in {svg_path}")

    return 0 if changed_any or True else 1


if __name__ == "__main__":
    raise SystemExit(main())
