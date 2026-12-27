"""Background music (with_music.html, playlist.js) in a real browser, with a stand-in for YouTube's player."""

import re

from tests.browser.support import QUIZ, BrowserTest

LIST = "PLabcdefghijklmnop-_12345"

# Enough of YouTube's IFrame API for both players: the background music's, and a music question's in the frame.
# window.yt is the player; its state changes are reported a moment later, as YouTube's are.
FAKE_API = """
(() => {
  const State = { UNSTARTED: -1, ENDED: 0, PLAYING: 1, PAUSED: 2, BUFFERING: 3, CUED: 5 };
  class Player {
    constructor(el, { playerVars, videoId, events }) {
      Object.assign(this, { vars: playerVars, videoId, events, state: -1, volume: 100, index: 0, shuffled: false,
                            songs: window.top.fakeSongs || ["a", "b", "c", "d"], broken: window.top.fakeBroken || [] });
      window.yt = this;
      setTimeout(() => events.onReady({ target: this }), 20);
    }
    set(state) {
      this.state = state;
      setTimeout(() => this.events.onStateChange && this.events.onStateChange({ data: state }), 10);
    }
    playVideo() {
      if (window.top.fakeBlocked) return void setTimeout(() => this.events.onAutoplayBlocked(), 10);
      if (this.broken.includes(this.index)) return void setTimeout(() => this.events.onError({ data: 150 }), 10);
      this.set(State.PLAYING);
    }
    pauseVideo() { this.set(State.PAUSED); }
    playVideoAt(i) { this.index = i; this.playVideo(); }
    nextVideo() { this.index = (this.index + 1) % this.songs.length; this.playVideo(); }
    setShuffle(on) { this.shuffled = on; }
    setLoop(on) { this.loop = on; }
    setVolume(v) { this.volume = v; }
    unMute() {}
    seekTo(t) { this.sought = t; }
    getPlaylist() { return this.songs; }
    getPlayerState() { return this.state; }
    getCurrentTime() { return 0; }
    getDuration() { return 100; }
  }
  window.YT = { Player, PlayerState: State };
  window.onYouTubeIframeAPIReady();
})();
"""

MUSIC_QUIZ = {**QUIZ, "title": "Musikk", "categories": [
    {"name": "Blandet", "questions": [
        {"value": 100, "question": "Fotball?", "answer": "Ja"},
        {"value": 200, "question": "Hvilken låt?", "answer": "En", "youtube": "dQw4w9WgXcQ"},
        {"value": 300, "question": "Hvilken lyd?", "answer": "To", "audio": "applaus.wav"},
    ]},
]}


class PlaylistTest(BrowserTest):
    def setUp(self):
        super().setUp()
        self.api_save(MUSIC_QUIZ)
        self.context.route("https://www.youtube.com/iframe_api",
                           lambda route: route.fulfill(content_type="text/javascript", body=FAKE_API))
        self.frame = self.page.frame_locator("iframe[name=game]")

    def start(self, link=f"https://www.youtube.com/playlist?list={LIST}", **setup):
        """Start a game with music from the form, as the host does. setup: the stand-in's window.fake… values."""
        for name, value in setup.items():
            self.context.add_init_script(f"window.{name} = {self.dumps(value)}")
        self.page.goto("/nytt/musikk")
        self.page.fill("#players", "A\nB")
        self.page.fill("#music", link)
        self.page.click("button.start")
        self.page.wait_for_url("**/musikk*")
        self.code = self.app.config["KVISS"].latest().code

    def wait_playing(self, volume):
        self.page.wait_for_function(f"window.yt && yt.state === 1 && yt.volume === {volume}")

    def wait_paused(self):
        self.page.wait_for_function("window.yt && yt.state === 2 && yt.volume === 0")

    def test_it_plays_on_across_pages_quieter_in_questions_and_stops_for_music(self):
        self.start()
        self.wait_playing(50)
        self.assertEqual(self.page.evaluate("[yt.vars.list, yt.shuffled, yt.loop]"), [LIST, True, True])
        self.page.evaluate("yt.mark = 'same player'")
        self.frame.locator("button.cell", has_text="100").click()
        self.wait_playing(18)
        self.frame.locator("button.nobody, .ok").first.click()
        self.wait_playing(50)
        for value in ("200", "300"):  # a YouTube clip, and an audio file
            with self.subTest(value):
                self.frame.locator("button.cell", has_text=value).click()
                self.frame.locator(".music").wait_for()
                self.wait_paused()
                self.assertEqual(self.frame.locator(".playlist-controls").count(), 0)
                self.frame.locator(".bad").first.click()  # a wrong answer loads the page again: still no music
                self.frame.locator(".bad:disabled").wait_for()
                self.page.wait_for_timeout(600)
                self.wait_paused()
                self.frame.get_by_text("← Brett").click()
                self.wait_playing(50)
        self.assertEqual(self.page.evaluate("yt.mark"), "same player")

    def test_a_question_clip_plays_at_full_volume(self):
        self.start()
        self.frame.locator("button.cell", has_text="200").click()
        self.frame.locator(".music-play:enabled").wait_for()
        inner = self.page.frame(name="game")
        inner.evaluate("yt.volume = 0")
        self.frame.locator(".music-play").click()
        inner.wait_for_function("yt.state === 1 && yt.volume === 100")
        self.wait_paused()

    def test_a_pause_by_the_host_lasts(self):
        self.start()
        self.wait_playing(50)
        self.frame.get_by_role("button", name="Musikk", exact=False).first.click()
        self.wait_paused()
        self.frame.locator("button.cell", has_text="100").click()
        self.frame.get_by_text("← Brett").click()
        self.frame.locator(".board").wait_for()
        self.page.wait_for_timeout(600)
        self.wait_paused()
        self.frame.get_by_text("▶ Musikk").click()
        self.wait_playing(50)
        self.frame.locator(".playlist-controls input").fill("80")
        self.wait_playing(80)
        before = self.page.evaluate("yt.index")
        self.frame.get_by_label("Neste sang").click()
        self.page.wait_for_function(f"yt.index !== {before}")

    def test_blocked_autoplay_waits_for_the_button(self):
        self.start(fakeBlocked=True)
        self.frame.get_by_text("▶ Musikk").wait_for()
        self.page.wait_for_function("window.yt && yt.volume === 0")
        self.page.evaluate("window.fakeBlocked = false")
        self.frame.get_by_text("▶ Musikk").click()
        self.wait_playing(50)

    def test_songs_that_cannot_be_played_are_skipped(self):
        self.start(fakeBroken=[0, 1, 3])
        self.wait_playing(50)
        self.assertEqual(self.page.evaluate("yt.index"), 2)

    def test_a_list_where_nothing_plays_says_so(self):
        self.start(fakeBroken=[0, 1, 2, 3])
        self.frame.get_by_text("Spillelisten kan ikke spilles her").wait_for()

    def test_a_reload_comes_back_to_the_same_page(self):
        self.start()
        self.frame.locator("button.cell", has_text="100").click()
        self.frame.get_by_text("Fotball?").wait_for()
        self.page.reload()
        self.frame.get_by_text("Fotball?").wait_for()
        self.wait_playing(18)

    def test_reload_keeps_an_admin_preview_read_only(self):
        self.start()
        self.frame.get_by_text("⚙").click()
        self.frame.locator('a[href$="?test=1"]').first.click()
        self.frame.locator("footer.judge.done").wait_for()
        self.page.reload()
        self.frame.locator("footer.judge.done").wait_for()
        self.assertEqual(self.frame.locator("footer.judge form").count(), 0)
        self.assertIsNone(self.app.config["KVISS"].latest().current)

    def test_reload_restores_awards_and_rejects_other_games(self):
        self.client.post("/nytt/kilde", headers=self.auth, data={"players": "Ada\nBo", "awards": "yes", "music": LIST})
        game = self.app.config["KVISS"].latest()
        for tile in game.tiles():
            self.client.post(f"/rom/{game.code}/sporsmal/{tile.c}/{tile.r}/judge", headers=self.auth,
                             data={"result": "correct", "player": "0"})
        self.page.goto(f"/rom/{game.code}/musikk#/rom/OTHER/admin")
        self.frame.locator("button.next-btn").click()
        self.frame.locator("button.next-btn").click()
        self.frame.locator(".awards-btn").click()
        self.frame.locator(".awards-next").wait_for()
        self.page.reload()
        self.frame.locator(".awards-next").wait_for()

    def test_the_host_view_qr_code_keeps_the_music(self):
        self.start()
        self.wait_playing(50)
        self.page.evaluate("yt.mark = 'same player'")
        self.frame.get_by_text("Vertsvisning", exact=True).click()
        self.frame.get_by_alt_text("Skann for å åpne vertsvisningen").wait_for()
        self.assertEqual(self.page.evaluate("yt.mark"), "same player")
        self.page.reload()
        self.frame.get_by_alt_text("Skann for å åpne vertsvisningen").wait_for()
        self.page.set_viewport_size({"width": 390, "height": 800})
        self.frame.get_by_text("← Brett").click()
        self.frame.locator(".board").wait_for()
        self.assertFalse(self.frame.locator(".host-qr").is_visible())  # a phone can't scan itself

    def test_leaving_the_game_leaves_the_frame(self):
        self.start()
        self.frame.get_by_text("⚙").click()
        self.frame.locator("h1", has_text="Admin").wait_for()
        self.frame.get_by_text("⌂ Hjem").click()
        self.page.wait_for_url(self.base + "/")
        self.page.goto(f"/rom/{self.code}/brett")
        self.page.click("text=🎵 Start musikk")
        self.frame.locator(".board").wait_for()
        self.wait_playing(50)

    def test_a_proxy_that_forbids_frames_gives_the_board_without_music(self):
        def deny(route):
            resp = route.fetch()
            route.fulfill(response=resp, headers={**resp.headers, "x-frame-options": "DENY"})
        self.context.route(re.compile(r"/rom/\w{4}/brett$"), deny)
        self.page.goto("/nytt/musikk")
        self.page.fill("#players", "A\nB")
        self.page.fill("#music", LIST)
        self.page.click("button.start")
        self.page.locator(".board").wait_for()
        self.assertRegex(self.page.url, r"/rom/\w{4}/brett$")

    def test_a_single_video_plays_on_and_starts_over_at_its_end(self):
        self.start("https://www.youtube.com/watch?v=dQw4w9WgXcQ")
        self.wait_playing(50)
        self.assertEqual(self.page.evaluate("[yt.videoId, yt.vars.list, yt.shuffled]"), ["dQw4w9WgXcQ", None, False])
        self.assertTrue(self.frame.get_by_label("Neste sang").is_hidden())
        self.frame.locator("button.cell", has_text="300").click()
        self.wait_paused()
        self.assertIsNone(self.page.evaluate("yt.sought"))  # it resumes where it was
        self.frame.get_by_text("← Brett").click()
        self.wait_playing(50)
        self.page.evaluate("yt.set(0)")
        self.page.wait_for_function("yt.sought === 0 && yt.state === 1")

    def test_a_video_that_cannot_be_played_says_so(self):
        self.start("https://youtu.be/dQw4w9WgXcQ", fakeBroken=[0])
        self.frame.get_by_text("Videoen kan ikke spilles her").wait_for()
