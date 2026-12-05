"""Start here: make a part list from a PDF drawing, or from every PDF in a folder. See README.md.

    python parts_list.py "D:/drawings"
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "src"))

from drawing_parts.run_folder import main  # noqa: E402

main()
