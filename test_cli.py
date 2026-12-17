import subprocess
import sys
import unittest
from pathlib import Path

import git_safe_clean as tool


class Checks(unittest.TestCase):
    def test_help(self):
        out = subprocess.check_output([sys.executable, tool.__file__, "--help"])
        self.assertIn(b"--help", out)

    def test_real_repository(self):
        here = Path(__file__).resolve().parent
        if not (here / ".git").exists():
            self.skipTest("需要 Git 工作目录")
        row = tool.inspect(here)
        self.assertNotIn("error", row)
        self.assertEqual(row["remote"], "未核验")
        self.assertGreaterEqual(row["worktrees"], 1)
