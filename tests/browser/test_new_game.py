"""Choosing a quiz on /nytt in a real browser: search, filters and sorting, and a line that opens its quiz."""

import sqlite3

from tests.browser.support import QUIZ, BrowserTest


class ChooseQuizTest(BrowserTest):
    def setUp(self):
        super().setUp()  # saves "Kilde", with music
        plain = [{"name": "Ost og vin", "questions": [{"value": 100, "question": "Q", "answer": "A"}]}]
        for title in ("Ærlig talt", "Ål og ørret", "Bølgen"):
            self.api_save({"title": title, "slug": title[-3:].strip(), "categories": plain})
        for slug, started in (("gen", "2026-03-01T18:00:00+00:00"), ("kilde", "2025-01-01T18:00:00+00:00")):
            self.client.post(f"/nytt/{slug}", data={"players": "A\nB"}, headers=self.auth)
            with sqlite3.connect(self.tmp / "kviss.db") as db:
                db.execute("UPDATE games SET started_at = ? WHERE id = (SELECT MAX(id) FROM games)", (started,))
            db.close()
        with sqlite3.connect(self.tmp / "kviss.db") as db:
            db.execute("UPDATE quizzes SET created_at = '2024-12-05T18:00:00+00:00' WHERE slug = 'kilde'")
            db.execute("UPDATE quizzes SET created_at = '2024-11-05T18:00:00+00:00' WHERE title = 'Ærlig talt'")
        db.close()
        self.page.goto("/nytt")
        self.page.wait_for_selector("#quiz-search:not([hidden])")

    def titles(self):
        return self.page.locator("#quiz-table tbody tr:visible th a > span").all_inner_texts()

    def choose(self, label):
        self.page.locator(".choice", has_text=label).click()

    def heading(self, label):
        return self.page.get_by_role("columnheader", name=label)

    def phone(self):
        self.page.set_viewport_size({"width": 390, "height": 844})

    def test_headings_sort_and_a_second_click_reverses(self):
        self.assertEqual(self.heading("Kviss").get_attribute("aria-sort"), "ascending")
        self.heading("Kviss").get_by_role("button").click()
        self.assertEqual(self.titles(), ["Ål og ørret", "Ærlig talt", "Kilde", "Bølgen"])
        for label, first, reversed_first in (("Spørsmål", "Kilde", "Bølgen"), ("Musikk", "Kilde", "Bølgen"),
                                             ("Laget", "Bølgen", "Ærlig talt"), ("Sist spilt", "Bølgen", "Ærlig talt"),
                                             ("Kategorier", "Bølgen", "Kilde")):
            self.heading(label).get_by_role("button").click()
            self.assertEqual(self.titles()[0], first, label)
            self.heading(label).get_by_role("button").click()
            self.assertEqual(self.titles()[0], reversed_first, label)
        self.assertEqual(self.page.locator("[aria-sort]").count(), 1)

    def test_sorts_with_norwegian_letters_last_and_by_last_played(self):
        self.phone()  # which has choices for the order too, as it hides most columns
        self.assertEqual(self.titles(), ["Bølgen", "Kilde", "Ærlig talt", "Ål og ørret"])
        self.choose("Lengst siden")
        self.assertEqual(self.titles(), ["Ærlig talt", "Ål og ørret", "Kilde", "Bølgen"])
        self.choose("Nylig spilt")
        self.assertEqual(self.titles(), ["Bølgen", "Kilde", "Ærlig talt", "Ål og ørret"])

    def test_shows_and_sorts_by_when_a_quiz_was_made(self):
        self.assertTrue(self.page.is_visible("td:text-is('5. des. 2024')"))
        self.phone()
        self.choose("Nyeste")
        self.assertEqual(self.titles(), ["Bølgen", "Ål og ørret", "Kilde", "Ærlig talt"])

    def test_search_and_filters_work_together(self):
        self.page.fill("#quiz-search", "BOLGEN")
        self.assertEqual(self.titles(), ["Bølgen"])
        self.page.fill("#quiz-search", "ost og")  # a category
        self.choose("Aldri spilt")
        self.assertEqual(self.titles(), ["Ærlig talt", "Ål og ørret"])
        self.choose("Musikk")
        self.assertEqual(self.titles(), [])
        self.assertTrue(self.page.is_visible("#quiz-none"))
        self.page.fill("#quiz-search", "")
        self.assertEqual(self.titles(), [QUIZ["title"]])
        self.assertEqual(self.page.locator(".choice", has_text="Finale").count(), 0)  # no quiz has one

    def test_another_click_on_a_filter_turns_it_off(self):
        everything = self.titles()
        checked = self.page.locator("input[name=show]:checked")
        for _ in range(2):  # on and off, and once more
            self.choose("Musikk")
            self.assertEqual(self.titles(), [QUIZ["title"]])
            self.choose("Musikk")
            self.assertEqual(self.titles(), everything)
            self.assertEqual(checked.get_attribute("value"), "all")
        self.choose("Alle")  # is on already, and stays on
        self.assertEqual(checked.get_attribute("value"), "all")
        self.choose("Aldri spilt")
        self.choose("Musikk")  # from one filter straight to another
        self.assertEqual(self.titles(), [QUIZ["title"]])

    def test_the_arrow_keys_go_through_the_filters(self):
        everything = self.titles()
        self.page.focus("input[name=show]:checked")
        self.page.keyboard.press("ArrowRight")
        self.assertEqual(self.titles(), ["Ærlig talt", "Ål og ørret"])
        self.page.keyboard.press("ArrowRight")
        self.assertEqual(self.titles(), [QUIZ["title"]])
        self.page.keyboard.press("ArrowLeft")
        self.page.keyboard.press("ArrowLeft")
        self.assertEqual(self.titles(), everything)

    def test_the_whole_line_opens_the_quiz_and_back_keeps_the_choices(self):
        self.heading("Sist spilt").get_by_role("button").click()
        self.heading("Sist spilt").get_by_role("button").click()
        self.page.fill("#quiz-search", "e")
        before = self.titles()
        self.page.locator("tr", has_text="Kilde").locator("td.date").last.click()
        self.page.wait_for_url("**/nytt/kilde")
        self.page.go_back()
        self.page.wait_for_selector("#quiz-search:not([hidden])")
        self.assertEqual(self.page.input_value("#quiz-search"), "e")
        self.assertEqual(self.titles(), before)

    def test_titles_have_room_at_every_width(self):
        for width in (800, 1001, 1280):
            self.page.set_viewport_size({"width": width, "height": 800})
            self.assertGreater(self.page.locator("tbody th").first.bounding_box()["width"], 240, width)

    def test_the_list_fills_a_wide_screen(self):
        self.page.set_viewport_size({"width": 2000, "height": 900})
        box = self.page.locator(".quiz-table-box").bounding_box()
        self.assertLess(abs(2000 - box["width"] - 2 * box["x"]), 20)

    def test_fits_a_phone(self):
        self.phone()
        self.assertLessEqual(self.page.evaluate("document.documentElement.scrollWidth"), 390)
        self.assertFalse(self.heading("Kategorier").is_visible())
        self.assertTrue(self.page.is_visible("text=1. mars 2026"))
        self.assertGreater(self.page.locator("tbody th").first.bounding_box()["width"], 180)
        self.assertTrue(self.page.is_visible("text=Laget 5. des. 2024"))
