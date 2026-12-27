"""The podium in a real browser: the host's reveal, tap by tap (static/app.js), and the tie for 1st."""

from tests.browser.support import BrowserTest


class PodiumTest(BrowserTest):
    def open_podium(self, scores):
        """The final screen of a finished game with these scores."""
        names = [f"Lag {i}" for i in range(1, len(scores) + 1)]
        self.client.post("/nytt/kilde", data={"players": "\n".join(names)}, headers=self.auth)
        code = self.app.config["KVISS"].latest().code
        for c, r in [(0, 0), (0, 1), (1, 0), (1, 1), (1, 2)]:
            self.client.post(f"/rom/{code}/sporsmal/{c}/{r}/judge", headers=self.auth, data={"result": "nobody"})
        for i, score in enumerate(scores):
            self.client.post(f"/rom/{code}/admin/adjust", headers=self.auth, data={"player": str(i), "delta": str(score)})
        self.page.goto(f"/rom/{code}/brett")
        self.page.wait_for_selector(".next-btn:not([hidden])")

    def shown(self):
        return self.page.locator(".step.go .step-name").all_text_contents()

    def reveal_winners(self):
        self.page.click(".next-btn")
        self.page.wait_for_selector(".page-final.done")  # after the drumroll

    def button(self):
        return self.page.text_content(".next-btn")

    def test_one_winner(self):
        self.open_podium([100, 300, 200])
        self.assertEqual(self.button(), "Avslør 3. plass")
        self.page.click(".next-btn")
        self.assertEqual(self.button(), "Avslør 2. plass")
        self.page.click(".next-btn")
        self.assertEqual(self.button(), "Avslør vinneren!")
        self.assertEqual(self.shown(), ["Lag 3", "Lag 1"])
        self.reveal_winners()
        self.assertEqual(self.shown(), ["Lag 3", "Lag 2", "Lag 1"])
        self.assertEqual(self.page.locator(".tie-title").count(), 0)

    def test_tied_winners_are_celebrated_together(self):
        for winners, reduced in ((2, "no-preference"), (5, "no-preference"), (3, "reduce")):
            with self.subTest(winners=winners, reduced_motion=reduced):
                self.page.emulate_media(reduced_motion=reduced)
                self.open_podium([300] * winners + [100])
                if winners == 2:
                    self.assertEqual(self.button(), "Avslør 3. plass")
                    self.page.click(".next-btn")
                # Nothing gives the tie away before the winners are revealed.
                self.assertEqual(self.button(), "Avslør vinneren!")
                self.assertFalse(self.page.is_visible(".tie-title"))
                self.assertTrue(self.page.is_visible(".final-title"))
                self.reveal_winners()
                self.assertEqual(self.page.locator(".step.rank-1.go").count(), winners)
                self.page.wait_for_selector(".tie-title", state="visible")
                self.page.wait_for_selector(".final-title", state="hidden")
                self.assertFalse(self.page.is_visible(".next-btn"))
                animations = self.page.locator(".rank-1 .step-name").evaluate_all(
                    "els => els.map((el) => getComputedStyle(el).animationName)")
                self.assertEqual(animations, ["winner" if reduced == "no-preference" else "none"] * winners)

    def test_a_lower_tie_takes_one_tap(self):
        self.open_podium([300, 200, 200])
        self.assertEqual(self.button(), "Avslør delt 2. plass")
        self.page.click(".next-btn")
        self.assertEqual(self.shown(), ["Lag 2", "Lag 3"])
        self.assertEqual(self.button(), "Avslør vinneren!")
