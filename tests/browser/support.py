"""Shared set-up for the browser tests: the app on a free port, and Chromium from Playwright.

Playwright is a development dependency (requirements-dev.txt). Without it these tests are skipped, so
`python -m unittest discover -s tests -t .` still runs everywhere; CI runs them in their own job.
"""

import base64
import json
import shutil
import tempfile
import threading
import unittest
from pathlib import Path

from werkzeug.serving import WSGIRequestHandler, make_server

from app import create_app

try:
    from playwright.sync_api import sync_playwright
except ImportError:  # pragma: no cover - depends on the machine
    sync_playwright = None

ROOT = Path(__file__).resolve().parents[2]
BUNDLE = ROOT / "static" / "build" / "builder.js"  # the TypeScript, built by `npm run build`
PASSWORD = "test"
QUIZ = {
    "title": "Kilde",
    "categories": [
        {"name": "Sport", "questions": [
            {"value": 100, "question": "Fotball?", "answer": "Ja"},
            {"value": 200, "question": "Tennis?", "answer": "Nei", "audio": "80s/take on me.mp3", "start": 5,
             "end": 20},
        ]},
        {"name": "Geografi", "questions": [
            {"value": 100, "question": "Hovedstad i Norge?", "answer": "Oslo"},
            {"value": 200, "question": "Lengste elv?", "answer": "Glomma"},
            {"value": 300, "question": "Høyeste fjell?", "answer": "Galdhøpiggen"},
        ]},
    ],
}


class QuietHandler(WSGIRequestHandler):
    def log_request(self, *args):
        pass


@unittest.skipUnless(sync_playwright, "Playwright is not installed (pip install -r requirements-dev.txt)")
class BrowserTest(unittest.TestCase):
    """One app and one browser for the class; a fresh database, media folder and page per test."""

    @classmethod
    def setUpClass(cls):
        if not BUNDLE.exists():
            raise RuntimeError(f"{BUNDLE.relative_to(ROOT)} is missing: run `npm ci && npm run build` first")
        cls.playwright = sync_playwright().start()
        cls.browser = cls.playwright.chromium.launch()

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.playwright.stop()

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.media = self.tmp / "media"
        (self.media / "80s").mkdir(parents=True)
        for name in ("80s/take on me.mp3", "Øst og vest.mp3", "applaus.wav"):
            (self.media / name).write_bytes(b"ID3" + bytes(64))
        self.app = create_app(self.tmp / "kviss.db", password=PASSWORD, media_dir=self.media, seed=[])
        self.client = self.app.test_client()
        self.auth = {"Authorization": "Basic " + base64.b64encode(f":{PASSWORD}".encode()).decode()}
        self.api_save(QUIZ)
        self.server = make_server("127.0.0.1", 0, self.app, threaded=True, request_handler=QuietHandler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.shutdown)
        self.base = f"http://127.0.0.1:{self.server.server_port}"
        self.context = self.browser.new_context(base_url=self.base, viewport={"width": 1280, "height": 900},
                                                http_credentials={"username": "", "password": PASSWORD})
        self.addCleanup(self.context.close)
        self.page = self.context.new_page()
        self.errors = []
        self.page.on("pageerror", lambda e: self.errors.append(str(e)))
        self.addCleanup(lambda: self.assertEqual(self.errors, [], "JavaScript errors on the page"))

    # --- the server side ---

    def api_save(self, quiz):
        resp = self.client.post("/api/quizzes", json=quiz, headers=self.auth)
        self.assertIn(resp.status_code, (200, 201), resp.get_data(as_text=True))

    def api_quiz(self, slug):
        resp = self.client.get(f"/api/quizzes/{slug}", headers=self.auth)
        return resp.get_json() if resp.status_code == 200 else None

    # --- the page ---

    def drafts(self):
        return self.page.evaluate("JSON.parse(localStorage.getItem('kviss.utkast') || '[]')")

    @staticmethod
    def form(quiz):
        """The quiz as the builder keeps it in a draft (fromQuiz in frontend/builder/form.ts)."""
        text = lambda v: "" if v is None else str(v)
        return {
            "title": text(quiz.get("title")), "slug": text(quiz.get("slug")),
            "categories": [{"name": c["name"], "questions": [{
                "value": text(q.get("value")), "question": text(q.get("question")), "answer": text(q.get("answer")),
                "source": "youtube" if q.get("youtube") else "audio" if q.get("audio") else "",
                "youtube": text(q.get("youtube")), "audio": text(q.get("audio")),
                "start": text(q.get("start")), "end": text(q.get("end"))} for q in c["questions"]]}
                for c in quiz.get("categories", [])],
            "finalOn": bool(quiz.get("final")),
            "final": {k: text((quiz.get("final") or {}).get(k)) for k in ("category", "question", "answer")},
        }

    def put_draft(self, quiz, draft_id="d1", origin=None):
        """Store a draft in the browser and open it in the editor."""
        self.open_builder()
        draft = {"id": draft_id, "origin": origin, "originTitle": None, "updated": "2026-01-01T00:00:00Z",
                 "quiz": self.form(quiz)}
        self.page.evaluate("d => localStorage.setItem('kviss.utkast', JSON.stringify([d]))", draft)
        self.page.goto(f"/kviss#utkast/{draft_id}")
        self.page.reload()
        self.page.wait_for_selector("#builder-editor:not([hidden])")

    def open_part(self, qi, part):
        """Open the popup with a question's "music", "image" or "answer-image", in the category shown."""
        self.page.click(f'.builder-question[data-qi="{qi}"] [data-action="q-{part}"]')
        self.page.wait_for_selector("#builder-part[open]")
        return self.page.locator("#builder-part")

    def close_part(self):
        self.page.click(".builder-part-done")
        self.page.wait_for_selector("#builder-part", state="hidden")

    def open_builder(self, path="/kviss"):
        self.page.goto(path)
        self.page.wait_for_selector("#builder:not([hidden])")

    def new_draft(self):
        self.open_builder()
        self.page.click(".builder-new")
        self.page.wait_for_selector("#builder-editor:not([hidden])")

    def wait_saved(self):
        """Until the autosave timer has run."""
        self.page.wait_for_function("!document.querySelector('.builder-status').textContent.includes('…')")
        self.page.wait_for_timeout(500)

    @staticmethod
    def dumps(value):
        return json.dumps(value, ensure_ascii=False)
