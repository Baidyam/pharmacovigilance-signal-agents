"""Streamlit app: `pv-ui` starts it."""

from pathlib import Path


def main() -> None:
    import sys

    from streamlit.web import cli

    sys.argv = ["streamlit", "run", str(Path(__file__).with_name("app.py")), *sys.argv[1:]]
    sys.exit(cli.main())
