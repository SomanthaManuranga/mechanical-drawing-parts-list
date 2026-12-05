"""The local web server: a JSON API over the pipeline's results, and the built web page.

It listens on 127.0.0.1 only, so nothing outside this computer can reach it.
"""
from __future__ import annotations

import logging
import re
from datetime import datetime
from pathlib import Path

from flask import Flask, Response, jsonify, request, send_file, send_from_directory

from . import APP_DIR, APP_VERSION
from .export import write_export
from .reader import Jobs, Reader, ReaderError, api_key_set
from .settings import Settings
from .sheets import Sheets
from .sources import PdfIndex, describe_source, list_drawings, load_run
from .store import ReviewError, ReviewStore, added_parts, row_state

log = logging.getLogger(__name__)
WEB_DIST = APP_DIR / "web" / "dist"


class Workspace:
    """Reviews joined with the readings they are about."""

    def __init__(self, settings: Settings):
        self.settings = settings
        self.store = ReviewStore(settings)
        self.pdfs = PdfIndex(settings)
        self.sheets = Sheets(settings)
        self.jobs = Jobs()
        self.reader = Reader(settings, self.jobs)

    def user(self) -> str:
        return self.settings.load()["user"]

    @staticmethod
    def sheet_key(drawing: dict) -> str:
        """Geometry and pictures are kept per drawing file and reading run."""
        base = drawing.get("hash") or re.sub(r"\W+", "_", drawing["name"])[:40]
        return f"{base}_{drawing['run']}"

    def drawing(self, review: dict, index: int) -> dict:
        try:
            pinned = review["drawings"][index]
        except (IndexError, TypeError):
            raise ReviewError("No such drawing in this review") from None
        d = load_run(Path(review["source"]), pinned["name"], pinned["run"])
        pdf, matched = self.pdfs.find(d["hash"], d["name"])
        d["pdf"], d["pdf_matched_by"] = (str(pdf) if pdf else ""), matched
        d["key"] = self.sheet_key(d)
        d["index"] = index
        return d

    def detail(self, review: dict, start_geometry: bool = True) -> dict:
        events_by_row: dict[tuple, list] = {}
        for e in review["events"]:
            events_by_row.setdefault((e["drawing"], e["pos"]), []).append(e)
        drawings = []
        for i in range(len(review["drawings"])):
            d = self.drawing(review, i)
            for row in d["rows"]:
                row["state"] = row_state(row, events_by_row.get((d["name"], row["Pos"]), []))
            d["added"] = added_view(review, d)
            if d["pdf"]:
                d["geometry"] = self.sheets.request(d["key"], Path(d["pdf"]), d["rows"]) if start_geometry else self.sheets.status(d["key"])
            else:
                d["geometry"] = {"status": "no pdf"}
            drawings.append(d)
        return {**{k: v for k, v in review.items() if k != "events"}, "events": review["events"], "drawings": drawings,
                "progress": _progress(drawings)}


def added_view(review: dict, drawing: dict) -> list[dict]:
    """The parts a person added to this drawing, numbered on after the reading's last item. They are not rows of the
    reading: they come from the review file, with who added them and when."""
    last = max((r["Pos"] for r in drawing["rows"] if isinstance(r.get("Pos"), int)), default=0)
    return [{"id": p["id"], "item": last + n, "values": p["values"], "place": p.get("place"), "at": p["at"], "by": p["by"],
             "edited": p.get("edited")}
            for n, p in enumerate(added_parts(review, drawing["name"]), start=1)]


def _progress(drawings: list[dict]) -> dict:
    statuses = [r["state"]["status"] for d in drawings for r in d["rows"]]
    return {"rows": len(statuses), "open": statuses.count("open"), "confirmed": statuses.count("confirmed"),
            "corrected": statuses.count("corrected"), "rejected": statuses.count("rejected")}


def create_app(settings: Settings | None = None) -> Flask:
    settings = settings or Settings()
    ws = Workspace(settings)
    app = Flask(__name__, static_folder=None)
    app.config["MAX_CONTENT_LENGTH"] = 200 * 1024 * 1024
    app.config["workspace"] = ws

    @app.errorhandler(ReviewError)
    @app.errorhandler(ReaderError)
    def _known(exc):
        return jsonify(error=str(exc)), 400

    @app.errorhandler(FileNotFoundError)
    def _missing(exc):
        return jsonify(error=str(exc)), 404

    @app.after_request
    def _headers(resp: Response):
        # Everything is served from here; nothing may be loaded from elsewhere.
        resp.headers["Content-Security-Policy"] = ("default-src 'self'; img-src 'self' data: blob:; style-src 'self' 'unsafe-inline'; "
                                                   "font-src 'self' data:; connect-src 'self'; frame-ancestors 'self'")
        resp.headers["X-Content-Type-Options"] = "nosniff"
        resp.headers["Referrer-Policy"] = "no-referrer"
        return resp

    # ---- status and settings
    @app.get("/api/status")
    def status():
        return jsonify(version=APP_VERSION, api_key_set=api_key_set(), user=ws.user(), data_dir=str(settings.data_dir),
                       built=WEB_DIST.exists())

    @app.post("/api/settings")
    def save_settings():
        body = request.get_json(force=True) or {}
        values = settings.save({k: body[k] for k in ("user",) if k in body})
        return jsonify(user=values["user"])

    # ---- results folders
    @app.get("/api/sources")
    def sources():
        out = []
        for s in settings.sources():
            d = describe_source(s)
            if Path(s).resolve() == settings.app_readings.resolve():
                d["name"] = "Read in this app"
            out.append(d)
        return jsonify(sources=out)

    @app.post("/api/sources")
    def add_source():
        path = Path(str((request.get_json(force=True) or {}).get("path", "")).strip().strip('"'))
        if not path.is_dir() or not (path / "readings").is_dir() and path.name != "readings":
            raise ReviewError("That folder holds no pipeline results (it needs a 'readings' folder)")
        extra = settings.load()["extra_sources"]
        if str(path) not in extra:
            settings.save({"extra_sources": [*extra, str(path)]})
        return jsonify(source=describe_source(path))

    @app.get("/api/sources/drawings")
    def source_drawings():
        path = Path(request.args.get("path", ""))
        _known_source(path)
        return jsonify(drawings=list_drawings(path))

    def _known_source(path: Path) -> None:
        known = {str(Path(s).resolve()).lower() for s in settings.sources()}
        if str(path.resolve()).lower() not in known:
            raise ReviewError("Add the folder first")

    # ---- reviews
    @app.get("/api/reviews")
    def reviews():
        out = []
        for r in ws.store.list():
            decided = {(e["drawing"], e["pos"]) for e in r["events"]}
            out.append({"id": r["id"], "title": r["title"], "source": r["source"], "created": r["created"], "updated": r["updated"],
                        "drawings": len(r["drawings"]), "decided": len(decided), "events": len(r["events"]),
                        "rows": r.get("rows_total"), "added": sum(not p.get("removed") for p in r.get("added") or [])})
        return jsonify(reviews=out)

    @app.post("/api/reviews")
    def create_review():
        body = request.get_json(force=True) or {}
        source = Path(str(body.get("source", "")))
        _known_source(source)
        wanted = set(body.get("drawings") or [])
        available = list_drawings(source)
        chosen = [d for d in available if not wanted or d["name"] in wanted]
        review = ws.store.create(str(source), chosen, body.get("title", ""), ws.user())
        return jsonify(id=review["id"])

    @app.get("/api/reviews/<review_id>")
    def review_detail(review_id):
        return jsonify(ws.detail(ws.store.get(review_id)))

    @app.patch("/api/reviews/<review_id>")
    def rename_review(review_id):
        ws.store.rename(review_id, str((request.get_json(force=True) or {}).get("title", "")))
        return jsonify(ok=True)

    @app.delete("/api/reviews/<review_id>")
    def remove_review(review_id):
        ws.store.remove(review_id)
        return jsonify(ok=True)

    @app.post("/api/reviews/<review_id>/restore")
    def restore_review(review_id):
        ws.store.restore(review_id)
        return jsonify(ok=True)

    @app.post("/api/reviews/<review_id>/decisions")
    def decide(review_id):
        body = request.get_json(force=True) or {}
        review = ws.store.get(review_id)
        index = next((i for i, d in enumerate(review["drawings"]) if d["name"] == body.get("drawing")), None)
        if index is None:
            raise ReviewError("That drawing isn't in this review")
        d = ws.drawing(review, index)
        row = next((r for r in d["rows"] if r["Pos"] == body.get("pos")), None)
        if row is None:
            raise ReviewError("No such row")
        ws.store.decide(review_id, d["name"], row["Pos"], str(body.get("action", "")), ws.user(), row,
                        body.get("changes") or {}, str(body.get("note") or ""))
        events = [e for e in ws.store.get(review_id)["events"] if e["drawing"] == d["name"] and e["pos"] == row["Pos"]]
        return jsonify(state=row_state(row, events))

    # ---- parts a person adds by hand (the reader missed them); kept apart from the reading
    def _added_now(review_id: str, drawing: str):
        review = ws.store.get(review_id)
        index = next((i for i, d in enumerate(review["drawings"]) if d["name"] == drawing), None)
        if index is None:
            raise ReviewError("That drawing isn't in this review")
        return jsonify(added=added_view(review, ws.drawing(review, index)))

    @app.post("/api/reviews/<review_id>/added")
    def add_part(review_id):
        body = request.get_json(force=True) or {}
        part = ws.store.add_part(review_id, str(body.get("drawing", "")), ws.user(), body.get("values") or {}, body.get("place"))
        return _added_now(review_id, part["drawing"])

    @app.patch("/api/reviews/<review_id>/added/<part_id>")
    def edit_part(review_id, part_id):
        body = request.get_json(force=True) or {}
        more = {"place": body["place"]} if "place" in body else {}
        part = ws.store.edit_part(review_id, part_id, ws.user(), body.get("values"), **more)
        return _added_now(review_id, part["drawing"])

    @app.delete("/api/reviews/<review_id>/added/<part_id>")
    def remove_part(review_id, part_id):
        return _added_now(review_id, ws.store.remove_part(review_id, part_id, ws.user())["drawing"])

    @app.post("/api/reviews/<review_id>/added/<part_id>/restore")
    def restore_part(review_id, part_id):
        return _added_now(review_id, ws.store.restore_part(review_id, part_id, ws.user())["drawing"])

    @app.get("/api/reviews/<review_id>/drawings/<int:index>/geometry")
    def geometry(review_id, index):
        d = ws.drawing(ws.store.get(review_id), index)
        if not d["pdf"]:
            return jsonify(status="no pdf")
        state = ws.sheets.request(d["key"], Path(d["pdf"]), d["rows"])
        if state["status"] != "ready":
            return jsonify(state), 202
        return jsonify(status="ready", **ws.sheets.get(d["key"]))

    @app.get("/api/reviews/<review_id>/drawings/<int:index>/page/<int:page>.png")
    def page_png(review_id, index, page):
        d = ws.drawing(ws.store.get(review_id), index)
        if not d["pdf"]:
            raise FileNotFoundError("The drawing's PDF wasn't found")
        data = ws.sheets.page_png(d["key"], Path(d["pdf"]), page, int(request.args.get("w", 2400)))
        return Response(data, mimetype="image/png", headers={"Cache-Control": "private, max-age=86400"})

    @app.get("/api/reviews/<review_id>/drawings/<int:index>/region.png")
    def region_png(review_id, index):
        d = ws.drawing(ws.store.get(review_id), index)
        if not d["pdf"]:
            raise FileNotFoundError("The drawing's PDF wasn't found")
        try:
            box = [float(request.args[k]) for k in ("x0", "y0", "x1", "y1")]
        except (KeyError, ValueError):
            raise ReviewError("Give the area as x0, y0, x1, y1") from None
        data = ws.sheets.region_png(Path(d["pdf"]), int(request.args.get("page", 0)), box, int(request.args.get("w", 900)))
        return Response(data, mimetype="image/png", headers={"Cache-Control": "private, max-age=86400"})

    @app.get("/api/reviews/<review_id>/export.xlsx")
    def export(review_id):
        review = ws.store.get(review_id)
        detail = ws.detail(review, start_geometry=False)
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        safe = re.sub(r"[^\w.-]+", "_", review["title"])[:50].strip("_") or "review"
        path = settings.exports_dir / f"part_list_{safe}_{stamp}.xlsx"
        write_export(review, detail["drawings"], path, ws.user())
        return send_file(path, as_attachment=True, download_name=path.name,
                         mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")

    # ---- reading a new drawing
    @app.post("/api/uploads")
    def upload():
        file = request.files.get("file")
        if file is None:
            raise ReaderError("Choose a PDF")
        return jsonify(ws.reader.save_upload(file.filename or "drawing.pdf", file.read()))

    @app.post("/api/uploads/<upload_id>/check")
    def check(upload_id):
        return jsonify(job=ws.reader.start_check(upload_id))

    @app.post("/api/uploads/<upload_id>/read")
    def read(upload_id):
        body = request.get_json(force=True) or {}
        confirmed = bool(body.get("confirm_send") or body.get("confirm_cost"))
        job = ws.reader.start_reading(upload_id, confirmed, int(body.get("readings", 1)), bool(body.get("read_anyway")))
        return jsonify(job=job)

    @app.post("/api/uploads/<upload_id>/agent")
    def read_agent(upload_id):
        return jsonify(job=ws.reader.start_agent(upload_id))

    @app.post("/api/uploads/<upload_id>/rules")
    def read_rules(upload_id):
        return jsonify(job=ws.reader.start_rules(upload_id))

    @app.get("/api/jobs/<job_id>")
    def job(job_id):
        found = ws.jobs.get(job_id)
        if not found:
            raise FileNotFoundError("Unknown job")
        return jsonify(found)

    # ---- the web page
    @app.get("/")
    @app.get("/<path:path>")
    def web(path: str = ""):
        if path.startswith("api/"):
            return jsonify(error="Not found"), 404
        if not WEB_DIST.exists():
            return Response("The web page isn't built yet. Run: npm --prefix app/web run build", 503, mimetype="text/plain")
        target = WEB_DIST / path
        if path and target.is_file():
            resp = send_from_directory(WEB_DIST, path)
            if path.startswith("assets/"):  # file names carry a content hash
                resp.headers["Cache-Control"] = "public, max-age=31536000, immutable"
            return resp
        resp = send_from_directory(WEB_DIST, "index.html")
        resp.headers["Cache-Control"] = "no-cache"  # so a rebuilt app is picked up at once
        return resp

    return app
