"""The awards after the podium in a real browser: the way there, the reveal, and the winner's phone."""

from tests.browser.support import BrowserTest

TILES = [(0, 0), (0, 1), (1, 0), (1, 1), (1, 2)]


class AwardsTest(BrowserTest):
    def test_from_the_podium_to_the_last_award(self):
        self.client.post("/nytt/kilde", data={"players": "Ada\nBo", "awards": "yes"}, headers=self.auth)
        game = self.app.config["KVISS"].latest()
        for c, r in TILES:
            self.client.post(f"/rom/{game.code}/sporsmal/{c}/{r}/judge", headers=self.auth,
                             data={"result": "correct", "player": "0"})
        total = len(game.awards())
        self.assertGreater(total, 1)
        self.page.goto(f"/rom/{game.code}/brett")
        self.page.wait_for_selector("button.next-btn:not([hidden])")
        self.assertFalse(self.page.is_visible(".awards-btn"))  # not before the winner
        self.page.click("button.next-btn")
        self.page.click("button.next-btn")
        self.page.wait_for_selector(".page-final.done")
        self.page.click(".awards-btn")
        self.page.wait_for_selector(".awards-next")
        self.page.wait_for_load_state("load")
        self.assertEqual(self.page.locator(".award.secret").count(), total)
        self.page.click(".awards h2")  # a tap anywhere
        self.page.wait_for_selector(".award.latest")
        self.page.wait_for_load_state("load")
        self.page.keyboard.press("ArrowRight")  # too soon: the winner's name isn't there yet
        self.page.wait_for_timeout(1700)
        self.assertEqual(self.page.locator(".award:not(.secret)").count(), 1)
        self.page.keyboard.press("ArrowRight")
        self.page.wait_for_function("document.querySelectorAll('.award:not(.secret)').length === 2")

    def test_the_winners_phone_shows_it_after_the_tv(self):
        self.client.post("/nytt/kilde", data={"dynamic": "yes", "awards": "yes"}, headers=self.auth)
        game = self.app.config["KVISS"].latest()
        self.page.goto(f"/spill/{game.code}")
        self.page.fill("#name", "Ada")
        self.page.click(".start")
        self.page.wait_for_selector(".buzzer")
        self.client.post(f"/rom/{game.code}/start", headers=self.auth)
        for c, r in TILES:
            self.client.post(f"/rom/{game.code}/sporsmal/{c}/{r}", headers=self.auth)
            with self.page.expect_response("**/buzz"):
                self.page.click(".buzzer:not(:disabled)")
            self.client.post(f"/rom/{game.code}/sporsmal/{c}/{r}/judge", headers=self.auth,
                             data={"result": "correct", "player": "0", "turn": game.turn})
        self.page.wait_for_function("document.querySelector('.turn-status').textContent === 'Spillet er ferdig'")
        self.assertEqual(self.page.locator("[data-awards] .award").count(), 0)
        self.client.post(f"/rom/{game.code}/utmerkelser", data={"number": "1"}, headers=self.auth)
        self.page.wait_for_selector("[data-awards] .award")
        self.assertEqual(self.page.text_content("[data-awards] .award-title"), game.awards()[0].title)
        self.assertFalse(self.page.is_visible(".buzzer"))
