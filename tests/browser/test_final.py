"""The final's answers on the TV in a real browser: they fit a laptop screen, and the bet comes out with the score."""

from kviss.game.model import Room, Tile
from tests.browser.support import BrowserTest

QUIZ = {
    "title": "Finalekviss",
    "categories": [{"name": "Sport", "questions": [{"value": 500, "question": "Q", "answer": "A"}]}],
    "final": {"category": "Norsk historie", "answer": "1905",
              "question": "Dette året ble unionen med Sverige oppløst, etter at Stortinget erklærte at kongen ikke "
                          "lenger fungerte som konge i Norge."},
}


class FinalTest(BrowserTest):
    def setUp(self):
        super().setUp()
        self.api_save(QUIZ)
        self.client.post("/nytt/finalekviss", headers=self.auth,
                         data={"players": "Ada\nBo", "final": "yes", "final_seconds": "30"})
        self.game = self.app.config["KVISS"].latest()
        # The board is played and both answers are in; Bo's is on the TV.
        state = self.game.state
        state.scores, state.used, state.room = [1200, 800], {Tile(0, 0): None}, Room(open=False, devices={})
        state.final.phase, state.final.order, state.final.revealed = "answer", [1, 0], 1
        state.final.wagers = {0: 700, 1: 333}
        state.final.answers = {0: "1905", 1: "1814, da grunnloven ble skrevet på Eidsvoll"}
        self.page.set_viewport_size({"width": 1280, "height": 620})  # a laptop, less the browser's own bars
        self.page.goto(f"/rom/{self.game.code}/brett")

    def assert_on_screen(self, *selectors):
        main = self.page.locator("main").bounding_box()
        for selector in selectors:
            box = self.page.locator(selector).bounding_box()
            self.assertGreaterEqual(box["y"], main["y"], selector)
            self.assertLessEqual(box["y"] + box["height"], main["y"] + main["height"], selector)

    def test_answers_fit_a_laptop_and_the_bet_comes_with_the_score(self):
        self.page.wait_for_timeout(600)  # the pop-in
        self.assert_on_screen(".finale-answer", ".finale-judge .ok", ".finale-judge .bad")
        self.assertNotIn("333", self.page.content())
        # Every value the score shows after the verdict, from the first script on the page.
        self.page.add_init_script("""
            window.seen = [];
            addEventListener("DOMContentLoaded", () => {
              const score = document.querySelector("[data-final-score]");
              if (score) new MutationObserver(() => window.seen.push(Number(score.textContent)))
                .observe(score, { childList: true });
            });""")
        self.page.click(".finale-judge .bad")
        self.page.wait_for_selector(".finale-spotlight.bad")
        self.assertIn("−333", self.page.inner_text(".finale-wager"))
        self.page.wait_for_function("window.seen.at(-1) === 467")
        seen = self.page.evaluate("window.seen")
        self.assertTrue(any(467 < score < 800 for score in seen), seen)
        self.assertEqual(seen, sorted(seen, reverse=True))
        self.assertEqual(self.page.inner_text(".score-value >> nth=1"), "467")
        self.assert_on_screen(".finale-answer", ".finale-payout", ".dd-go")
        self.page.reload()  # nothing changed, so nothing counts again
        self.assertEqual(self.page.inner_text("[data-final-score]"), "467")
        self.assertEqual(self.page.evaluate("window.seen"), [])
