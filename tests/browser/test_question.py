"""The question page in a real browser: pictures make room for the text and the judge buttons (static/style.css)."""

from tests.browser.support import BrowserTest

SVG = '<svg xmlns="http://www.w3.org/2000/svg" width="{0}" height="{1}"><rect width="100%" height="100%" fill="{2}"/></svg>'
LONG = "Hvilken måned handler denne sangen om, og hvilket band ga den ut mot slutten av syttitallet? " * 2


class QuestionPictureTest(BrowserTest):
    def open_answer(self, width, height, **question):
        """The first question, with its answer revealed, on a screen of this size."""
        # An SVG drawn by the browser saves the test from needing real picture files.
        self.page.route("**/files/games/**/*.png", lambda route: route.fulfill(
            content_type="image/svg+xml", body=SVG.format(3000, 2000, "orange")))
        self.api_save({"title": "Bilder", "categories": [
            {"name": "Musikk", "questions": [{"value": 100, "question": "Hvilken sang?",
                                              "answer": "September (Earth, Wind & Fire, 1978)", **question}]}]})
        self.client.post("/nytt/bilder", data={"players": "Andrea\nBo\nCecilie"}, headers=self.auth)
        code = self.app.config["KVISS"].latest().code
        self.page.set_viewport_size({"width": width, "height": height})
        self.client.post(f"/rom/{code}/sporsmal/0/0", headers=self.auth)
        self.page.goto(f"/rom/{code}/sporsmal/0/0")
        self.page.click("button.reveal")
        self.page.wait_for_function("""() => {
          const img = document.querySelector('.clue-answer .clue-image');
          return !img.parentElement.hidden && img.complete && img.naturalWidth && document.getAnimations().every((a) => a.playState !== 'running');
        }""")

    def box(self, selector):
        return self.page.locator(selector).bounding_box()

    def assert_buttons_work(self):
        """Every judge button is on the screen, with nothing on top of any part of it."""
        blocked = self.page.locator(".judge button").evaluate_all("""buttons => buttons.filter((b) => {
          const r = b.getBoundingClientRect();
          return [[r.left + 5, r.top + 5], [r.right - 5, r.top + 5], [r.left + 5, r.bottom - 5],
                  [r.right - 5, r.bottom - 5]].some(([x, y]) => document.elementFromPoint(x, y) !== b);
        }).map((b) => b.ariaLabel || b.textContent)""")
        self.assertEqual(blocked, [])
        self.assertEqual(self.page.locator(".judge button").count(), 7)  # right and wrong for three, and "Ingen"

    def test_a_big_answer_picture_stays_above_the_judge_buttons(self):
        for name in ("sang.png", "stor.png"):
            (self.media / name).write_bytes(b"\x89PNG\r\n\x1a\n" + bytes(64))
        questions = {
            "short": {},
            "music": {"audio": "applaus.wav"},
            "long": {"question": LONG},
            "both pictures": {"image": "sang.png", "audio": "applaus.wav"},
        }
        for size in ((1280, 720), (1630, 1250), (1920, 1080), (390, 844)):
            for name, question in questions.items():
                with self.subTest(size=size, question=name):
                    self.open_answer(*size, answer_image="stor.png", **question)
                    self.assert_buttons_work()
                    picture, judge = self.box(".clue-answer .clue-image"), self.box(".judge")
                    if name != "long":  # which may have to scroll
                        self.assertLessEqual(picture["y"] + picture["height"], judge["y"])
                    self.assertGreaterEqual(picture["height"], 0.19 * min(size))
                    self.assertAlmostEqual(picture["width"] / picture["height"], 1.5, delta=0.02)

    def test_what_does_not_fit_can_be_scrolled_to(self):
        (self.media / "stor.png").write_bytes(b"\x89PNG\r\n\x1a\n" + bytes(64))
        self.open_answer(740, 360, answer_image="stor.png", audio="applaus.wav", question=LONG * 2)
        self.assert_buttons_work()
        self.page.locator(".clue").evaluate("el => { el.scrollTop = 0; }")
        clue, judge = self.box(".clue"), self.box(".judge")
        self.assertLessEqual(clue["y"] + clue["height"], judge["y"] + 0.5)
        # The start of the question isn't cut off, and the picture can be reached.
        self.assertGreaterEqual(self.box(".clue-text")["y"], clue["y"])
        self.page.locator(".clue").evaluate("el => { el.scrollTop = el.scrollHeight; }")
        picture = self.box(".clue-answer .clue-image")
        self.assertGreater(picture["height"], 60)
        self.assertLessEqual(picture["y"] + picture["height"], judge["y"] + 1)  # scrolling rounds to whole pixels
        self.assert_buttons_work()
        self.page.click('.judge button[aria-label="Bo riktig"]')
        self.page.wait_for_url(lambda url: "/sporsmal/" not in url)
