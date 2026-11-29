"""Clip the LinkedIn job currently open in Google Chrome (Mac, by hand).

Reads only the active tab you are already viewing: never navigates, opens
windows, or visits links on your behalf. If a matching `needs:description`
Issue exists, fills in the description so GitHub Actions scores it; otherwise
opens a new `[LinkedIn Job]` Issue in the chosen repository.
"""

from __future__ import annotations

import os
import subprocess
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import Any

from ..github import GitHub, GitHubError, label_names
from ..issue_body import PLACEHOLDER_MARKER, fill_description, job_url, render_linkedin_job
from ..linkedin_chrome import Chrome, ChromeControlError, canonical_url

NEEDS_DESCRIPTION = "needs:description"


@dataclass
class ClipResult:
    job_url: str
    title: str
    company: str
    description_chars: int
    updated: list[tuple[str, int]] = field(default_factory=list)
    created: list[tuple[str, int]] = field(default_factory=list)
    skipped: list[tuple[str, int]] = field(default_factory=list)
    note: str = ""


def parse_repos(repos: Sequence[str] = ()) -> list[str]:
    """Split comma-separated repo arguments or environment defaults into a unique list."""
    raw: list[str] = []
    if repos:
        raw.extend(repos)
    elif os.environ.get("JOB_RADAR_REPOS"):
        raw.append(os.environ["JOB_RADAR_REPOS"])
    elif os.environ.get("GITHUB_REPOSITORY"):
        raw.append(os.environ["GITHUB_REPOSITORY"])

    result: list[str] = []
    for item in raw:
        for part in str(item).split(","):
            repo = "".join(part.split())
            if repo and repo not in result:
                result.append(repo)
    return result


def validate_active_job(page: dict[str, Any]) -> dict[str, str]:
    """Validate and normalize the job payload read from Chrome's active tab."""
    if page.get("challenge"):
        raise ChromeControlError("LinkedIn is showing a security check. Complete it in Chrome first, then retry.")
    if page.get("loginWall"):
        raise ChromeControlError("Chrome is on a LinkedIn login wall. Sign in to LinkedIn in Chrome first.")

    url = canonical_url(str(page.get("url") or page.get("currentUrl") or ""))
    if not url or "linkedin.com/jobs/view/" not in url:
        current = str(page.get("currentUrl") or "").strip() or "(unknown URL)"
        raise ChromeControlError(
            f"Active Chrome tab is not a LinkedIn job posting: {current}\n"
            "Open a LinkedIn job posting (or select one in LinkedIn Jobs) and try again."
        )

    description = str(page.get("description") or "").strip()
    if not description:
        raise ChromeControlError(
            "Could not read the job description from the active tab. "
            "Wait for the page to finish loading (and expand 'See more' if needed), then try again."
        )

    return {
        "job_url": url,
        "title": str(page.get("title") or "").strip() or "Untitled role",
        "company": str(page.get("company") or "").strip(),
        "location": str(page.get("location") or "").strip(),
        "remote": str(page.get("remote") or "").strip(),
        "date_posted": str(page.get("posted") or "").strip(),
        "description": description,
    }


def _issue_title(job: dict[str, str]) -> str:
    title = job["title"]
    company = job["company"]
    suffix = f"{title} — {company}" if company else title
    return f"[LinkedIn Job] {suffix}"[:240]


def clip_job(
    job: dict[str, str],
    repos: Sequence[str],
    *,
    create_repo: str = "",
    dry_run: bool = False,
    force: bool = False,
    github_factory: Callable[[str], GitHub] = GitHub,
) -> ClipResult:
    """Fill matching `needs:description` Issue(s) across repos, or create a new Issue."""
    target_repos = parse_repos(repos)
    if not target_repos:
        raise GitHubError("No target repository specified. Pass --repo OWNER/REPO or set JOB_RADAR_REPOS.")

    result = ClipResult(
        job_url=job["job_url"],
        title=job["title"],
        company=job["company"],
        description_chars=len(job["description"]),
    )
    matched_any = False

    for repo in target_repos:
        gh = github_factory(repo)
        for issue in gh.issues():
            body = str(issue.get("body") or "")
            if canonical_url(job_url(body)) != job["job_url"]:
                continue
            matched_any = True
            number = int(issue["number"])
            labels = label_names(issue)
            needs_fill = PLACEHOLDER_MARKER in body or NEEDS_DESCRIPTION in labels
            if not needs_fill and not force:
                result.skipped.append((repo, number))
                continue
            if not dry_run:
                new_body = fill_description(body, job["description"])
                remove = [NEEDS_DESCRIPTION] if NEEDS_DESCRIPTION in labels else []
                gh.edit_issue(number, body=new_body, remove_labels=remove)
            result.updated.append((repo, number))

    if matched_any:
        return result

    dest = create_repo.strip() or (target_repos[0] if len(target_repos) == 1 else "")
    if not dest:
        result.note = (
            "No existing Issue matched this job in "
            + ", ".join(target_repos)
            + ". Pass --create-repo OWNER/REPO to create a new Issue."
        )
        return result

    if dry_run:
        result.created.append((dest, 0))
        return result

    gh = github_factory(dest)
    gh.ensure_labels(["source:linkedin"])
    number = gh.create_issue(
        _issue_title(job),
        render_linkedin_job(job),
        labels=["source:linkedin"],
    )
    result.created.append((dest, number))
    return result


def send_notification(title: str, message: str) -> None:
    """Best-effort macOS Notification Center alert (never fails the command)."""
    script = "on run argv\n  display notification (item 2 of argv) with title (item 1 of argv)\nend run\n"
    try:
        subprocess.run(["osascript", "-", title, message], input=script, text=True, capture_output=True, timeout=10)
    except OSError:
        pass


def format_summary(result: ClipResult, *, dry_run: bool = False) -> str:
    prefix = "[dry-run] " if dry_run else ""
    parts: list[str] = []
    if result.updated:
        items = ", ".join(f"{repo}#{num}" for repo, num in result.updated)
        parts.append(f"{prefix}Updated {items}")
    if result.created:
        items = ", ".join(f"{repo}#{num}" if num else f"{repo} (new)" for repo, num in result.created)
        parts.append(f"{prefix}Created {items}")
    if result.skipped:
        items = ", ".join(f"{repo}#{num}" for repo, num in result.skipped)
        parts.append(f"Skipped (already has description): {items}")
    if result.note:
        parts.append(result.note)
    return " | ".join(parts) if parts else "Nothing changed."


def main(
    *,
    repos: Sequence[str] = (),
    create_repo: str = "",
    dry_run: bool = False,
    force: bool = False,
    notify: bool = False,
    chrome: Chrome | None = None,
    github_factory: Callable[[str], GitHub] = GitHub,
) -> int:
    try:
        page = (chrome or Chrome()).read_active_tab()
        job = validate_active_job(page)
        result = clip_job(
            job,
            repos,
            create_repo=create_repo,
            dry_run=dry_run,
            force=force,
            github_factory=github_factory,
        )
    except (ChromeControlError, GitHubError, ValueError) as exc:
        print(f"Error: {exc}")
        if notify:
            send_notification("Job Radar Clip Failed", str(exc)[:180])
        return 1

    summary = format_summary(result, dry_run=dry_run)
    headline = f"{result.title} — {result.company}" if result.company else result.title
    print(f"Job: {headline}")
    print(f"URL: {result.job_url}")
    print(f"Description: {result.description_chars} chars")
    print(summary)
    if notify:
        send_notification("Job Radar", f"{headline}\n{summary}")
    return 0 if not result.note else 2
