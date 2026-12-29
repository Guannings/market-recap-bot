"""What the GitHub workflows are allowed to do, read from the files themselves.

They cannot be run here. These tests hold the properties the README states:
nothing is merged by a workflow, the check workflow has no write access and no
secret, and the auto-fix issue only follows this repository's own runs.
"""
import pathlib
import re

ROOT = pathlib.Path(__file__).resolve().parents[1]
WORKFLOWS = {p.name: p.read_text(encoding="utf-8") for p in sorted((ROOT / ".github" / "workflows").glob("*.yml"))}


def code(text):
    """A workflow without its comment lines."""
    return "\n".join(line for line in text.splitlines() if not line.lstrip().startswith("#"))


def test_these_are_the_workflows():
    assert sorted(WORKFLOWS) == ["autofix.yml", "recap.yml", "validate.yml"]


def test_no_workflow_merges_a_pull_request():
    """Until December 2026 `validate.yml` squash-merged the Copilot agent's pull requests by itself."""
    for name, text in WORKFLOWS.items():
        body = code(text)
        assert "gh pr merge" not in body and "pulls/" not in body and "auto-merge" not in body.lower(), name
        assert "pull-requests: write" not in body, name


def test_the_check_workflow_has_no_write_access_and_no_secret():
    body = code(WORKFLOWS["validate.yml"])
    assert re.findall(r"^permissions:\n((?:  .+\n)+)", body, re.M) == ["  contents: read\n"]
    assert "secrets." not in body and "GH_TOKEN" not in body
    assert re.findall(r"^  (\w[\w-]*):$", body.split("\njobs:\n")[1], re.M) == ["validate"]
    # it runs for a change to anything the tests read
    for path in ('"market_recap.py"', '"tests/**"', '"mac/**"', '"README.md"', '"schedule_record/**"',
                 '".github/workflows/**"', '"requirements.txt"'):
        assert f"      - {path}\n" in body, path
    assert "pytest -q" in body and "--dry-run" in body and "--session europe --dry-run" in body


def test_the_autofix_issue_only_follows_this_repositorys_own_failed_runs():
    body = code(WORKFLOWS["autofix.yml"])
    condition = " ".join(body.split("    if: >-\n")[1].split("    runs-on:")[0].split())
    assert condition == (
        "${{ github.event.workflow_run.conclusion == 'failure' && "
        "(github.event.workflow_run.event == 'schedule' || github.event.workflow_run.event == 'workflow_dispatch') && "
        "github.event.workflow_run.head_repository.full_name == github.repository && "
        "github.event.workflow_run.head_branch == github.event.repository.default_branch }}")
    assert re.findall(r"^permissions:\n((?:  .+\n)+)", body, re.M) == ["  issues: write\n  contents: read\n"]
    assert 'workflows: ["Market Recap Email"]' in body and WORKFLOWS["recap.yml"].startswith("name: Market Recap Email\n")

