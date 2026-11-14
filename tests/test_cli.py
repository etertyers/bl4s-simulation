import subprocess
import sys


def test_help_works():
    r = subprocess.run([sys.executable, "-m", "bl4s", "--help"], capture_output=True, text=True)
    assert r.returncode == 0
    assert "run" in r.stdout and "sweep" in r.stdout and "analyse" in r.stdout
