"""Location questions in a real browser: the map on the phones, on the TV and in the quiz builder.

The tiles come from this file, never from the internet."""

import base64
import json
import re

from kviss.game import Tile
from tests.browser.support import BrowserTest

TILE = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mOs+M9QDwAEiAF/sB8kLwAAAABJRU5ErkJggg==")
OSLO = {"lat": 59.91, "lng": 10.75, "radius_km": 300}
QUIZ = {
    "title": "Kart",
    "categories": [{"name": "Steder", "questions": [
        {"value": 100, "question": "Hvor er dette?", "answer": "Oslo", "location": OSLO},
        {"value": 200, "question": "Hva er dette?", "answer": "Noe"},
    ]}],
}


class LocationTest(BrowserTest):
    def setUp(self):
        super().setUp()
        self.api_save(QUIZ)
        self.tiles = []
        self.stub(self.context)

    def stub(self, context):
        def tile(route):
            self.tiles.append(route.request)
            route.fulfill(body=TILE, content_type="image/png")
        context.route("https://tile.openstreetmap.org/**", tile)

    def start(self, **data):
        self.client.post("/nytt/kart", data=data, headers=self.auth)
        self.game = self.app.config["KVISS"].latest()
        self.room = f"/rom/{self.game.code}"

    def join(self, name, sharpness=1):
        """A player's phone, without the host's password."""
        context = self.browser.new_context(base_url=self.base, viewport={"width": 390, "height": 750}, has_touch=True,
                                           device_scale_factor=sharpness)
        self.addCleanup(context.close)
        self.stub(context)
        phone = context.new_page()
        phone.on("pageerror", lambda e: self.errors.append(str(e)))
        phone.goto(f"/spill/{self.game.code}")
        phone.fill("#name", name)
        phone.click("button.start")
        phone.wait_for_selector(".buzzer")
        return phone

    def open_question(self):
        self.client.post(self.room + "/start", headers=self.auth)
        self.page.goto(self.room + "/brett")
        self.page.locator("button.cell", has_text="100").click()

    def pins(self):
        """The pins on the first question."""
        return self.game.state.pins[Tile(0, 0)]

    def tap(self, phone, x, y):
        """Tap the map, x and y as shares of its size."""
        phone.wait_for_selector(".pin-map .leaflet-tile-loaded", state="attached")
        box = phone.locator(".pin-map").bounding_box()
        phone.touchscreen.tap(box["x"] + box["width"] * x, box["y"] + box["height"] * y)

    def test_a_question_from_the_board_to_the_result(self):
        self.start(dynamic="yes")
        liv, bo = self.join("Liv"), self.join("Bo")
        self.open_question()
        self.page.locator("[data-pin-count]").filter(has_text="0 av 2 har bommet").wait_for()
        liv.locator(".pin-status").filter(has_text="Første riktige svar vinner").wait_for()
        self.assertFalse(liv.locator(".buzzer").is_visible())
        self.assertTrue(liv.locator(".pin-send").is_disabled())
        self.assertLessEqual(liv.evaluate("document.documentElement.scrollWidth"), 390)
        # A second tap moves the pin, until it is locked.
        self.tap(liv, 0.3, 0.7)
        self.tap(liv, 0.6, 0.6)
        self.assertEqual(liv.locator(".map-pin-mine").count(), 1)
        self.assertEqual(self.game.state.pins, {})
        liv.click(".pin-send")
        liv.locator(".pin-status").filter(has_text="✗ Feil sted").wait_for()
        self.assertFalse(liv.locator(".pin-send").is_visible())
        self.page.locator("[data-pin-count]").filter(has_text="1 av 2 har bommet").wait_for()
        self.assertEqual(self.page.locator(".pin-player.missed").text_content().strip(), "Liv")
        locked = self.pins()[0]
        self.tap(liv, 0.2, 0.2)
        # A reload shows the locked pin.
        liv.reload()
        liv.wait_for_selector(".map-pin-wrong")
        self.assertEqual(self.pins(), {0: locked})
        # The TV has nothing to give away until the host shows the answer.
        self.assertNotIn("Oslo", self.page.content())
        self.assertEqual(self.page.locator(".map-pin").count(), 0)
        self.page.click(".reveal")
        self.page.wait_for_selector(".map-pin-place")
        self.assertEqual(self.page.locator(".map-name").all_text_contents(), ["Oslo", "Liv"])
        self.assertIn("−100", self.page.locator(".pin-results").text_content())
        liv.locator(".pin-status").filter(has_text="✗ Feil.").wait_for()
        liv.wait_for_selector(".map-pin-place")
        bo.locator(".pin-status").filter(has_text="Du svarte ikke. Riktig svar: Oslo").wait_for()
        self.page.get_by_role("button", name="← Brett").click()
        self.page.wait_for_selector(".board")
        # The next question has the buzzer again.
        liv.locator(".turn-status").filter(has_text="Venter på neste spørsmål").wait_for()
        self.page.locator("button.cell", has_text="200").click()
        liv.locator(".buzzer:enabled").wait_for()
        self.assertFalse(liv.locator(".pin-map").is_visible())

    def test_the_first_one_right_ends_it_on_every_screen(self):
        area = {"south": 59.0, "west": 9.9, "north": 60.8, "east": 11.6}  # Oslo is in the middle
        quiz = json.loads(json.dumps(QUIZ))
        quiz["categories"][0]["questions"][0]["location"] = {**OSLO, "radius_km": 25, "area": area}
        for final in (False, True):  # with a final, the last question is followed by another kind of answer to the TV
            with self.subTest(final=final):
                quiz["title"] = f"Kart {final}"
                if final:
                    quiz["categories"][0]["questions"].pop()
                    quiz["final"] = {"category": "Slutt", "question": "Hva?", "answer": "Det"}
                self.api_save(quiz)
                self.client.post(f"/nytt/kart-{str(final).lower()}", data={"dynamic": "yes", "final_seconds": "30"},
                                 headers=self.auth)
                self.game = self.app.config["KVISS"].latest()
                self.room = f"/rom/{self.game.code}"
                liv, bo, cy = self.join("Liv"), self.join("Bo"), self.join("Cy")
                self.open_question()
                self.tap(cy, 0.1, 0.8)
                cy.click(".pin-send")
                self.page.locator(".pin-player.missed").wait_for()
                self.tap(liv, 0.5, 0.5)
                self.tap(bo, 0.5, 0.5)  # not locked yet
                liv.click(".pin-send")
                liv.locator(".pin-status").filter(has_text="✓ Riktig, og du var først!").wait_for()
                bo.locator(".pin-status").filter(has_text="Liv var først! Riktig svar: Oslo").wait_for()
                self.assertFalse(bo.locator(".pin-send").is_visible())
                self.page.wait_for_selector(".map-pin-place")  # the host did nothing
                self.assertIn("Liv var først!", self.page.locator("footer").text_content())
                self.assertEqual(self.page.locator(".map-name").all_text_contents(), ["Oslo", "Liv", "Cy"])
                self.assertEqual(self.game.state.scores, [100, 0, -100])

    def test_the_place_is_where_the_player_put_it(self):
        self.start(dynamic="yes")
        phone = self.join("Liv")
        self.open_question()
        phone.wait_for_selector(".pin-map .leaflet-tile-loaded", state="attached")
        # With the keyboard: the arrows move the map, and Enter takes the middle of it.
        phone.focus(".pin-map")
        phone.keyboard.press("Enter")
        phone.click(".pin-send")
        phone.locator(".pin-status").filter(has_text="✗ Feil.").wait_for()
        pin = self.pins()[0]
        self.assertAlmostEqual(pin.lng, 0, delta=3)  # the world is in the middle of the map
        self.assertTrue(-10 < pin.lat < 50, pin)

    def test_a_sharp_phone_shows_the_streets(self):
        """A sharp screen gets the next zoom level at half the size, but never a level the server doesn't have."""
        area = {"south": 59.89, "west": 10.70, "north": 59.94, "east": 10.80}
        question = QUIZ["categories"][0]["questions"][0]
        self.api_save({**QUIZ, "categories": [{"name": "Steder", "questions": [
            {**question, "location": {**OSLO, "radius_km": 1, "area": area}}]}]})
        self.start(dynamic="yes")
        plain, sharp = self.join("Liv"), self.join("Bo", sharpness=3)
        self.open_question()
        levels, sizes = [], []
        for phone in (plain, sharp):
            tile = phone.locator(".pin-map .leaflet-tile-loaded").first
            tile.wait_for(state="attached")
            levels.append(int(tile.get_attribute("src").split("/")[3]))
            sizes.append(tile.evaluate("t => t.offsetWidth"))
        self.assertEqual(levels[1], levels[0] + 1)
        self.assertEqual(sizes, [256, 128])
        zoom_in = sharp.locator(".pin-map .leaflet-control-zoom-in")
        while "leaflet-disabled" not in zoom_in.get_attribute("class"):
            zoom_in.click()
            sharp.wait_for_timeout(300)  # the zoom animation
        sharp.locator('.pin-map .leaflet-tile-loaded[src*="/18/"]').first.wait_for(state="attached")
        self.assertLessEqual(max(int(r.url.split("/")[3]) for r in self.tiles), 18)

    def test_a_question_within_a_city(self):
        area = {"south": 59.88, "west": 10.62, "north": 59.97, "east": 10.86}
        quiz = json.loads(json.dumps(QUIZ))
        quiz["categories"][0]["questions"][0]["location"] = {**OSLO, "radius_km": 0.5, "area": area}
        self.api_save(quiz)
        self.start(dynamic="yes")
        phone = self.join("Liv")
        self.open_question()
        self.tap(phone, 0.5, 0.5)
        phone.click(".pin-send")
        phone.locator(".pin-status").filter(has_text="✗ Feil.").wait_for()
        pin = self.pins()[0]
        self.assertAlmostEqual(pin.lat, 59.925, delta=0.01)
        self.assertAlmostEqual(pin.lng, 10.74, delta=0.01)
        phone.reload()  # still in the city, with the locked pin in view
        phone.locator(".map-pin-wrong").wait_for()
        self.assertTrue(phone.locator(".map-pin-wrong").bounding_box()["x"] > 0)
        phone.locator(".pin-status").filter(has_text=re.compile(r"✗ Feil\. 1,\d km fra Oslo")).wait_for()

    def test_a_failed_lock_can_be_tried_again(self):
        self.start(dynamic="yes")
        phone = self.join("Liv")
        self.open_question()
        phone.route("**/plassering", lambda route: route.abort(), times=1)
        self.tap(phone, 0.5, 0.5)
        phone.click(".pin-send")
        phone.locator(".form-error").filter(has_text="kom ikke fram").wait_for()
        phone.click(".pin-send:enabled")
        phone.locator(".pin-status").filter(has_text="✗ Feil.").wait_for()

    def test_the_tile_server_never_sees_the_invitation(self):
        self.start(dynamic="yes")
        phone = self.join("Liv")
        self.open_question()
        phone.wait_for_selector(".pin-map .leaflet-tile-loaded", state="attached")
        self.assertTrue(self.tiles)
        self.assertEqual({r.header_value("referer") for r in self.tiles}, {self.base + "/"})

    def test_without_devices_the_map_shows_the_answer_in_place(self):
        self.start(players="Liv\nBo")
        self.open_question()
        self.page.wait_for_selector(".clue-map .leaflet-tile-loaded", state="attached")
        self.assertEqual(self.page.locator(".map-pin").count(), 0)
        self.page.click(".reveal")
        self.page.wait_for_selector(".map-pin-place")
        self.page.get_by_role("button", name="Liv riktig").click()
        self.page.wait_for_selector(".board")
        self.assertEqual(self.game.state.scores, [100, 0])

    def test_the_builder(self):
        self.stub(self.page)
        self.new_draft()
        self.page.fill("#b-title", "Steder i Norge")
        self.page.fill(".builder-cat-name", "Byer")
        self.page.fill('.builder-question[data-qi="0"] .builder-q-question', "Hvor er dette?")
        self.page.fill('.builder-question[data-qi="0"] .builder-q-answer', "Oslo")
        button = self.page.locator('.builder-question[data-qi="0"] .builder-q-place')
        self.assertEqual(button.text_content(), "＋ Kart")
        part = self.open_part(0, "place")
        part.locator(".leaflet-tile-loaded").first.wait_for(state="attached")
        part.locator(".builder-place-map").click()
        self.assertRegex(part.locator('[data-path$=".place"]').input_value(), re.compile(r"^-?\d+\.\d+, -?\d+\.\d+$"))
        self.assertEqual(part.locator('[data-path$=".radius"]').input_value(), "100")
        part.locator('[data-path$=".place"]').fill("59.91, 200")
        self.close_part()
        self.assertEqual(button.text_content(), "📍 Mangler sted")
        self.page.click("#builder-editor [type=submit]")
        self.page.locator(".builder-problems a").filter(has_text="Stedet må være").click()
        part.locator('[data-path$=".place"]').fill("59.91, 10.75")
        part.locator('[data-path$=".radius"]').fill("2,5")
        part.locator(".map-pin-place").wait_for()
        # Zoomed in on the place: the players start there too, and a new radius is suggested to match.
        part.locator('[data-path$=".place"]').blur()
        self.assertFalse(part.locator(".builder-area-world").is_visible())
        part.get_by_role("button", name="Start med utsnittet på kartet").click()
        part.locator("p").filter(has_text="det stiplede utsnittet").wait_for()
        part.locator('[data-path$=".radius"]').fill("")
        part.locator(".builder-place-map").click(position={"x": 150, "y": 100})
        self.assertLess(float(part.locator('[data-path$=".radius"]').input_value()), 100)
        part.locator('[data-path$=".place"]').fill("70.5, 10.75")
        self.close_part()
        self.assertEqual(button.text_content(), "📍 Mangler utsnitt")
        self.open_part(0, "place")
        part.locator('[data-path$=".place"]').fill("59.91, 10.75")
        part.locator('[data-path$=".radius"]').fill("2,5")
        self.close_part()
        self.assertEqual(button.text_content(), "📍 Kart")
        self.page.click("#builder-editor [type=submit]")
        self.page.wait_for_selector("#builder-saved:not([hidden])")
        saved = self.api_quiz("steder-i-norge")["categories"][0]["questions"][0]
        area = saved["location"].pop("area")
        self.assertEqual(saved["location"], {"lat": 59.91, "lng": 10.75, "radius_km": 2.5})
        self.assertTrue(55 < area["south"] < 59.91 < area["north"] < 64, area)
        # Opened again, and the location taken away.
        self.page.goto("/kviss/rediger/steder-i-norge")
        part = self.open_part(0, "place")
        self.assertEqual(part.locator('[data-path$=".place"]').input_value(), "59.91, 10.75")
        part.get_by_role("button", name="Fjern stedet").click()
        self.close_part()
        self.assertEqual(button.text_content(), "＋ Kart")
