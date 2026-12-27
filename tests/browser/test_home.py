"""The start page in a real browser: past games in a list with search, filters and sorting, and the host view's tab."""

import sqlite3

from tests.browser.support import BrowserTest


class HomeTest(BrowserTest):
    def setUp(self):
        super().setUp()  # saves "Kilde", with 5 questions
        self.codes = {}
        hosts = {"Julekviss": "Nils", "Bølgen": "Berit"}
        for name, players, day in (("Julekviss", "Ola\nKari", "2026-01-05"), ("Årsfest", "Per\nLiv\nOla", "2026-03-01"),
                                   ("Bølgen", "Åse\nBo", "2026-02-01"), ("Pågår nå", "A\nB", "2026-04-01")):
            resp = self.client.post("/nytt/kilde", data={"name": name, "players": players, "host": hosts.get(name, "")}, headers=self.auth)
            self.codes[name] = resp.headers["Location"].rsplit("/", 1)[1]
            with sqlite3.connect(self.tmp / "kviss.db") as db:
                db.execute("UPDATE games SET started_at = ? WHERE name = ?", (f"{day}T18:00:00+00:00", name))
            db.close()
        for name in ("Julekviss", "Årsfest", "Bølgen"):
            self.client.post(f"/brett/{self.codes[name]}/avslutt", data={"confirm": "yes"}, headers=self.auth)
        with sqlite3.connect(self.tmp / "kviss.db") as db:
            db.execute("UPDATE games SET finished_at = ended_at, ended_at = NULL WHERE name = 'Bølgen'")
        db.close()
        self.page.goto("/")
        self.page.wait_for_selector("#quiz-search:not([hidden])")

    def names(self):
        return self.page.locator("#quiz-table tbody tr:visible th a > span").all_inner_texts()

    def heading(self, label):
        return self.page.get_by_role("columnheader", name=label)

    def test_newest_first_and_headings_sort(self):
        self.assertEqual(self.names(), ["Årsfest", "Bølgen", "Julekviss"])
        self.assertEqual(self.heading("Startet").get_attribute("aria-sort"), "descending")
        for label, first in (("Spill", "Bølgen"), ("Deltakere", "Årsfest"), ("Spilt", "Bølgen")):
            self.heading(label).get_by_role("button").click()
            self.assertEqual(self.names()[0], first, label)

    def test_search_finds_players_and_works_with_the_filter(self):
        self.page.fill("#quiz-search", "ola")
        self.assertEqual(self.names(), ["Årsfest", "Julekviss"])
        self.page.locator(".choice", has_text="Ferdigspilt").click()
        self.assertEqual(self.names(), [])
        self.assertTrue(self.page.is_visible("#quiz-none"))
        self.page.fill("#quiz-search", "")
        self.assertEqual(self.names(), ["Bølgen"])

    def test_hosts_can_be_sorted_and_searched(self):
        self.heading("Vert").get_by_role("button").click()
        self.assertEqual(self.names(), ["Årsfest", "Bølgen", "Julekviss"])  # no host sorts first
        self.page.fill("#quiz-search", "nils")
        self.assertEqual(self.names(), ["Julekviss"])

    def test_the_whole_line_opens_the_results(self):
        self.page.locator("tr", has_text="Bølgen").locator("td.date").click()
        self.page.wait_for_url(f"**/resultat/{self.codes['Bølgen']}")

    def test_fits_a_phone(self):
        self.page.set_viewport_size({"width": 390, "height": 844})
        self.assertLessEqual(self.page.evaluate("document.documentElement.scrollWidth"), 390)
        self.assertFalse(self.heading("Vinner").is_visible())
        self.assertFalse(self.heading("Vert").is_visible())
        self.assertTrue(self.page.is_visible("text=🏆 Åse og Bo"))
        self.page.locator(".choice", has_text="Eldste").click()
        self.assertEqual(self.names(), ["Julekviss", "Bølgen", "Årsfest"])

    def test_the_page_fills_a_wide_screen(self):
        self.page.set_viewport_size({"width": 2000, "height": 900})
        for part in (".home-card", ".quiz-table-box"):
            first = self.page.locator(part).first.bounding_box()
            last = self.page.locator(part).last.bounding_box()
            # the same margin on both sides, give or take a scrollbar
            self.assertLess(abs(2000 - last["x"] - last["width"] - first["x"]), 20, part)

    def test_the_host_view_opens_in_a_new_tab(self):
        with self.context.expect_page() as opened:
            self.page.get_by_role("link", name="Vertsvisning").click()
        opened.value.wait_for_url(f"**/vert/{self.codes['Pågår nå']}")
        self.assertTrue(self.page.url.endswith("/"))
