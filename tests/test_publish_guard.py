from healer.publish_guard import check_publication
from healer.repo import Repo
from tests.helpers import FIXTURE, git, make_git_copy


def test_clean_change_passes():
    assert check_publication(["app.py"], "return a + b", "code-healer <healer@localhost>") == []


def test_env_file_and_dotfiles_are_blocked():
    problems = check_publication([".env", "config/.secrets"], "", "")
    assert any("dotfile in commit: .env" == p for p in problems)
    assert any("config/.secrets" in p for p in problems)


def test_key_files_are_blocked():
    assert check_publication(["keys/server.pem"], "", "")


def test_secret_in_added_lines_is_blocked_without_echoing_it():
    secret = "sk-ant-usr-" + "A" * 40
    problems = check_publication(["app.py"], f'KEY = "{secret}"', "")
    assert problems == ["possible Anthropic API key in added lines"]
    assert secret not in " ".join(problems)


def test_personal_email_is_blocked_but_placeholder_domains_are_not():
    assert check_publication(["app.py"], "", "Navin <person" + "@gmail.com>")
    assert check_publication(["app.py"], "", "code-healer <healer@localhost>") == []


def test_push_of_a_branch_with_an_env_file_is_refused(tmp_path):
    remote = tmp_path / "remote.git"
    git(tmp_path, "init", "--bare", "-q", str(remote))
    src = make_git_copy(FIXTURE, tmp_path / "src")
    git(src, "remote", "add", "origin", str(remote))
    git(src, "checkout", "-q", "-b", "heal/leak-a1")
    (src / ".env").write_text("ANTHROPIC_API_KEY=placeholder\n")
    git(src, "add", ".env")
    git(src, "-c", "user.name=t", "-c", "user.email=t@localhost", "commit", "-q", "-m", "leak")
    ok, detail = Repo(src).push_branch("heal/leak-a1")
    assert not ok and "dotfile" in detail
    assert "heal/leak-a1" not in git(tmp_path, "ls-remote", str(remote))


def test_attribution_address_is_allowed_but_other_addresses_are_not():
    assert check_publication(["app.py"], "", "Co-Authored-By: Claude <noreply@anthropic.com>") == []
    assert check_publication(["app.py"], "", "Contact: person" + "@anthropic.com")
