"""Test-only target: create a marker and exit; never loads robot libraries."""
import pathlib
import sys

pathlib.Path(sys.argv[1]).write_text('inert target executed', encoding='utf-8')
