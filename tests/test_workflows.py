"""What the GitHub workflows and the Mac scripts are allowed to do, read from the files themselves.

The workflows cannot be run here. These tests hold the properties the README states: nothing is
merged by a workflow, the check workflow has no write access and no secret and runs for every pull
request, the auto-fix issue only follows this repository's own runs, and every login to Gmail
checks the server. Where a step is plain shell it is also run, against stand-ins: see
tests/test_jobs.py and the last tests here.

A first version of these tests looked for words ("context=", "gh pr merge"). An independent review
made seventeen one-place changes to these files that defeated the property and kept the words;
all seventeen passed. Each test now pins the whole of what it is about.
"""
import os
import pathlib
import re
import shutil
import stat
import subprocess
import textwrap

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
WORKFLOWS = {p.name: p.read_text(encoding="utf-8") for p in sorted((ROOT / ".github" / "workflows").glob("*.yml"))}
MAC = {p.name: p.read_text(encoding="utf-8") for p in sorted((ROOT / "mac").glob("*.sh"))}


def code(text):
    """A workflow without its comment lines."""
    return "\n".join(line for line in text.splitlines() if not line.lstrip().startswith("#"))


def top_block(text, key):
    """The lines under a top-level key of a workflow, comments left out."""
    body = code(text)
    found = re.findall(rf"^{re.escape(key)}:[^\n]*\n((?:[ \t]+[^\n]*\n|\n)*)", body + "\n", re.M)
    assert len(found) == 1, (key, len(found))
    return "\n".join(line for line in found[0].splitlines() if line.strip()) + "\n"


def values(text, key):
    """Every one-line value of `key:` in a workflow's code, in order (`run: |` blocks give "|")."""
    return [v.strip() for v in re.findall(rf"^\s*(?:- )?{re.escape(key)}:[ \t]*(\S[^\n]*)$", code(text), re.M)]


def test_these_are_the_workflows_and_the_scripts():
    assert sorted(WORKFLOWS) == ["autofix.yml", "recap.yml", "validate.yml"]
    assert sorted(MAC) == ["install.sh", "run_due.sh", "status.sh", "uninstall.sh"]


# ----------------------------- nothing merges --------------------------------


MERGING = ("gh pr merge", "pulls/", "/merge", "mergepullrequest", "enablepullrequestautomerge", "automerge", "auto-merge",
           "graphql", "pull-requests: write", "merge_method", "--auto", "--squash", "--rebase-merge")


def test_no_workflow_merges_a_pull_request():
    """Until December 2026 `validate.yml` squash-merged the Copilot agent's pull requests by itself."""
    for name, text in WORKFLOWS.items():
        body = code(text).lower()
        for words in MERGING:
            assert words not in body, (name, words)
        assert "pull_request_target" not in body and "continue-on-error" not in body, name
    # the one place the word may stand: the issue tells the agent that a person merges
    assert code(WORKFLOWS["autofix.yml"]).lower().count("merge") == 1 and "a person will merge it" in WORKFLOWS["autofix.yml"]
    assert "merge" not in code(WORKFLOWS["validate.yml"]).lower() and "merge" not in code(WORKFLOWS["recap.yml"]).lower()


# ----------------------------- the check workflow ----------------------------


def test_the_check_workflow_runs_for_every_pull_request_and_for_nothing_else():
    """With a `paths:` list, a pull request that only added a file was not checked at all."""
    assert top_block(WORKFLOWS["validate.yml"], "on") == (
        "  pull_request:\n    types: [opened, synchronize, reopened, ready_for_review]\n")
    assert "paths" not in code(WORKFLOWS["validate.yml"])


def test_the_check_workflow_has_no_write_access_and_no_secret():
    body = code(WORKFLOWS["validate.yml"])
    assert top_block(WORKFLOWS["validate.yml"], "permissions") == "  contents: read\n"
    assert body.count("permissions:") == 1                      # the one at the top: no job gives itself more
    for words in ("secrets.", "GH_TOKEN", "GITHUB_TOKEN", "github.token", "write"):
        assert words not in body, words
    assert re.findall(r"^  (\w[\w-]*):$", body.split("\njobs:\n")[1], re.M) == ["validate"]
    assert values(body, "uses") == ["actions/checkout@v4", "actions/setup-python@v5"]


def test_the_check_workflow_runs_exactly_these_commands():
    """All of them, so that `pytest -q || true` or one more step is a change to this test."""
    assert values(WORKFLOWS["validate.yml"], "run") == [
        "pip install -r requirements-dev.txt",
        "python -c \"import ast; ast.parse(open('market_recap.py').read())\"",
        "pytest -q",
        "python market_recap.py --due",
        "python market_recap.py --dry-run",
        "python market_recap.py --session europe --dry-run",
    ]
    assert values(WORKFLOWS["validate.yml"], "if") == ["matrix.python-version == '3.12'"] * 3     # the three live runs
    assert 'python-version: ["3.12", "3.13", "3.14"]' in WORKFLOWS["validate.yml"]


# ----------------------------- the repair issue ------------------------------


def test_the_autofix_issue_only_follows_this_repositorys_own_failed_runs():
    body = code(WORKFLOWS["autofix.yml"])
    condition = " ".join(body.split("    if: >-\n")[1].split("    runs-on:")[0].split())
    assert condition == (
        "${{ github.event.workflow_run.conclusion == 'failure' && "
        "(github.event.workflow_run.event == 'schedule' || github.event.workflow_run.event == 'workflow_dispatch') && "
        "github.event.workflow_run.head_repository.full_name == github.repository && "
        "github.event.workflow_run.head_branch == github.event.repository.default_branch }}")
    assert top_block(WORKFLOWS["autofix.yml"], "permissions") == "  issues: write\n  contents: read\n"
    assert body.count("permissions:") == 1
    assert top_block(WORKFLOWS["autofix.yml"], "on") == (
        '  workflow_run:\n    workflows: ["Market Recap Email"]\n    types: [completed]\n')
    assert WORKFLOWS["recap.yml"].startswith("name: Market Recap Email\n")
    assert re.findall(r"^  (\w[\w-]*):$", body.split("\njobs:\n")[1], re.M) == ["ask-copilot"]


def test_the_issue_tells_the_agent_to_leave_the_checks_alone():
    flat = " ".join(WORKFLOWS["autofix.yml"].split())
    assert ("Leave the tests and \\`validate.yml\\` as they are: the fix must pass the \\`validate\\` checks, "
            "and a person will merge it.") in flat
    assert "no China outlets, no X/Twitter as a source, no Grok/xAI content, no content farms" in flat


# ----------------------------- the sending workflow --------------------------


def test_the_sending_workflow_starts_only_by_its_schedule_or_by_hand():
    on = top_block(WORKFLOWS["recap.yml"], "on")
    assert re.findall(r"^  (\w+):", on, re.M) == ["schedule", "workflow_dispatch"]       # no pull request, no push
    assert re.findall(r'- cron: "([^"]+)"', on) == ["7,37 * * * *", "0 17 * * 1-5", "30 23 * * 1-5"]
    assert top_block(WORKFLOWS["recap.yml"], "permissions") == "  contents: write\n"
    assert code(WORKFLOWS["recap.yml"]).count("permissions:") == 1
    assert top_block(WORKFLOWS["recap.yml"], "concurrency") == "  group: market-recap\n  cancel-in-progress: false\n"


def test_the_sending_workflows_steps_run_when_they_should():
    body = code(WORKFLOWS["recap.yml"])
    assert values(body, "if") == [
        "steps.due.outputs.sessions != ''", "steps.due.outputs.sessions != ''", "steps.due.outputs.sessions != ''",
        "${{ !cancelled() && steps.due.outputs.sessions != '' }}",     # the record is kept after a failure too
        "failure()",                                                    # the alert
    ]
    assert values(body, "timeout-minutes") == ["15", "12"]             # the job, then the send step inside it
    assert "until [ $n -ge 3 ]; do" in body and body.count("sleep 60") == 1
    assert values(body, "uses") == ["actions/checkout@v4", "actions/setup-python@v5"]
    # the mail login reaches the two steps that send, and no other
    assert body.count("GMAIL_APP_PASSWORD: ${{ secrets.GMAIL_APP_PASSWORD }}") == 2
    for name in ("validate.yml", "autofix.yml"):
        assert "GMAIL" not in WORKFLOWS[name] and "RECIPIENTS" not in WORKFLOWS[name]


def alert_script():
    found = re.findall(r"<<'PY'\n(.*?)\n[ ]*PY\n", WORKFLOWS["recap.yml"], re.S)
    assert len(found) == 1
    return textwrap.dedent(found[0])


def test_the_workflows_alert_prints_the_kind_of_error_and_nothing_of_its_text():
    """The log of a run is public, and a mail server's refusal names the address it refused."""
    script = alert_script()
    handler = script.split("except Exception as e:")[1]
    assert re.findall(r"\{([^{}]*)\}", handler) == ["type(e).__name__"]          # the only thing put into a message
    assert "str(e)" not in script and "repr(e)" not in script and "print(e" not in script and "traceback" not in script
    assert "import market_recap" not in script              # it must work when the bot is what failed


# ----------------------------- every login to Gmail --------------------------


LOGINS = {"market_recap.py": ROOT / "market_recap.py", "recap.yml": ROOT / ".github" / "workflows" / "recap.yml",
          "run_due.sh": ROOT / "mac" / "run_due.sh", "install.sh": ROOT / "mac" / "install.sh"}
# What may be given as `context=`: a context that checks the certificate and the name on it.
CHECKING = {"gmail_tls()", "m.gmail_tls()", "ssl.create_default_context()"}
UNCHECKED = ("_create_unverified_context", "CERT_NONE", "check_hostname = False", "check_hostname=False",
             "verify_mode =", "verify_mode=", "context=None", "_create_stdlib_context", "PROTOCOL_TLS_CLIENT)")


def test_every_gmail_login_in_the_repository_checks_the_server():
    """The workflow's failure alert and the two Mac scripts log in to Gmail on their own. Looking for
    the word `context=` was not enough: `context=None` and an unverified context have it too."""
    for name, path in LOGINS.items():
        text = path.read_text(encoding="utf-8")
        calls = re.findall(r"smtplib\.SMTP_SSL\(((?:[^()]|\([^()]*\))*)\)", text)
        assert len(calls) == 1, name
        assert '"smtp.gmail.com", 465' in calls[0], name
        given = re.findall(r"context=([\w.]+(?:\(\))?)", calls[0])
        assert len(given) == 1, (name, calls[0])
        if given[0] not in CHECKING:
            # a name: every value it is ever given in that file has to be a checking context
            assigned = re.findall(rf"\b{re.escape(given[0])}\b(?:, \w+)? = ([^\n]+)", text)
            assert assigned, (name, given[0])
            for value in assigned:
                assert value.split(",")[0].strip() in CHECKING, (name, value)
        code_lines = "\n".join(line.split("#")[0] for line in text.splitlines())
        for words in UNCHECKED:
            assert words not in code_lines, (name, words)
        assert "smtplib.SMTP(" not in text, name                 # and no login without TLS at all
    # the alert in the workflow is plain Python in a YAML string: it has to import what it uses
    assert "import os, smtplib, ssl" in WORKFLOWS["recap.yml"]


def test_the_python_inside_the_scripts_and_the_workflow_still_compiles():
    """These snippets send mail or install jobs, so they are never run here. They can at least be compiled."""
    found = {}
    for name, text in MAC.items():
        snippets = re.findall(r"<<'PYEOF'[^\n]*\n(.*?)\nPYEOF", text, re.S)
        for snippet in snippets:
            compile(snippet, f"{name} (embedded)", "exec")
        found[name] = len(snippets)
        for inline in re.findall(r"""-c '([^']+)'""", text):   # one-line `python -c '...'` commands
            compile(inline, f"{name} (-c)", "exec")
    assert found == {"install.sh": 3, "run_due.sh": 1, "status.sh": 1, "uninstall.sh": 0}
    compile(alert_script(), "recap.yml (embedded)", "exec")


def test_what_the_installer_sets_up_is_what_the_readme_says():
    install = MAC["install.sh"]
    assert '"StartInterval": 60,' in install                      # every minute
    assert '"ProgramArguments": ["/bin/bash", os.path.join(run, "run_due.sh")],' in install
    assert '"ProgramArguments": ["/usr/bin/caffeinate", "-s"],' in install
    assert '  *you@gmail.com*) die "RECIPIENTS in .env is still the placeholder ($TO).' in install
    assert 'chmod 600 "$RUN/.env"' in install and install.startswith("#!/bin/bash\n") and "\nset -eu\n" in install
    # nothing is installed when a step before it fails
    for words in ('|| die "installing the libraries failed', '|| die "the bot does not start with this Python."',
                  '|| die "this Python knows no certificate authorities', 'die "the test run failed'):
        assert words in install, words
        assert install.index(words) < install.index('step "5/5  Installing the background jobs"'), words
    assert "sudo" not in "\n".join(line.split("#")[0] for line in install.splitlines())


# ----------------------------- the repair issue, run with a stand-in for gh --


FAKE_GH = r"""#!/bin/bash
printf '%s\n' "$(printf '%s' "$*" | tr '\n' ' ')" >> "$STUB/gh.log"      # one line a call, whatever the text
if [ "$1 $2" = "issue list" ]; then cat "$STUB/open_issue" 2>/dev/null; exit 0; fi
if [ "$1 $2" = "issue create" ] && [ -f "$STUB/refuse_assignee" ]; then
  case " $* " in *" --assignee "*) exit 1 ;; esac
fi
exit 0
"""


def autofix_step(tmp_path, open_issue="", refuse_assignee=False):
    rows = WORKFLOWS["autofix.yml"].splitlines()
    start = next(k for k, row in enumerate(rows) if row.strip() == "run: |")
    indent = len(rows[start]) - len(rows[start].lstrip()) + 2
    script = tmp_path / "step.sh"
    script.write_text("\n".join(row[indent:] for row in rows[start + 1:]) + "\n", encoding="utf-8")
    stub = tmp_path / "stub"
    stub.mkdir()
    (stub / "open_issue").write_text(open_issue)
    if refuse_assignee:
        (stub / "refuse_assignee").write_text("")
    gh = tmp_path / "bin" / "gh"
    gh.parent.mkdir()
    gh.write_text(FAKE_GH, encoding="utf-8")
    gh.chmod(gh.stat().st_mode | stat.S_IXUSR)
    env = {"PATH": f"{gh.parent}{os.pathsep}{os.environ['PATH']}", "STUB": str(stub), "HOME": str(tmp_path),
           "REPO": "someone/market-recap-bot", "RUN_URL": "https://github.com/someone/market-recap-bot/actions/runs/1"}
    done = subprocess.run(["bash", "-e", str(script)], env=env, cwd=str(tmp_path), capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, done.stderr
    return (stub / "gh.log").read_text().splitlines()


@pytest.mark.skipif(shutil.which("bash") is None, reason="needs bash")
def test_a_failed_run_opens_one_issue_with_the_failed_runs_address(tmp_path):
    calls = autofix_step(tmp_path)
    assert len(calls) == 2 and calls[0].startswith("issue list --repo someone/market-recap-bot --state open")
    assert calls[1].startswith("issue create --repo someone/market-recap-bot --title Auto-fix: Market Recap workflow failed --body ")
    assert "https://github.com/someone/market-recap-bot/actions/runs/1" in calls[1]
    assert calls[1].endswith("--assignee copilot-swe-agent[bot]")


@pytest.mark.skipif(shutil.which("bash") is None, reason="needs bash")
def test_while_an_issue_is_open_a_further_failure_is_a_comment_on_it(tmp_path):
    """Under polling a fault outside the send fails at every poll: each failed run opened a new issue."""
    calls = autofix_step(tmp_path, open_issue="7\n")
    assert [c.split(" --")[0] for c in calls] == ["issue list", "issue comment 7"]
    assert "Another run failed: https://github.com/someone/market-recap-bot/actions/runs/1" in calls[1]


@pytest.mark.skipif(shutil.which("bash") is None, reason="needs bash")
def test_when_the_agent_cannot_be_assigned_the_issue_is_still_opened(tmp_path):
    calls = autofix_step(tmp_path, refuse_assignee=True)
    assert [c.split(" --")[0] for c in calls] == ["issue list", "issue create", "issue create"]
    assert "--assignee" in calls[1] and "--assignee" not in calls[2]
