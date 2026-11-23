import subprocess
import sys
from pathlib import Path

APP = Path(__file__).with_name("app.py")


def streamlit_command(port: int = 8501, headless: bool = False) -> list[str]:
    return [sys.executable, "-m", "streamlit", "run", str(APP), "--server.port", str(port),
            "--server.headless", "true" if headless else "false", "--browser.gatherUsageStats", "false"]


def launch(port: int = 8501, headless: bool = False) -> int:
    try:
        import plotly  # noqa: F401
        import streamlit  # noqa: F401
    except ImportError as e:
        print(f"bl4s gui: {e.name} is not installed; run: micromamba env update -f environment.yml", file=sys.stderr)
        return 1
    return subprocess.call(streamlit_command(port, headless))
