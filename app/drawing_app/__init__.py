"""Drawing Parts Inspector: a local app to inspect, review and export the pipeline's part lists.

Everything runs on this computer. A new drawing is read with the company's rules here; it goes to the Anthropic API
only when the user chooses to read it with Claude and confirms sending it.
"""
from __future__ import annotations

import sys
from pathlib import Path

APP_VERSION = "1.0.0"
APP_DIR = Path(__file__).resolve().parents[1]  # pipeline/app
PIPELINE_DIR = APP_DIR.parent  # pipeline
MECHVL_DIR = PIPELINE_DIR.parent

# The pipeline's own package, imported as it is (never copied).
if str(PIPELINE_DIR / "src") not in sys.path:
    sys.path.insert(0, str(PIPELINE_DIR / "src"))
