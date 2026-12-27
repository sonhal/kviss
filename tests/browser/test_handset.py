"""A player's own device: it stays in the game across reloads and short outages, and says so when it is out."""

import time

from .support import BrowserTest


class HandsetTest(BrowserTest):
    def setUp(self):
        super().setUp()
        slug = self.client.get("/api/quizzes", headers=self.auth).get_json()[0]["slug"]
        resp = self.client.post(f"/nytt/{slug}", data={"dynamic": "yes"}, headers=self.auth)
        self.code = resp.location.split("/")[2]
        self.invite = f"/spill/{self.code}"
        # The player's phone: its own browser, without the host's password.
        self.phone = self.browser.new_context(base_url=self.base)
        self.addCleanup(self.phone.close)
        self.handset = self.phone.new_page()
        self.handset.on("pageerror", lambda e: self.errors.append(str(e)))
        self.handset.goto(self.invite)
        self.handset.fill("#name", "Liv")
        self.handset.click("button.start")
        self.handset.wait_for_selector(".buzzer")
        self.polls = 0
        self.handset.on("request", lambda r: setattr(self, "polls", self.polls + r.url.endswith("/status")))

    def start_game(self):
        self.client.post(f"/rom/{self.code}/start", headers=self.auth)

    def status(self):
        return self.handset.locator(".turn-status")

    def test_the_cookie_outlives_the_browser_session(self):
        # A session cookie is gone when a phone's browser is closed or killed in the background.
        cookie, = self.phone.cookies()
        self.assertEqual(cookie["name"], "kviss_player")
        self.assertGreater(cookie["expires"], time.time() + 24 * 3600)

    def test_a_reload_after_the_start_keeps_the_player(self):
        self.start_game()
        self.handset.reload()
        self.handset.wait_for_selector(".buzzer")
        self.assertEqual(self.handset.locator("h1").text_content(), "Liv")

    def test_a_short_refusal_is_retried(self):
        # A proxy or a flaky network may answer 403 or 410 once: the buzzer must not give up on the game for that.
        refused = []

        def refuse_twice(route):
            if len(refused) < 2:
                refused.append(route.request.url)
                route.fulfill(status=403 if len(refused) == 1 else 410)
            else:
                route.continue_()

        self.handset.route("**/status", refuse_twice)
        self.start_game()
        self.status().filter(has_text="Venter på neste spørsmål").wait_for()
        self.assertEqual(len(refused), 2)
        self.assertTrue(self.handset.locator(".buzzer").is_visible())

    def test_a_device_the_game_no_longer_knows_can_reload(self):
        self.start_game()
        self.status().filter(has_text="Venter på neste spørsmål").wait_for()
        self.phone.clear_cookies()
        notice = self.handset.locator("[data-gone]")
        notice.filter(has_text="ikke lenger koblet til spillet").wait_for()
        polls = self.polls
        self.handset.wait_for_timeout(1500)
        self.handset.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
        self.handset.wait_for_timeout(500)
        self.assertEqual(self.polls, polls, "the page keeps polling after it gave up")
        notice.get_by_role("button").click()
        self.handset.locator("h1").filter(has_text="Påmeldingen er stengt").wait_for()

    def test_an_ended_game_stops_the_buzzer(self):
        self.start_game()
        self.status().filter(has_text="Venter på neste spørsmål").wait_for()
        self.client.post(f"/rom/{self.code}/avslutt", data={"confirm": "yes"}, headers=self.auth)
        self.handset.locator("[data-gone]").filter(has_text="ikke lenger tilgjengelig").wait_for()
        self.assertFalse(self.handset.locator(".buzzer").is_visible())

    def test_deleting_a_game_tells_every_open_screen(self):
        host, board = self.context.new_page(), self.context.new_page()
        host.goto(f"/rom/{self.code}/vert")
        board.goto(f"/rom/{self.code}/brett")  # the lobby
        self.page.goto(f"/rom/{self.code}/admin")
        self.page.get_by_role("button", name="Slett spill").click()
        self.assertIn("/admin", self.page.url)  # the browser asks for the checkbox first
        self.page.get_by_label("for godt").check()
        self.page.get_by_role("button", name="Slett spill").click()
        self.page.locator("h1").filter(has_text="Kviss").wait_for()
        host.locator("#host-panel").filter(has_text="Spillet er slettet.").wait_for()
        for page in (self.handset, board):
            page.locator("[data-gone]").filter(has_text="ikke lenger tilgjengelig").wait_for()

    def test_the_host_moves_a_player_to_a_new_phone(self):
        self.start_game()
        # Liv's browser forgets her: on a new phone the invitation is closed.
        new_phone = self.browser.new_context(base_url=self.base)
        self.addCleanup(new_phone.close)
        phone = new_phone.new_page()
        phone.on("pageerror", lambda e: self.errors.append(str(e)))
        phone.goto(self.invite)
        phone.locator("h1").filter(has_text="Påmeldingen er stengt").wait_for()
        # The host makes a link on the admin page.
        self.page.goto(f"/rom/{self.code}/admin")
        self.page.get_by_role("button", name="Ny enhet").click()
        self.page.locator("h1").filter(has_text="Ny enhet for Liv").wait_for()
        link = self.page.locator(".join-link").get_attribute("href")
        phone.goto(link)
        phone.get_by_role("button", name="Fortsett som Liv").click()
        phone.wait_for_selector(".buzzer")
        self.assertEqual(phone.locator("h1").text_content(), "Liv")
        # The new phone buzzes; the old one is told it is no longer in the game.
        self.client.post(f"/rom/{self.code}/sporsmal/0/0", headers=self.auth)
        phone.locator(".buzzer:enabled").click()
        phone.locator(".turn-status").filter(has_text="Det er din tur").wait_for()
        self.handset.locator("[data-gone]").filter(has_text="ikke lenger koblet til spillet").wait_for()
