"""Start the Drawing Parts Inspector: python app/run.py  (then open http://127.0.0.1:8765)"""
from __future__ import annotations

import argparse
import logging
import sys
import threading
import webbrowser
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from drawing_app.server import create_app  # noqa: E402
from drawing_app.settings import Settings  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser(description="Drawing Parts Inspector, a local app for the pipeline's part lists.")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--no-browser", action="store_true", help="don't open the browser")
    parser.add_argument("--data", type=Path, help="folder for the app's own files (default: app/data)")
    args = parser.parse_args()
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(name)s: %(message)s")
    logging.getLogger("werkzeug").setLevel(logging.ERROR)
    sys.stdout.reconfigure(errors="replace")
    url = f"http://127.0.0.1:{args.port}"
    print(f"Drawing Parts Inspector is running at {url}  (close this window or press Ctrl+C to stop)")
    if not args.no_browser:
        threading.Timer(1.0, lambda: webbrowser.open(url)).start()
    create_app(Settings(args.data) if args.data else None).run(host="127.0.0.1", port=args.port, threaded=True, debug=False, use_reloader=False)


if __name__ == "__main__":
    main()
