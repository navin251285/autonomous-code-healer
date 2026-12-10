"""Git operations. The healer never edits the user's checkout directly.

- Each attempt gets its own worktree on a new `heal/...` branch.
- The live checkout is a detached worktree at the last good commit.
"""
import shutil
import uuid
from pathlib import Path

from .publish_guard import check_publication
from .shell import run


class GitError(RuntimeError):
    pass


def parse_author(text):
    name, _, email = text.partition("<")
    return name.strip() or "code-healer", email.rstrip(">").strip() or "healer@localhost"


class Repo:
    def __init__(self, path, author="code-healer <healer@localhost>"):
        self.path = Path(path)
        self.author_name, self.author_email = parse_author(author)

    def _git(self, *args, cwd=None):
        r = run(["git", *args], cwd=cwd or self.path, timeout=120)
        if r.code != 0:
            raise GitError(f"git {' '.join(args[:2])} failed: {r.output.strip()[-800:]}")
        return r.output

    def publication_problems(self, branch):
        """Checks on the branch's last commit before it leaves this machine."""
        paths = self._git("show", "--format=", "--name-only", branch).split()
        added = self._git("show", "--format=", "--unified=0", "--no-color", branch)
        added_text = "\n".join(l[1:] for l in added.splitlines() if l.startswith("+") and not l.startswith("+++"))
        metadata = self._git("log", "-1", "--format=%an <%ae>%n%cn <%ce>%n%B", branch)
        return check_publication(paths, added_text, metadata)

    def push_branch(self, branch, remote="origin"):
        """Push one branch to the remote. Returns (ok, message) and never raises."""
        try:
            problems = self.publication_problems(branch)
        except GitError as exc:
            return False, f"blocked: could not inspect the branch ({exc})"
        if problems:
            return False, "blocked before push: " + "; ".join(sorted(set(problems)))
        r = run(["git", "push", remote, f"{branch}:{branch}"], cwd=self.path, timeout=180)
        return r.code == 0, r.output.strip()[-400:]

    def head(self, ref="HEAD"):
        return self._git("rev-parse", ref).strip()

    def ensure_live(self, path, sha):
        """Make `path` a detached worktree at `sha`, creating it if needed."""
        path = Path(path)
        self._git("worktree", "prune")  # drop registrations whose folder was deleted
        if path.exists():
            self._git("checkout", "--detach", "-f", sha, cwd=path)
            return
        path.parent.mkdir(parents=True, exist_ok=True)
        self._git("worktree", "add", "--detach", str(path), sha)

    def checkout(self, path, sha):
        self._git("checkout", "--detach", "-f", sha, cwd=path)

    def add_worktree(self, path, branch, base):
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        self._git("worktree", "add", "-b", branch, str(path), base)

    def detached_worktree(self, path, sha):
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        self._git("worktree", "add", "--detach", str(path), sha)

    def drop_worktree(self, path):
        path = Path(path)
        try:
            self._git("worktree", "remove", "--force", str(path))
        except GitError:
            shutil.rmtree(path, ignore_errors=True)
        self._git("worktree", "prune")

    def commit_diff(self, wt, diff_text, message, files, scratch_dir):
        """Apply a unified diff in `wt`, commit only the listed files, return the new sha."""
        scratch_dir = Path(scratch_dir)
        scratch_dir.mkdir(parents=True, exist_ok=True)
        patch = scratch_dir / f"{uuid.uuid4().hex}.patch"
        patch.write_text(diff_text)
        try:
            # --recount fixes hunk line counts the model got wrong; the content must still match.
            self._git("apply", "--recount", "--check", str(patch), cwd=wt)
            self._git("apply", "--recount", str(patch), cwd=wt)
        finally:
            patch.unlink(missing_ok=True)
        self._git("add", "--", *files, cwd=wt)
        self._git(
            "-c", f"user.name={self.author_name}",
            "-c", f"user.email={self.author_email}",
            "commit", "-q", "-m", message, cwd=wt,
        )
        return self._git("rev-parse", "HEAD", cwd=wt).strip()
