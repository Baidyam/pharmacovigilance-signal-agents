"""Streamlit app: `pv-ui` starts it."""

from pathlib import Path


def main() -> None:
    import os
    import sys

    from streamlit.web import cli

    from pv_agents import config

    # Streamlit reads its theme from .streamlit/config.toml in the working folder
    os.chdir(config.PROJECT_ROOT)
    sys.argv = ["streamlit", "run", str(Path(__file__).with_name("app.py")), *sys.argv[1:]]
    sys.exit(cli.main())
