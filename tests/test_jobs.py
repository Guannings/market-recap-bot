"""The two jobs that start the bot, run here with stand-ins.

`mac/run_due.sh` is what macOS starts every minute on the Mac that sends, and the "Send recap"
step of `.github/workflows/recap.yml` is what GitHub would run. Neither can be run for real in a
test: they send mail. Here each is run with a stand-in for Python that only writes down how it
was called and answers with an exit code the test chose, a stand-in for `sleep`, HOME pointed at
a temporary folder and, for the workflow step, a local repository in the place of GitHub. No
network and no mail are involved, and the scripts themselves are the ones in this repository.

What these hold: what each job does with the bot's exit codes (see EXIT_* in market_recap.py),
and that nothing is sent when the record of it could not be kept.
"""
import os
import pathlib
import shutil
import stat
import subprocess
import time

import pytest

import market_recap as m

ROOT = pathlib.Path(__file__).resolve().parents[1]
WORKFLOW = (ROOT / ".github" / "workflows" / "recap.yml").read_text(encoding="utf-8")

pytestmark = pytest.mark.skipif(shutil.which("bash") is None or shutil.which("git") is None,
                                reason="needs bash and git")

# Stand-in for the bot's Python. $STUB is a folder of the test's: `calls.log` gets one line per
# call, `due` is what --due prints, `codes` holds the exit codes of the next sends (one a line,
# 0 when none is left), `offline` makes the "can Gmail be reached" probe fail.
FAKE_PYTHON = r"""#!/bin/bash
echo "$*" >> "$STUB/calls.log"
if [ "$1" = "-c" ]; then
  if [ -f "$STUB/offline" ]; then exit 1; fi
  exit 0
fi
if [ "$1" = "-" ]; then            # Python read from the script itself: the alert
  cat > /dev/null
  echo "alert $2 $3" >> "$STUB/alerts.log"
  exit 0
fi
case " $* " in
  *" --due "*) cat "$STUB/due" 2>/dev/null; exit 0 ;;
  *" --count-attempt "*)
    if [ ! -f "$STUB/count_writes_nothing" ]; then echo "attempt $(date +%s%N) $RANDOM" >> .last_sent.json; fi
    exit 0 ;;
esac
echo "$3" >> "$STUB/sends.log"     # market_recap.py --session NAME ...
if [ -f .sent_news.json ]; then echo "story $RANDOM" >> .sent_news.json; fi
if [ -s "$STUB/codes" ]; then
  CODE="$(head -n 1 "$STUB/codes")"
  tail -n +2 "$STUB/codes" > "$STUB/codes.rest"
  mv "$STUB/codes.rest" "$STUB/codes"
  exit "$CODE"
fi
exit 0
"""


def executable(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)


def lines(path):
    return path.read_text(encoding="utf-8").splitlines() if path.exists() else []


# ----------------------------- the Mac job ----------------------------------


class MacJob:
    """`mac/run_due.sh` copied to a folder shaped like the one install.sh makes."""

    def __init__(self, tmp_path):
        self.run_dir = tmp_path / "Library" / "Application Support" / "market-recap-bot"      # a space, as on a Mac
        self.stub, self.home, self.tmp = tmp_path / "stub", tmp_path / "home", tmp_path / "tmp"
        for folder in (self.run_dir, self.stub, self.home, self.tmp):
            folder.mkdir(parents=True)
        shutil.copy(ROOT / "mac" / "run_due.sh", self.run_dir / "run_due.sh")
        executable(self.run_dir / ".venv" / "bin" / "python", FAKE_PYTHON)
        executable(tmp_path / "bin" / "sleep", "#!/bin/bash\nexit 0\n")
        self.env = {"HOME": str(self.home), "TMPDIR": str(self.tmp), "STUB": str(self.stub),
                    "PATH": f"{tmp_path / 'bin'}{os.pathsep}{os.environ['PATH']}"}

    def run(self, due="us", codes=()):
        (self.stub / "due").write_text(due + "\n" if due else "")
        (self.stub / "codes").write_text("".join(f"{c}\n" for c in codes))
        done = subprocess.run(["bash", str(self.run_dir / "run_due.sh")], env=self.env, cwd=str(self.home),
                              capture_output=True, text=True, timeout=60)
        assert done.returncode == 0, done.stderr           # the job itself always ends quietly
        return self

    @property
    def sends(self):
        return lines(self.stub / "sends.log")

    @property
    def alerts(self):
        return lines(self.stub / "alerts.log")

    @property
    def log(self):
        return "\n".join(lines(self.home / "Library" / "Logs" / "market-recap-bot.log"))

    def wait_until(self, note=None):
        """Seconds from now to the time written in the "leave it alone until" note, or None."""
        note = note or self.run_dir / ".retry_after"
        return int(note.read_text()) - time.time() if note.is_file() else None


@pytest.fixture
def mac(tmp_path):
    return MacJob(tmp_path)


def test_nothing_due_nothing_done(mac):
    mac.run(due="")
    assert mac.sends == [] and mac.alerts == [] and mac.log == ""
    assert lines(mac.stub / "calls.log") == ["market_recap.py --due"]
    assert (mac.run_dir / ".last_check").is_file()                         # the heartbeat status.sh shows


def test_a_recap_that_is_due_is_sent_once(mac):
    mac.run(due="us")
    assert mac.sends == ["us"] and mac.alerts == [] and mac.wait_until() is None
    assert "sending the us recap" in mac.log and "us recap sent" in mac.log
    mac.run(due="europe us")
    assert mac.sends == ["us", "europe", "us"]


def test_three_failed_attempts_then_an_alert_and_half_an_hour(mac):
    mac.run(due="us", codes=[1, 1, 1])
    assert mac.sends == ["us"] * 3 and mac.alerts == ["alert us send"]
    assert "us recap FAILED after 3 attempts" in mac.log
    assert 1700 < mac.wait_until() <= 1800
    mac.run(due="us")                                    # a minute later: the slot is left alone
    assert mac.sends == ["us"] * 3 and mac.alerts == ["alert us send"]


def test_a_second_attempt_that_works_is_the_end_of_it(mac):
    mac.run(due="us", codes=[1, 0])
    assert mac.sends == ["us", "us"] and mac.alerts == [] and mac.wait_until() is None


def test_after_a_recap_that_could_not_be_recorded_nothing_is_tried_again(mac):
    """Exit code 4: the recap went out. The loop used to run the bot again on any failure, which
    would have sent it a second and a third time."""
    assert m.EXIT_SENT_NOT_RECORDED == 4
    mac.run(due="us", codes=[4])
    assert mac.sends == ["us"]
    assert mac.alerts == ["alert us unrecorded"] and "sent, but that could not be recorded" in mac.log
    assert 43000 < mac.wait_until() <= 43200             # longer than the 10 hours a recap may be late
    mac.run(due="us")
    assert mac.sends == ["us"]


def test_when_the_bot_cannot_write_its_record_there_is_one_alert_not_one_a_minute(mac):
    """Exit code 3: nothing was sent. Another try cannot help, and the job starts every minute."""
    assert m.EXIT_NOT_SENT_NO_RECORD == 3 and m.MAX_LATE_HOURS["us"] * 3600 < 43200
    for minute in range(5):
        mac.run(due="us", codes=[3])
    assert mac.sends == ["us"]                           # asked once, then left alone
    assert mac.alerts == ["alert us norecord"] and "NOT sent: the bot cannot write its record" in mac.log
    assert 43000 < mac.wait_until() <= 43200


def test_the_note_goes_to_the_temporary_folder_when_the_bots_own_cannot_be_written(mac):
    (mac.run_dir / ".retry_after").mkdir()               # nothing can be written over a folder
    mac.run(due="us", codes=[3])
    assert mac.alerts == ["alert us norecord"]
    assert 43000 < mac.wait_until(mac.tmp / "market-recap-bot.retry_after") <= 43200
    mac.run(due="us", codes=[3])
    assert mac.sends == ["us"] and mac.alerts == ["alert us norecord"]


def test_with_nowhere_to_write_the_note_no_alert_is_sent(mac):
    """An alert the job cannot remember sending would be sent again every minute."""
    (mac.run_dir / ".retry_after").mkdir()
    mac.env["TMPDIR"] = str(mac.tmp / "no-such-folder")
    mac.run(due="us", codes=[3])
    mac.run(due="us", codes=[3])
    assert mac.alerts == [] and mac.sends == ["us", "us"]          # each minute asks the bot once; nothing is sent
    assert "no alert email is sent" in mac.log


def test_without_a_network_nothing_is_tried_and_no_attempt_is_used(mac):
    (mac.stub / "offline").write_text("")
    mac.run(due="us")
    assert mac.sends == [] and mac.alerts == [] and "Gmail cannot be reached" in mac.log
    (mac.stub / "offline").unlink()
    mac.run(due="us")
    assert mac.sends == ["us"]


def test_a_success_clears_the_note(mac):
    mac.run(due="us", codes=[1, 1, 1])
    assert mac.wait_until() is not None
    (mac.run_dir / ".retry_after").write_text(str(int(time.time()) - 5))       # the half hour is over
    mac.run(due="us")
    assert mac.sends == ["us"] * 4 and mac.wait_until() is None


# ----------------------------- the workflow's steps --------------------------


def step_script(name):
    """The `run:` block of the step with this name in recap.yml."""
    rows = WORKFLOW.splitlines()
    first = next(k for k, row in enumerate(rows) if row.strip() == f"- name: {name}")
    start = next(k for k in range(first, len(rows)) if rows[k].strip() == "run: |")
    indent = len(rows[start]) - len(rows[start].lstrip()) + 2
    body = []
    for row in rows[start + 1:]:
        if row.strip() and len(row) - len(row.lstrip()) < indent:
            break
        body.append(row[indent:])
    return "\n".join(body) + "\n"


class Runner:
    """A checkout of a repository whose "GitHub" is a folder next to it."""

    def __init__(self, tmp_path):
        self.tmp, self.stub = tmp_path, tmp_path / "stub"
        self.origin, self.work = tmp_path / "origin.git", tmp_path / "work"
        self.stub.mkdir()
        (tmp_path / "home").mkdir()
        executable(tmp_path / "bin" / "python", FAKE_PYTHON)
        executable(tmp_path / "bin" / "sleep", "#!/bin/bash\nexit 0\n")
        self.env = {"HOME": str(tmp_path / "home"), "STUB": str(self.stub), "GIT_CONFIG_GLOBAL": os.devnull,
                    "GIT_CONFIG_SYSTEM": os.devnull, "GIT_TERMINAL_PROMPT": "0",
                    "PATH": f"{tmp_path / 'bin'}{os.pathsep}{os.environ['PATH']}"}
        self.git("init", "-q", "--bare", str(self.origin), cwd=tmp_path)
        self.git("symbolic-ref", "HEAD", "refs/heads/main", cwd=self.origin)
        self.git("clone", "-q", str(self.origin), str(self.work), cwd=tmp_path)
        (self.work / ".last_sent.json").write_text("{}\n")
        (self.work / ".sent_news.json").write_text("{}\n")
        self.git("checkout", "-q", "-b", "main")
        self.git("add", ".last_sent.json", ".sent_news.json")
        self.git("-c", "user.name=test", "-c", "user.email=test@example.test", "commit", "-q", "-m", "start")
        self.git("push", "-q", "-u", "origin", "main")

    def git(self, *args, cwd=None):
        done = subprocess.run(["git", *args], cwd=str(cwd or self.work), env=self.env, capture_output=True, text=True)
        assert done.returncode == 0, done.stderr
        return done.stdout

    def refuse_pushes(self):
        executable(self.origin / "hooks" / "pre-receive", "#!/bin/sh\necho 'protected branch' >&2\nexit 1\n")

    def step(self, name, sessions="us", codes=()):
        (self.stub / "codes").write_text("".join(f"{c}\n" for c in codes))
        script = self.tmp / "step.sh"
        script.write_text(step_script(name), encoding="utf-8")
        return subprocess.run(["bash", "-e", str(script)], cwd=str(self.work), env=dict(self.env, SESSIONS=sessions),
                              capture_output=True, text=True, timeout=120)

    @property
    def sends(self):
        return lines(self.stub / "sends.log")

    @property
    def pushed(self):
        """Subjects of the commits GitHub's copy of main holds, newest first."""
        return self.git("log", "--format=%s", "main", cwd=self.origin).splitlines()


@pytest.fixture
def runner(tmp_path):
    return Runner(tmp_path)


SEND, PERSIST = "Send recap (with retries)", "Persist state"


def test_the_step_scripts_are_found_in_the_workflow():
    send = step_script(SEND)
    assert send.startswith("git config user.name") and send.rstrip().endswith("done")
    assert "--count-attempt" in send and "--attempt-counted" in send and "${{" not in send
    assert step_script(PERSIST).startswith("git config user.name") and "${{" not in step_script(PERSIST)


def test_the_attempt_is_pushed_before_the_recap_is_sent(runner):
    done = runner.step(SEND)
    assert done.returncode == 0, done.stderr
    assert runner.sends == ["us"]
    assert runner.pushed == ["state: attempt at the us recap [skip ci]", "start"]
    order = lines(runner.stub / "calls.log")
    assert order == ["market_recap.py --session us --count-attempt", "market_recap.py --session us --attempt-counted"]
    done = runner.step(PERSIST)                          # then what was sent
    assert done.returncode == 0, done.stderr
    assert runner.pushed[0] == "state: update sent-news de-dup [skip ci]" and len(runner.pushed) == 3


def test_when_the_repository_refuses_the_record_nothing_is_sent(runner):
    """A branch protected against the workflow's push. The recap went out all the same, could not be
    recorded, and the next poll started from the old record: one recap per poll."""
    runner.refuse_pushes()
    for poll in range(3):
        done = runner.step(SEND)
        assert done.returncode != 0 and "nothing is sent" in done.stdout
        runner.git("reset", "-q", "--hard", "origin/main")       # the next poll is a fresh checkout
    assert runner.sends == [] and runner.pushed == ["start"]


def test_an_attempt_that_left_no_mark_in_the_record_is_not_taken_as_recorded(runner):
    """Nothing to commit used to count as "saved": the send would then go ahead on an unproven push."""
    (runner.stub / "count_writes_nothing").write_text("")
    done = runner.step(SEND)
    assert done.returncode != 0 and "nothing is sent" in done.stdout
    assert runner.sends == [] and runner.pushed == ["start"]


def test_only_the_slot_record_is_needed_to_count_an_attempt(runner):
    """A repository that does not hold the list of sent stories yet (it is written by the first send)."""
    runner.git("rm", "-q", ".sent_news.json")
    runner.git("-c", "user.name=test", "-c", "user.email=test@example.test", "commit", "-q", "-m", "no stories yet")
    runner.git("push", "-q")
    done = runner.step(SEND)
    assert done.returncode == 0, done.stderr
    assert runner.sends == ["us"] and runner.pushed[0] == "state: attempt at the us recap [skip ci]"


def test_the_final_record_is_kept_when_there_is_no_list_of_stories_yet(runner):
    runner.git("rm", "-q", ".sent_news.json")
    runner.git("-c", "user.name=test", "-c", "user.email=test@example.test", "commit", "-q", "-m", "no stories yet")
    runner.git("push", "-q")
    (runner.work / ".last_sent.json").write_text('{"sent": {"us": "x"}}\n')
    done = runner.step(PERSIST)
    assert done.returncode == 0, done.stderr
    assert runner.pushed[0] == "state: update sent-news de-dup [skip ci]"
    done = runner.step(PERSIST)                          # and with nothing new, nothing is committed
    assert done.returncode == 0 and "No state change to commit." in done.stdout and len(runner.pushed) == 3


def test_both_sessions_are_sent_when_both_are_due(runner):
    done = runner.step(SEND, sessions="europe us")
    assert done.returncode == 0, done.stderr
    assert runner.sends == ["europe", "us"]
    assert runner.pushed[:2] == ["state: attempt at the us recap [skip ci]", "state: attempt at the europe recap [skip ci]"]


def test_three_failed_sends_are_three_counted_attempts_and_a_failed_step(runner):
    done = runner.step(SEND, codes=[1, 1, 1])
    assert done.returncode != 0
    assert runner.sends == ["us"] * 3
    assert runner.pushed.count("state: attempt at the us recap [skip ci]") == 3


def test_a_send_that_works_at_the_second_attempt(runner):
    done = runner.step(SEND, codes=[1, 0])
    assert done.returncode == 0, done.stderr
    assert runner.sends == ["us", "us"]


@pytest.mark.parametrize("code", [3, 4])
def test_the_step_does_not_run_the_bot_again_after_its_two_record_codes(runner, code):
    done = runner.step(SEND, codes=[code])
    assert done.returncode != 0
    assert runner.sends == ["us"]                        # after 4 another run would send the recap twice


def test_a_record_that_cannot_be_pushed_afterwards_fails_the_step(runner):
    assert runner.step(SEND).returncode == 0
    runner.refuse_pushes()
    done = runner.step(PERSIST)
    assert done.returncode != 0 and "could not be pushed" in done.stdout
    assert runner.pushed[0] == "state: attempt at the us recap [skip ci]"


def test_the_record_is_pushed_after_another_push_got_in_first(runner):
    """Someone pushed to main while the job ran: the record is rebased on it, not lost."""
    other = runner.tmp / "other"
    runner.git("clone", "-q", str(runner.origin), str(other), cwd=runner.tmp)
    (other / "note.txt").write_text("x\n")
    runner.git("add", "note.txt", cwd=other)
    runner.git("-c", "user.name=test", "-c", "user.email=test@example.test", "commit", "-q", "-m", "someone else", cwd=other)
    runner.git("push", "-q", "origin", "HEAD:main", cwd=other)
    done = runner.step(SEND)
    assert done.returncode == 0, done.stderr
    assert runner.sends == ["us"]
    assert runner.pushed[:2] == ["state: attempt at the us recap [skip ci]", "someone else"]
