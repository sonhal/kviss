"""A music question's clip stops when a player buzzes, and goes on after a wrong answer or when the answer is shown."""

import io
import wave

from tests.browser.support import QUIZ, BrowserTest
from tests.browser.test_playlist import FAKE_API

VIDEO = "dQw4w9WgXcQ"
MUSIC_QUIZ = {**QUIZ, "title": "Lyd", "categories": [{"name": "Musikk", "questions": [
    {"value": 100, "question": "Hvilken låt?", "answer": "Stillhet", "audio": "stille.wav", "start": 5},
    {"value": 200, "question": "Hvilken video?", "answer": "Rick", "youtube": VIDEO},
    {"value": 300, "question": "Kort klipp?", "answer": "Pip", "audio": "stille.wav", "start": 5, "end": 6},
]}]}
# Keeps the page's Audio element, which app.js doesn't put in the document.
CATCH_AUDIO = """
window.Audio = class extends window.Audio { constructor(src) { super(src); window.clip = this; } };
"""


def silence(seconds):
    out = io.BytesIO()
    with wave.open(out, "wb") as f:
        f.setnchannels(1)
        f.setsampwidth(1)
        f.setframerate(8000)
        f.writeframes(bytes([128]) * 8000 * seconds)
    return out.getvalue()


class MusicQuestionTest(BrowserTest):
    def setUp(self):
        super().setUp()
        (self.media / "stille.wav").write_bytes(silence(60))
        self.api_save(MUSIC_QUIZ)
        self.context.add_init_script(CATCH_AUDIO)
        self.context.route("https://www.youtube.com/iframe_api",
                           lambda route: route.fulfill(content_type="text/javascript", body=FAKE_API))

    def start(self, **form):
        resp = self.client.post("/nytt/lyd", data=form, headers=self.auth)
        self.code = resp.location.split("/")[2]

    def start_with_devices(self, *names):
        self.start(dynamic="yes")
        self.phones = []
        for name in names:
            phone = self.app.test_client()
            phone.post(f"/spill/{self.code}", data={"name": name})
            self.phones.append(phone)
        self.client.post(f"/rom/{self.code}/start", headers=self.auth)

    def buzz(self, player):
        phone = self.phones[player]
        turn = phone.get(f"/spill/{self.code}/status").get_json()["turn"]
        self.assertTrue(phone.post(f"/spill/{self.code}/buzz", data={"turn": turn}).get_json()["mine"])

    def open(self, row):
        self.client.post(f"/rom/{self.code}/sporsmal/0/{row}", headers=self.auth)
        self.page.goto(f"/rom/{self.code}/sporsmal/0/{row}")
        self.page.evaluate("window.samePage = true")

    def play(self):
        self.page.click(".music-play:enabled")
        self.playing()

    def playing(self):
        self.page.wait_for_function("!clip.paused && clip.currentTime > 5")

    def stopped(self):
        """Wait until the clip has stopped, and return where."""
        self.page.wait_for_function("clip.paused")
        return self.page.evaluate("clip.currentTime")

    def assert_resumed_from(self, at):
        self.page.wait_for_function("at => !clip.paused && clip.currentTime > at", arg=at)
        self.assertLess(self.page.evaluate("clip.currentTime"), at + 3)
        self.assertTrue(self.page.evaluate("window.samePage"))

    def test_buzz_stops_and_a_wrong_answer_resumes(self):
        self.start_with_devices("Liv", "Per")
        self.open(0)
        self.play()
        for player, name in enumerate(("Liv", "Per")):  # the second round: the buttons put in place work too
            self.buzz(player)
            at = self.stopped()
            self.page.locator("[data-contestant]").filter(has_text=f"{name} svarer").wait_for()
            self.page.click("[data-contestant] .bad")
            self.assert_resumed_from(at)
        self.page.locator("[data-waiting]").filter(has_text="Alle har svart feil").wait_for()
        self.page.wait_for_timeout(800)  # a few polls: they agree with the page
        self.assertIn("Alle har svart feil", self.page.locator("footer.judge").text_content())

    def test_showing_the_answer_resumes_and_stops_the_buzzers(self):
        self.start_with_devices("Liv", "Per")
        self.open(0)
        self.play()
        self.buzz(0)
        at = self.stopped()
        self.page.click("button.reveal")
        self.assert_resumed_from(at)
        self.assertTrue(self.page.locator(".clue-answer").is_visible())
        self.page.click("[data-contestant] .bad")
        self.page.locator("[data-waiting]").filter(has_text="Svaret er vist").wait_for()
        self.assertTrue(self.page.evaluate("!clip.paused && window.samePage"))
        self.assertIsNone(self.phones[1].get(f"/spill/{self.code}/status").get_json()["turn"])

    def test_a_right_answer_goes_to_the_board(self):
        self.start_with_devices("Liv")
        self.open(0)
        self.play()
        self.buzz(0)
        self.page.click("[data-contestant] .ok")
        self.page.locator(".score.picks").filter(has_text="Liv").wait_for()

    def test_without_buzzers_the_clip_the_host_paused_resumes(self):
        self.start(players="Liv\nPer")
        self.open(0)
        self.play()
        self.page.click(".music-play")
        at = self.stopped()
        self.page.get_by_role("button", name="Liv feil").click()
        self.assert_resumed_from(at)
        self.assertTrue(self.page.get_by_role("button", name="Liv feil").is_disabled())
        self.page.click(".music-play")
        at = self.stopped()
        self.page.click("button.reveal")
        self.assert_resumed_from(at)

    def test_a_clip_never_played_or_played_to_its_end_stays_silent(self):
        self.start(players="Liv\nPer")
        self.open(2)
        self.page.wait_for_selector(".music-play:enabled")
        self.page.get_by_role("button", name="Liv feil").click()
        self.page.wait_for_selector("button[aria-label='Liv feil']:disabled")
        self.assertTrue(self.page.evaluate("clip.paused"))
        self.page.click(".music-play")
        self.page.wait_for_function("clip.paused && clip.currentTime >= 6")
        self.page.click("button.reveal")
        self.page.wait_for_timeout(300)
        self.assertTrue(self.page.evaluate("clip.paused"))

    def test_a_youtube_clip(self):
        self.start_with_devices("Liv", "Per")
        self.open(1)
        self.page.click(".music-play:enabled")
        self.page.wait_for_function("yt.state === 1")
        self.buzz(0)
        self.page.wait_for_function("yt.state === 2")
        self.page.click("[data-contestant] .bad")
        self.page.wait_for_function("yt.state === 1")
        self.assertTrue(self.page.evaluate("window.samePage"))

    def test_a_failed_verdict_loads_the_page_again(self):
        self.start(players="Liv\nPer")
        self.open(0)
        self.play()
        self.page.route("**/judge", lambda route: route.abort())
        self.page.get_by_role("button", name="Liv feil").click()
        self.page.wait_for_function("!window.samePage")
        self.assertTrue(self.page.get_by_role("button", name="Liv feil").is_enabled())
