from __future__ import annotations

import pytest

from fake_github import FakeGitHub
from job_radar.commands.issue import route
from job_radar.commands.linkedin_clip import clip_job, main, parse_repos, validate_active_job
from job_radar.issue_body import (
    PLACEHOLDER_DESCRIPTION,
    PLACEHOLDER_MARKER,
    fill_description,
    parse_job,
    render_linkedin_alert,
    render_linkedin_job,
)
from job_radar.linkedin_chrome import ChromeControlError, canonical_url


def _sample_page(**overrides: object) -> dict[str, object]:
    data: dict[str, object] = {
        "currentUrl": "https://www.linkedin.com/jobs/collections/recommended/?currentJobId=4123456789",
        "jobId": "4123456789",
        "url": "https://www.linkedin.com/jobs/view/4123456789/",
        "title": "SOC Analyst",
        "company": "Acme Corp",
        "location": "Edmonton, AB (Hybrid)",
        "remote": "No",
        "posted": "2 days ago",
        "description": "Monitor SIEM alerts in Microsoft Sentinel and Wazuh.\nCompTIA Security+ preferred.",
        "signedIn": True,
        "loginWall": False,
        "challenge": False,
    }
    data.update(overrides)
    return data


def test_canonical_url_handles_current_job_id() -> None:
    url = "https://www.linkedin.com/jobs/search/?keywords=soc&currentJobId=4123456789&origin=JOB_SEARCH_PAGE"
    assert canonical_url(url) == "https://www.linkedin.com/jobs/view/4123456789/"


def test_fill_description_replaces_placeholder_and_keeps_source_section() -> None:
    body = render_linkedin_alert(
        {
            "job_url": "https://www.linkedin.com/jobs/view/4123456789/",
            "title": "SOC Analyst",
            "company": "Acme Corp",
            "location": "Edmonton, AB",
            "card_excerpt": "SOC Analyst · Acme Corp",
        },
        subject="New jobs for you",
    )
    assert PLACEHOLDER_MARKER in body
    updated = fill_description(body, "Full JD line 1.\n\nFull JD line 2.")
    assert PLACEHOLDER_MARKER not in updated
    assert "Full JD line 1.\n\nFull JD line 2." in updated
    assert "### LinkedIn alert source" in updated
    parsed = parse_job(updated)
    assert parsed["description"] == "Full JD line 1.\n\nFull JD line 2."


def test_fill_description_replaces_existing_section_when_forced() -> None:
    body = render_linkedin_job(validate_active_job(_sample_page()))
    updated = fill_description(body, "Updated description text.")
    assert "Updated description text." in updated
    assert "Monitor SIEM alerts" not in updated


def test_render_linkedin_job_triggers_intake_on_opened() -> None:
    body = render_linkedin_job(validate_active_job(_sample_page()))
    assert PLACEHOLDER_MARKER not in body
    parsed = parse_job(body)
    assert parsed["title"] == "SOC Analyst"
    assert parsed["company"] == "Acme Corp"
    assert parsed["job_url"] == "https://www.linkedin.com/jobs/view/4123456789/"
    assert route({"title": "[LinkedIn Job] SOC Analyst — Acme Corp", "body": body}, "opened") == "intake"


def test_validate_active_job_rejects_challenge_login_non_job_and_empty_jd() -> None:
    with pytest.raises(ChromeControlError, match="security check"):
        validate_active_job(_sample_page(challenge=True))
    with pytest.raises(ChromeControlError, match="login wall"):
        validate_active_job(_sample_page(loginWall=True))
    with pytest.raises(ChromeControlError, match="not a LinkedIn job posting"):
        validate_active_job(
            _sample_page(url="https://www.linkedin.com/feed/", currentUrl="https://www.linkedin.com/feed/")
        )
    with pytest.raises(ChromeControlError, match="Could not read the job description"):
        validate_active_job(_sample_page(description="   "))


def test_parse_repos_splits_and_deduplicates(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("JOB_RADAR_REPOS", "org/a, org/b , org/a")
    assert parse_repos() == ["org/a", "org/b"]
    assert parse_repos(["org/c,org/d", "org/c"]) == ["org/c", "org/d"]


def test_clip_job_fills_matching_needs_description_issue_across_repos() -> None:
    alert_body = render_linkedin_alert(
        {
            "job_url": "https://www.linkedin.com/jobs/view/4123456789/",
            "title": "SOC Analyst",
            "company": "Acme Corp",
            "location": "Edmonton, AB",
        },
        subject="Alert",
    )
    cyber = FakeGitHub(
        issues=[
            {
                "number": 12,
                "title": "[LinkedIn Alert] SOC Analyst — Acme Corp",
                "body": alert_body,
                "labels": ["needs:description", "source:linkedin"],
            }
        ]
    )
    it = FakeGitHub()
    mapping = {"org/cyber": cyber, "org/it": it}

    result = clip_job(
        validate_active_job(_sample_page()),
        ["org/cyber", "org/it"],
        github_factory=lambda repo: mapping[repo],
    )

    assert result.updated == [("org/cyber", 12)]
    assert result.created == []
    assert result.skipped == []
    assert "needs:description" not in cyber.labels_of(12)
    assert PLACEHOLDER_DESCRIPTION not in cyber.issue(12)["body"]
    assert "Monitor SIEM alerts" in cyber.issue(12)["body"]


def test_clip_job_skips_already_filled_unless_forced() -> None:
    job = validate_active_job(_sample_page())
    filled_body = render_linkedin_job(job)
    gh = FakeGitHub(
        issues=[
            {
                "number": 7,
                "title": "[LinkedIn Job] SOC Analyst",
                "body": filled_body,
                "labels": ["source:linkedin"],
            }
        ]
    )

    skipped = clip_job(job, ["org/cyber"], github_factory=lambda _: gh)
    assert skipped.skipped == [("org/cyber", 7)]
    assert skipped.updated == []

    updated_job = {**job, "description": "Brand new description."}
    forced = clip_job(updated_job, ["org/cyber"], force=True, github_factory=lambda _: gh)
    assert forced.updated == [("org/cyber", 7)]
    assert "Brand new description." in gh.issue(7)["body"]


def test_clip_job_creates_issue_only_when_destination_is_unambiguous() -> None:
    job = validate_active_job(_sample_page())
    cyber = FakeGitHub()
    it = FakeGitHub()
    mapping = {"org/cyber": cyber, "org/it": it}

    # Multiple repos without --create-repo: do not guess.
    ambiguous = clip_job(job, ["org/cyber", "org/it"], github_factory=lambda r: mapping[r])
    assert ambiguous.created == []
    assert "Pass --create-repo" in ambiguous.note

    # Multiple repos with --create-repo: create in the specified repo.
    created = clip_job(job, ["org/cyber", "org/it"], create_repo="org/cyber", github_factory=lambda r: mapping[r])
    assert created.created == [("org/cyber", 1)]
    assert "Monitor SIEM alerts" in cyber.issue(1)["body"]
    assert "source:linkedin" in cyber.labels_of(1)


def test_clip_job_dry_run_makes_no_changes() -> None:
    job = validate_active_job(_sample_page())
    gh = FakeGitHub()
    result = clip_job(job, ["org/cyber"], dry_run=True, github_factory=lambda _: gh)
    assert result.created == [("org/cyber", 0)]
    assert gh.issues() == []


def test_main_end_to_end_with_fake_chrome(capsys: pytest.CaptureFixture[str]) -> None:
    class FakeChrome:
        def read_active_tab(self) -> dict[str, object]:
            return _sample_page()

    gh = FakeGitHub()
    code = main(
        repos=["org/cyber"],
        chrome=FakeChrome(),  # type: ignore[arg-type]
        github_factory=lambda _: gh,
    )
    assert code == 0
    out = capsys.readouterr().out
    assert "SOC Analyst — Acme Corp" in out
    assert "Created org/cyber#1" in out
