import os
from pathlib import Path
import subprocess
import tempfile
import unittest


SCRIPT = Path(__file__).resolve().parents[1] / "scripts/sync-upstream.sh"


class UpstreamSyncTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.upstream = self.root / "upstream"
        self.origin = self.root / "origin.git"
        self.fork = self.root / "fork"
        self.upstream.mkdir()
        self.git(self.upstream, "init", "-b", "main")
        self.identity(self.upstream)
        self.write(self.upstream / "source.txt", "original\n")
        self.write(self.upstream / "SBU_DU/old.report", "old\n")
        self.git(self.upstream, "add", ".")
        self.git(self.upstream, "commit", "-m", "baseline")
        self.baseline = self.git(self.upstream, "rev-parse", "HEAD")
        self.git(self.root, "clone", "--bare", str(self.upstream), str(self.origin))
        self.git(self.root, "clone", str(self.origin), str(self.fork))
        self.identity(self.fork)
        self.write(self.fork / ".github/upstream-sync-base", self.baseline + "\n")
        self.git(self.fork, "add", ".")
        self.git(self.fork, "commit", "-m", "record baseline")
        self.git(self.fork, "push", "origin", "main")
        bin_dir = self.root / "bin"
        bin_dir.mkdir()
        gh = bin_dir / "gh"
        gh.write_text("""#!/bin/sh
case "$*" in
  *repos/test/upstream*) printf '%s\\n' main ;;
  *requested_reviewers*) : ;;
  *'--method POST'*) printf '%s\\n' '{"number":1,"html_url":"https://example.test/pr/1"}' ;;
  *) : ;;
esac
""")
        gh.chmod(0o755)
        self.env = os.environ.copy()
        self.env.update(PATH=str(bin_dir) + os.pathsep + self.env["PATH"],
                        REPO="test/fork", UPSTREAM="test/upstream", BASE="main",
                        REVIEWER="reviewer", UPSTREAM_URL=str(self.upstream))

    def git(self, cwd, *args):
        return subprocess.run(["git", *args], cwd=cwd, text=True, check=True,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE).stdout.strip()

    def identity(self, cwd):
        self.git(cwd, "config", "user.name", "Test User")
        self.git(cwd, "config", "user.email", "test@example.com")

    def write(self, path, content):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content)

    def sync(self, check=True):
        return subprocess.run(["bash", str(SCRIPT)], cwd=self.fork, env=self.env,
                              text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                              check=check)

    def test_ignores_report_only_changes(self):
        self.write(self.upstream / "SBU_DU/new.report", "new\n")
        self.git(self.upstream, "add", ".")
        self.git(self.upstream, "commit", "-m", "report")
        result = self.sync()
        self.assertIn("No upstream source changes", result.stdout)
        self.assertEqual(self.git(self.fork, "branch", "--show-current"), "main")

    def test_source_changes_survive_upstream_history_rewrite(self):
        self.write(self.upstream / "source.txt", "first change\n")
        self.git(self.upstream, "commit", "-am", "change")
        first = self.git(self.upstream, "rev-parse", "HEAD")
        self.sync()
        self.assertEqual((self.fork / "source.txt").read_text(), "first change\n")
        self.assertEqual((self.fork / ".github/upstream-sync-base").read_text().strip(), first)
        self.git(self.fork, "switch", "main")
        self.git(self.fork, "merge", "--ff-only", "upstream-sync/" + first)
        self.git(self.fork, "push", "origin", "main")
        self.git(self.upstream, "checkout", "--orphan", "rewritten")
        self.write(self.upstream / "source.txt", "second change\n")
        self.git(self.upstream, "add", ".")
        self.git(self.upstream, "commit", "-m", "rewritten upstream")
        self.git(self.upstream, "branch", "-M", "main")
        self.sync()
        self.assertEqual((self.fork / "source.txt").read_text(), "second change\n")

    def test_conflicts_do_not_publish_a_branch(self):
        self.write(self.fork / "source.txt", "local change\n")
        self.git(self.fork, "commit", "-am", "local")
        self.write(self.upstream / "source.txt", "upstream change\n")
        self.git(self.upstream, "commit", "-am", "upstream")
        result = self.sync(check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("conflict", result.stderr)
        self.assertEqual(self.git(self.fork, "ls-remote", "--heads", "origin",
                                  "refs/heads/upstream-sync/*"), "")


if __name__ == "__main__":
    unittest.main()
