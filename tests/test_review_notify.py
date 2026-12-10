import json
import sys

from healer.agent import Healer
from healer.repo import Repo
from tests.helpers import FIXTURE, free_port, git, http_get, make_git_copy, diff_for
from tests.test_e2e import FIXED_SHOP, FakeProposer, kinds, make_target


def test_fix_touching_a_review_path_is_held_not_promoted(tmp_path):
    src = make_git_copy(FIXTURE, tmp_path / "src")
    base = git(src, "rev-parse", "HEAD").strip()
    port = free_port()
    proposer = FakeProposer(lambda files, fb: diff_for("shop.py", files["shop.py"], FIXED_SHOP))
    target = make_target(tmp_path, src, port, review_paths=["shop.py"])
    healer = Healer(target, proposer)
    healer.start()
    try:
        assert http_get(port, "/divide?a=1&b=0")[0] == 500
        healer.tick()
        assert "review_required" in kinds(healer)
        assert "promoted" not in kinds(healer)
        assert healer.state["good_sha"] == base  # the live version did not change
        assert "heal/" in git(src, "branch", "--list", "heal/*")  # the fix waits on its branch
    finally:
        healer.stop()


def test_notifications_send_event_json_to_the_command(tmp_path):
    out = tmp_path / "events.txt"
    script = tmp_path / "notify.py"
    script.write_text("import sys\nopen(sys.argv[1], 'a').write(sys.stdin.read() + '\\n')\n")
    src = make_git_copy(FIXTURE, tmp_path / "src")
    target = make_target(tmp_path, src, free_port(), notify_cmd=[sys.executable, str(script), str(out)])
    healer = Healer(target, FakeProposer(lambda f, b: ""))
    healer._notify("incident_opened", incident="x-001", summary="boom")
    payload = json.loads(out.read_text().strip())
    assert payload == {"event": "incident_opened", "target": "shop", "incident": "x-001", "summary": "boom"}


def test_failing_notifier_is_recorded_and_does_not_raise(tmp_path):
    src = make_git_copy(FIXTURE, tmp_path / "src")
    target = make_target(tmp_path, src, free_port(), notify_cmd=["/no/such/command"])
    healer = Healer(target, FakeProposer(lambda f, b: ""))
    healer._notify("incident_opened", incident="x-002")
    assert "notify_failed" in kinds(healer)


def test_ensure_live_recovers_when_the_folder_was_deleted(tmp_path):
    import shutil
    src = make_git_copy(FIXTURE, tmp_path / "src")
    sha = git(src, "rev-parse", "HEAD").strip()
    live = tmp_path / "state" / "live"
    repo = Repo(src)
    repo.ensure_live(live, sha)
    shutil.rmtree(live)  # the state folder was lost; git still has the registration
    repo.ensure_live(live, sha)
    assert (live / "shop.py").exists()
