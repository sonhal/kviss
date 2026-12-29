"""The quiz builder (/kviss) in a real browser: what only shows with the page's own JavaScript running."""

from typing import ClassVar

from PIL import Image

from tests.browser.support import QUIZ, BrowserTest


class DraftsTest(BrowserTest):
    """Edits are kept in the browser until the server has them, whatever the author does meanwhile."""

    def test_back_right_after_typing_keeps_the_edit(self):
        self.new_draft()
        self.page.fill("#b-title", "Rask tittel")
        self.page.go_back()  # well inside the 400 ms autosave delay
        self.page.wait_for_selector("#builder-start:not([hidden])")
        self.assertEqual([d["quiz"]["title"] for d in self.drafts()], ["Rask tittel"])
        self.assertIn("Rask tittel", self.page.inner_text("#builder-drafts"))

    def hold_saves(self):
        """Hold every POST /api/quizzes?mode=editor until it is let go, so the page can be used while it waits."""
        held = []

        def handle(route):
            if route.request.method == "POST":
                held.append(route)
            else:
                route.continue_()
        self.page.route("**/api/quizzes?mode=editor", handle)
        return held

    def release(self, held):
        self.page.wait_for_function("true")  # let the page send it
        for _ in range(50):
            if held:
                break
            self.page.wait_for_timeout(20)
        held.pop(0).continue_()

    def test_typing_while_saving_keeps_the_newer_edit(self):
        self.put_draft({**QUIZ, "title": "Første"})
        held = self.hold_saves()
        self.page.click("button[type=submit]")
        self.page.fill("#b-title", "Andre")
        self.release(held)
        self.page.wait_for_selector(".builder-status:has-text('endringer etter lagringen')")

        self.assertEqual(self.api_quiz("forste")["title"], "Første")
        self.assertTrue(self.page.is_visible("#builder-editor"))
        [draft] = self.drafts()
        self.assertEqual((draft["quiz"]["title"], draft["origin"], draft["quiz"]["slug"]), ("Andre", "forste", "forste"))

        # Saving again replaces the quiz it was saved as, and only then is the draft done.
        self.page.click("button[type=submit]")
        self.release(held)
        self.page.wait_for_selector("#builder-saved:not([hidden])")
        self.assertEqual(self.api_quiz("forste")["title"], "Andre")
        self.assertEqual(self.drafts(), [])

    def test_a_save_without_later_edits_drops_the_draft(self):
        self.put_draft({**QUIZ, "title": "Uendret"})
        self.page.click("button[type=submit]")
        self.page.wait_for_selector("#builder-saved:not([hidden])")
        self.assertEqual(self.api_quiz("uendret")["categories"], QUIZ["categories"])
        self.assertEqual(self.drafts(), [])

    def test_leaving_while_saving_keeps_the_newer_edit(self):
        self.put_draft({**QUIZ, "title": "Første"})
        held = self.hold_saves()
        self.page.click("button[type=submit]")
        self.page.fill("#b-title", "Andre")
        self.page.click(".builder-back")
        self.page.wait_for_selector("#builder-start:not([hidden])")
        self.release(held)
        self.page.wait_for_function("() => JSON.parse(localStorage.getItem('kviss.utkast'))[0].origin === 'forste'")
        self.assertEqual(self.api_quiz("forste")["title"], "Første")
        self.assertEqual([d["quiz"]["title"] for d in self.drafts()], ["Andre"])
        self.assertIn("Endrer «Første»", self.page.inner_text("#builder-drafts"))


class AudioPickerTest(BrowserTest):
    """The audio field lists the files on the server and filters them as you type."""

    def music_question(self):
        self.put_draft(QUIZ, origin="kilde")  # an edit of the stored quiz, so saving replaces it
        question = self.open_part(1, "music")  # Sport, 200: plays 80s/take on me.mp3
        field = question.locator('.builder-field-audio [role="combobox"]')
        return question, field

    def test_typing_filters_and_the_keyboard_picks(self):
        question, field = self.music_question()
        field.fill("")
        field.focus()
        listbox = question.locator('.builder-field-audio [role="listbox"]')
        listbox.locator('[role="option"]').first.wait_for()
        self.assertEqual(listbox.locator('[role="option"]').count(), 3)
        self.assertIn("brukes i «Kilde»", listbox.inner_text())

        field.press_sequentially("ost")  # finds "Øst og vest.mp3": ø counts as o
        self.page.wait_for_function("document.querySelectorAll('[role=option]').length === 1")
        self.assertEqual(listbox.locator("mark").inner_text(), "Øst")
        field.press("ArrowDown")
        self.assertEqual(field.get_attribute("aria-activedescendant"), listbox.locator('[role="option"]').get_attribute("id"))
        field.press("Enter")
        self.assertEqual(field.input_value(), "Øst og vest.mp3")
        self.assertEqual(field.get_attribute("aria-expanded"), "false")
        self.assertTrue(self.page.is_visible("#builder-editor"))  # Enter picked a file, it didn't submit
        self.wait_saved()
        self.assertEqual(self.drafts()[0]["quiz"]["categories"][0]["questions"][1]["audio"], "Øst og vest.mp3")

    def test_clicking_a_file_picks_it(self):
        question, field = self.music_question()
        field.fill("applaus")
        question.locator('.builder-field-audio [role="option"]', has_text="applaus.wav").click()
        self.assertEqual(field.input_value(), "applaus.wav")
        self.assertTrue(question.locator('.builder-field-audio [role="listbox"]').is_hidden())

    def test_the_music_choice_shows_the_fields_it_needs(self):
        question, field = self.music_question()
        youtube = question.locator('[data-path$=".youtube"]')
        source = question.get_by_role("radio", name="Lydfil")
        self.assertTrue(source.is_checked())
        self.assertTrue(youtube.is_hidden())
        source.press("ArrowLeft")  # Lydfil -> YouTube
        self.assertTrue(youtube.is_visible())
        self.assertTrue(field.is_hidden())
        question.get_by_role("radio", name="Ingen").check()
        self.assertTrue(youtube.is_hidden())
        self.assertTrue(question.locator(".builder-clip").is_hidden())
        self.wait_saved()
        self.assertEqual(self.drafts()[0]["quiz"]["categories"][0]["questions"][1]["source"], "")

    def test_opening_the_list_again_shows_every_file(self):
        question, field = self.music_question()
        field.focus()  # holds "80s/take on me.mp3": browsing, not searching
        question.locator('.builder-field-audio [role="option"]').first.wait_for()
        self.assertEqual(question.locator('.builder-field-audio [role="option"]').count(), 3)

    def test_no_match_and_a_name_typed_by_hand(self):
        question, field = self.music_question()
        field.fill("finnes ikke")
        self.page.wait_for_selector(".builder-combo-list >> text=Ingen treff")
        field.press("Escape")
        self.assertEqual(field.input_value(), "finnes ikke")
        self.assertTrue(question.locator('.builder-field-audio [role="listbox"]').is_hidden())
        self.assertTrue(question.is_visible())  # Escape closed the list, not the popup
        field.press("Escape")
        self.assertTrue(question.is_hidden())

    def test_without_the_list_the_field_still_works(self):
        self.page.route("**/api/media/lyd", lambda route: route.fulfill(status=500, body="nei"))
        _question, field = self.music_question()
        field.focus()
        self.page.wait_for_selector(".builder-combo-list >> text=Fant ikke lydfilene")
        field.fill("80s/take on me.mp3")
        self.close_part()
        self.page.click("button[type=submit]")
        self.page.wait_for_selector("#builder-saved:not([hidden])")
        self.assertEqual(self.api_quiz("kilde")["categories"][0]["questions"][1]["audio"], "80s/take on me.mp3")


class EditorTest(BrowserTest):
    """One category at a time, questions as rows of fields, and a save button that is always there."""

    def setUp(self):
        super().setUp()
        self.put_draft(QUIZ, origin="kilde")

    def focused(self):
        return self.page.evaluate("""() => {
            const el = document.activeElement;
            return [el.tagName, el.dataset.action || el.dataset.path || el.className, el.dataset.index ?? null];
        }""")

    def test_one_category_at_a_time(self):
        self.assertEqual(self.page.locator(".builder-category").count(), 1)
        self.assertEqual(self.page.input_value('[data-path="categories.0.name"]'), "Sport")
        self.assertEqual(self.page.inner_text(".builder-cat-list"), "Sport\n2/2 · ♪\nGeografi\n3/3")
        self.page.click('[data-action="cat-show"][data-index="1"]')
        self.assertEqual(self.page.input_value('[data-path="categories.1.name"]'), "Geografi")
        self.assertEqual(self.focused(), ["BUTTON", "cat-show", "1"])
        self.assertTrue(self.page.url.endswith("/k/1"))
        self.page.reload()  # the same category after a reload
        self.page.wait_for_selector('[data-path="categories.1.name"]')

    def questions(self):
        return self.page.locator(".builder-question:not(.ghost) .builder-q-question").evaluate_all("els => els.map(e => e.value)")

    def test_a_question_is_edited_in_its_row(self):
        self.assertEqual(self.questions(), ["Fotball?", "Tennis?"])
        self.page.fill('[data-path="categories.0.questions.0.answer"]', "")
        self.assertEqual(self.page.inner_text(".builder-progress"), "4 av 5 spørsmål utfylt")
        self.assertIn("1/2", self.page.inner_text('[data-action="cat-show"][data-index="0"]'))
        self.page.fill('[data-path="categories.0.questions.0.answer"]', "Nei")
        self.page.fill('[data-path="categories.0.questions.0.value"]', "150")
        self.wait_saved()
        question = self.drafts()[0]["quiz"]["categories"][0]["questions"][0]
        self.assertEqual((question["value"], question["question"], question["answer"]), ("150", "Fotball?", "Nei"))

    def test_writing_in_the_empty_row_makes_a_question(self):
        sent = []
        self.page.on("request", lambda r: sent.append(r) if r.method == "POST" else None)
        self.wait_saved()
        self.assertEqual(len(self.drafts()[0]["quiz"]["categories"][0]["questions"]), 2)  # the empty row isn't one
        self.page.focus('[data-path="categories.0.questions.1.answer"]')
        self.page.keyboard.press("Enter")  # on to the empty row
        self.page.keyboard.type("Sjakk?")
        self.page.keyboard.press("Shift+Enter")
        self.page.keyboard.type("Eller dam?")
        self.page.keyboard.press("Enter")
        self.page.keyboard.type("Begge")
        self.page.keyboard.press("Enter")
        self.assertEqual(self.focused()[1], "categories.0.questions.3.question")  # the next empty row
        self.assertEqual(self.page.locator(".builder-question.ghost").count(), 1)
        self.wait_saved()
        questions = self.drafts()[0]["quiz"]["categories"][0]["questions"]
        self.assertEqual([(q["value"], q["question"], q["answer"]) for q in questions[2:]],
                         [("300", "Sjakk?\nEller dam?", "Begge")])
        self.assertEqual(sent, [])  # Enter never saves the quiz
        self.page.click("button[type=submit]")
        self.page.wait_for_selector("#builder-saved:not([hidden])")
        self.assertEqual(len(self.api_quiz("kilde")["categories"][0]["questions"]), 3)

    def test_the_popup_gives_the_focus_back(self):
        part = self.open_part(0, "music")
        self.assertIn("Sport · 100: Fotball?", part.inner_text())
        part.get_by_role("radio", name="YouTube").check()
        self.page.keyboard.press("Escape")
        self.assertTrue(part.is_hidden())
        self.assertEqual(self.focused(), ["BUTTON", "q-music", "0"])
        self.assertEqual(self.page.inner_text('[data-action="q-music"][data-index="0"]'), "♪ Mangler lenke")
        self.open_part(0, "image")
        self.page.go_back()  # leaves the editor, and doesn't leave the page locked behind the popup
        self.page.wait_for_function("!document.querySelector('#builder-part').open")

    def test_moving_keeps_the_menu_open(self):
        self.page.click('.builder-question[data-qi="0"] .builder-more summary')
        self.page.focus('[data-action="q-down"][data-index="0"]')
        self.page.keyboard.press("Enter")
        self.assertEqual(self.questions(), ["Tennis?", "Fotball?"])
        # On the last place ↓ is disabled, so the focus goes to ↑ of the question it moved.
        self.assertEqual(self.focused(), ["BUTTON", "q-up", "1"])
        self.page.keyboard.press("Enter")
        self.assertEqual(self.questions(), ["Fotball?", "Tennis?"])
        self.assertEqual(self.focused(), ["BUTTON", "q-down", "0"])

    def test_undo_a_delete(self):
        self.page.on("dialog", lambda d: d.accept())
        self.page.click('[data-action="q-delete"][data-index="1"]')
        self.assertEqual(self.questions(), ["Fotball?"])
        self.assertIn("Slettet spørsmålet «Tennis?»", self.page.inner_text(".builder-announce"))
        self.page.click('.builder-announce [data-action="undo"]')
        self.assertEqual(self.questions(), ["Fotball?", "Tennis?"])
        self.wait_saved()
        self.assertEqual(len(self.drafts()[0]["quiz"]["categories"][0]["questions"]), 2)
        # Ctrl+Z outside the fields undoes too.
        self.page.click('[data-action="cat-dup"]')
        self.assertEqual(self.page.locator('[data-action="cat-show"]').count(), 3)
        self.page.focus('[data-action="cat-show"][data-index="0"]')
        self.page.keyboard.press("Control+z")
        self.assertEqual(self.page.locator('[data-action="cat-show"]').count(), 2)

    def test_copies_and_limits(self):
        self.page.click('[data-action="cat-dup"]')
        self.assertEqual(self.page.input_value('[data-path="categories.1.name"]'), "Sport (kopi)")
        self.assertEqual(self.focused(), ["INPUT", "categories.1.name", None])
        self.page.click('.builder-question[data-qi="0"] .builder-more summary')
        self.page.click('[data-action="q-dup"][data-index="0"]')
        self.assertEqual(self.questions(), ["Fotball?", "Fotball?", "Tennis?"])
        for i in range(17):
            self.page.fill(".ghost .builder-q-question", f"Nr. {i}")
        self.assertEqual(self.page.locator(".builder-question").count(), 20)  # full: no empty row
        self.assertIn("full (maks 20 spørsmål)", self.page.inner_text(".builder-hint"))
        self.assertTrue(self.page.locator('[data-action="q-dup"]').first.is_disabled())

    def test_problems_in_norwegian_before_sending(self):
        sent = []
        self.page.on("request", lambda r: sent.append(r) if r.method == "POST" else None)
        self.page.click('[data-action="cat-show"][data-index="1"]')
        self.page.fill('[data-path="categories.1.questions.2.answer"]', " ")
        self.page.click('[data-action="cat-show"][data-index="0"]')
        self.page.click("button[type=submit]")
        self.page.wait_for_selector(".builder-problems:not([hidden])")
        self.assertEqual(self.page.inner_text(".builder-problems li"), "«Geografi», 300: Skriv svaret.")
        self.assertEqual(self.page.inner_text(".builder-problems-link"), "1 ting å rette")
        self.assertIn("has-problem", self.page.get_attribute('[data-action="cat-show"][data-index="1"]', "class"))
        self.assertEqual(sent, [])  # never sent to the server

        self.page.click(".builder-problems li a")  # goes to Geografi, question 300, and focuses the answer
        self.assertEqual(self.focused(), ["TEXTAREA", "categories.1.questions.2.answer", None])
        self.assertEqual(self.page.get_attribute('[data-path="categories.1.questions.2.answer"]', "aria-invalid"), "true")
        self.page.fill('[data-path="categories.1.questions.2.answer"]', "Galdhøpiggen")
        self.assertTrue(self.page.is_hidden(".builder-problems"))
        self.page.click("button[type=submit]")
        self.page.wait_for_selector("#builder-saved:not([hidden])")

    def test_the_servers_problems_open_their_question(self):
        (self.media / "80s/take on me.mp3").unlink()  # the server finds it gone
        self.page.click('[data-action="cat-show"][data-index="1"]')
        self.page.click("button[type=submit]")
        self.page.wait_for_selector(".builder-problems:not([hidden])")
        self.assertIn("question #2, 'audio': audio file not found", self.page.inner_text(".builder-problems"))
        self.page.click(".builder-problems li a")
        self.assertEqual(self.focused(), ["INPUT", "categories.0.questions.1.audio", None])  # in the popup
        self.page.locator("#builder-part").get_by_role("radio", name="Ingen").check()
        self.close_part()
        self.assertTrue(self.page.is_hidden(".builder-problems"))

    def test_final_only_when_wanted(self):
        self.page.click('[data-action="final-show"]')
        self.assertTrue(self.page.url.endswith("/finale"))
        self.assertTrue(self.page.is_hidden(".builder-final"))
        self.page.check('[data-path="finalOn"]')
        self.assertTrue(self.page.is_visible('[data-path="final.question"]'))
        self.page.reload()
        self.page.wait_for_selector('[data-path="final.question"]')


class MenuTest(BrowserTest):
    def test_the_menu_closes_on_escape_and_outside(self):
        self.put_draft(QUIZ, origin="kilde")
        menu = self.page.locator(".builder-head .builder-more-menu")
        self.page.click(".builder-head .builder-more summary")
        self.assertTrue(menu.is_visible())
        self.page.keyboard.press("Escape")
        self.assertTrue(menu.is_hidden())
        self.assertEqual(self.page.evaluate("document.activeElement.tagName"), "SUMMARY")
        self.page.click(".builder-head .builder-more summary")
        self.page.click("#b-title")
        self.assertTrue(menu.is_hidden())


class PhoneTest(BrowserTest):
    def setUp(self):
        super().setUp()
        self.page.set_viewport_size({"width": 390, "height": 844})
        self.put_draft(QUIZ, origin="kilde")

    def test_the_row_of_categories_scrolls_to_the_one_shown(self):
        names = ["Sport", "Geografi", "Historie", "Film og TV", "Musikk", "Mat og drikke"]
        self.put_draft({**QUIZ, "categories": [{**QUIZ["categories"][0], "name": name} for name in names]})
        chip = self.page.locator('[data-action="cat-show"][data-index="5"]')
        chip.click()  # scrolls the row first, as a thumb would
        self.assertEqual(self.page.input_value('[data-path="categories.5.name"]'), "Mat og drikke")
        self.page.fill('[data-path="categories.5.name"]', "Mat")  # typing draws the row again, and it stays put
        self.page.reload()
        self.page.wait_for_selector('[data-path="categories.5.name"]')
        box = chip.bounding_box()
        self.assertGreaterEqual(box["x"], 0)
        self.assertLessEqual(box["x"] + box["width"], 390)
        # Only the row scrolls sideways, never the page.
        self.assertEqual(self.page.evaluate("document.querySelector('main').scrollWidth - document.querySelector('main').clientWidth"), 0)

    def test_save_button_and_buttons_are_in_reach(self):
        self.page.evaluate("document.querySelector('main').scrollTo(0, 99999)")
        box = self.page.locator("button[type=submit]").bounding_box()
        self.assertGreaterEqual(box["y"], 0)  # still there at the end of the page
        self.assertLessEqual(box["x"] + box["width"], 390)
        for button in self.page.locator(".builder-form .tool:visible, .builder-q-picture:visible, .builder-form .start").all():
            size = button.bounding_box()
            self.assertGreaterEqual(min(size["width"], size["height"]), 44, button.inner_text())
        self.assertEqual(self.page.evaluate("document.documentElement.scrollWidth"), 390)  # no sideways scroll
        # The popup is a sheet from the bottom, with one of the two pictures at a time.
        part = self.open_part(0, "answer-image")
        box = part.bounding_box()
        self.assertEqual((box["x"], box["width"], round(box["y"] + box["height"])), (0, 390, 844))
        self.assertTrue(part.locator('[data-key="answer_image"]').is_visible())
        self.assertTrue(part.locator('[data-key="image"]').is_hidden())
        part.get_by_role("radio", name="Spørsmålet").check()
        self.assertTrue(part.locator('[data-key="image"]').is_visible())


class ImportTest(BrowserTest):
    """Copying whole categories from the stored quizzes into the draft."""

    OTHER: ClassVar[dict] = {"title": "Bibliotek", "categories": [
        {"name": "Film", "questions": [{"value": 100, "question": "Regissør av Jaws?", "answer": "Spielberg"},
                                       {"value": 200, "question": "Fotball?", "answer": "Ja"}]},
    ]}

    def setUp(self):
        super().setUp()
        self.api_save(self.OTHER)

    def open_import(self):
        self.page.click('.builder-nav [data-action="import"]')
        self.page.wait_for_selector("#builder-import .builder-import-cat")

    def add(self, name):
        self.open_import()
        self.page.locator("#builder-import .builder-import-cat", has_text=name).get_by_role("button").click()

    def draft_quiz(self):
        self.wait_saved()
        return self.drafts()[0]["quiz"]

    def test_find_a_category_and_undo(self):
        self.put_draft({"title": "Ny", "categories": [{"name": "Egen", "questions": [
            {"value": 100, "question": "Lengste elv?", "answer": "Glomma"}]}]})
        self.api_save({**QUIZ, "title": "Kilde (kopi)"})  # the same categories: listed once
        self.open_import()
        cats = self.page.locator(".builder-import-cat")
        self.assertEqual(cats.locator("h3").all_inner_texts(), ["Film", "Sport", "Geografi"])
        self.assertIn("også i «Kilde (kopi)»", cats.nth(1).inner_text())
        self.page.keyboard.type("elv")  # in a question
        self.assertEqual(cats.locator("h3").all_inner_texts(), ["Geografi"])
        self.assertIn("Finnes allerede i «Egen»", cats.inner_text())
        self.page.fill(".builder-import-search", "xyzzy")
        self.assertIn("Ingen treff", self.page.inner_text(".builder-import-note"))
        self.page.fill(".builder-import-search", "kilde geo")  # the quiz and the category
        cats.get_by_role("button", name="Legg til").click()
        self.assertFalse(self.page.locator("#builder-import").is_visible())
        self.assertEqual(self.page.input_value('[data-path="categories.1.name"]'), "Geografi")
        self.assertEqual(self.page.locator(".builder-question.fresh").count(), 3)
        self.assertIn("La til kategorien «Geografi» fra «Kilde».", self.page.inner_text(".builder-announce"))
        self.assertEqual([c["name"] for c in self.draft_quiz()["categories"]], ["Egen", "Geografi"])
        self.assertEqual(self.drafts()[0]["imports"][0]["slug"], "kilde")
        self.page.click('.builder-announce [data-action="undo"]')
        self.assertEqual([c["name"] for c in self.draft_quiz()["categories"]], ["Egen"])

    def test_same_named_categories_stay_apart_and_keep_their_music(self):
        self.api_save({"title": "Tvillinger", "categories": [
            {"name": "Lik", "questions": [{"value": 100, "question": "En?", "answer": "1"}]},
            {"name": "Lik", "questions": [{"value": 200, "question": "To?", "answer": "2",
                                           "audio": "80s/take on me.mp3", "start": 5, "end": 20}]}]})
        self.put_draft({"title": "Ny", "categories": []})
        self.add("To?")
        [cat] = self.draft_quiz()["categories"]
        [q] = cat["questions"]
        self.assertEqual({k: q[k] for k in ("value", "question", "source", "audio", "start", "end")},
                         {"value": "200", "question": "To?", "source": "audio", "audio": "80s/take on me.mp3",
                          "start": "5", "end": "20"})

    def test_a_full_quiz_says_why(self):
        self.put_draft({"title": "Full", "categories": [{"name": f"K{i}", "questions": []} for i in range(12)]})
        self.open_import()
        self.assertIn("allerede 12 kategorier", self.page.inner_text(".builder-import-limit"))
        self.assertTrue(self.page.locator('[data-import="add"]').first.is_disabled())
        self.page.go_back()  # doesn't leave the page locked behind the popup
        self.page.wait_for_function("!document.querySelector('#builder-import').open")

    def test_build_a_quiz_from_others_and_save_it(self):
        """The plan's goal: two categories and a few questions from other quizzes, edited, reloaded and
        saved, and neither source quiz changes."""
        sources = (self.api_quiz("kilde"), self.api_quiz("bibliotek"))
        self.new_draft()
        self.page.fill("#b-title", "Satt sammen")
        self.page.on("dialog", lambda d: d.accept())
        self.page.click('[data-action="cat-delete"]')  # the empty category of a new quiz
        self.add("Sport")
        self.add("Geografi")
        self.page.click('.ghost [data-action="q-bank"]')  # and one question
        self.page.locator("#builder-bank [role=option]", has_text="Jaws").click()
        self.page.fill('[data-path="categories.1.questions.3.answer"]', "Steven Spielberg")
        self.wait_saved()
        self.page.reload()
        self.page.wait_for_selector("#builder-editor:not([hidden])")
        self.page.click("button[type=submit]")
        self.page.wait_for_selector("#builder-saved:not([hidden])")

        saved = self.api_quiz("satt-sammen")
        self.assertEqual([c["name"] for c in saved["categories"]], ["Sport", "Geografi"])
        self.assertEqual(saved["categories"][1]["questions"][3],
                         {"value": 400, "question": "Regissør av Jaws?", "answer": "Steven Spielberg"})
        self.assertEqual(saved["categories"][0]["questions"][1]["audio"], "80s/take on me.mp3")
        self.assertEqual((self.api_quiz("kilde"), self.api_quiz("bibliotek")), sources)


class BankTest(BrowserTest):
    """🔍 in an empty row: one question from any stored quiz, with its pictures and music."""

    OTHER: ClassVar[dict] = {"title": "Filmkveld", "categories": [
        {"name": "Film", "questions": [
            {"value": 400, "question": "Hvem laget Haisommer?", "answer": "Spielberg", "image": "hai.jpg",
             "answer_image": "fasit.jpg", "youtube": "dQw4w9WgXcQ", "start": 3, "end": 9},
            {"value": 200, "question": "Fotball?", "answer": "Ja"}]}],  # also in Kilde
        "final": {"category": "Elver", "question": "Verdens lengste?", "answer": "Nilen"}}

    def setUp(self):
        super().setUp()
        for name in ("hai.jpg", "fasit.jpg"):
            Image.new("RGB", (60, 40), (10, 120, 200)).save(self.media / name, "JPEG")
        self.api_save(self.OTHER)
        self.put_draft({"title": "Ny", "categories": [{"name": "Blandet", "questions": [
            {"value": 100, "question": "Lengste elv?", "answer": "Glomma"}, {"value": 250}]}]})
        self.options = self.page.locator("#builder-bank [role=option]")

    def open_bank(self, qi):
        self.page.click(f'[data-action="q-bank"][data-index="{qi}"]')
        self.options.first.wait_for()

    def questions(self):
        self.wait_saved()
        return self.drafts()[0]["quiz"]["categories"][0]["questions"]

    def test_the_keyboard_finds_and_picks_with_media(self):
        self.open_bank(1)
        self.assertIn("Til Blandet · 250 poeng", self.page.inner_text("#builder-bank"))
        self.assertEqual(self.options.count(), 7)  # five in Kilde, three in Filmkveld, one of them the same
        self.assertIn("også i «Kilde»", self.options.filter(has_text="Fotball?").inner_text())
        self.assertIn("Finnes allerede i «Blandet»", self.options.filter(has_text="Glomma").inner_text())
        self.page.keyboard.press("Enter")  # nothing searched for or chosen: nothing happens
        self.assertTrue(self.page.is_visible("#builder-bank"))
        self.page.keyboard.type("film spielb")  # across fields and quizzes
        self.assertEqual(self.options.count(), 1)
        self.assertEqual(self.options.locator("mark").all_inner_texts(), ["Spielb"])
        self.page.keyboard.press("Enter")
        self.assertTrue(self.page.is_hidden("#builder-bank"))
        self.assertEqual(self.page.evaluate("document.activeElement.dataset.path"), "categories.0.questions.1.question")
        self.assertEqual(self.questions()[1], {
            "value": "250", "question": "Hvem laget Haisommer?", "answer": "Spielberg", "source": "youtube",
            "youtube": "dQw4w9WgXcQ", "audio": "", "start": "3", "end": "9", "image": "hai.jpg",
            "answer_image": "fasit.jpg", "place": "", "radius": "", "area": ""})
        self.assertEqual(self.drafts()[0]["imports"][0]["slug"], "filmkveld")
        self.page.click('.builder-announce [data-action="undo"]')
        self.assertEqual(self.questions()[1]["question"], "")

    def test_a_tap_fills_the_row_at_the_end(self):
        self.open_bank(2)
        self.page.keyboard.type("ELV")  # the final's category, and a question in Kilde
        self.assertEqual(self.options.count(), 2)
        self.options.filter(has_text="Nilen").click()
        self.assertEqual([(q["value"], q["question"]) for q in self.questions()],
                         [("100", "Lengste elv?"), ("250", ""), ("350", "Verdens lengste?")])
        self.assertTrue(self.page.is_visible('.ghost [data-action="q-bank"]'))  # a new empty row under it

    def test_filter_on_music_and_pictures(self):
        self.open_bank(1)
        music = self.page.get_by_role("group", name="Musikk")
        picture = self.page.get_by_role("group", name="Bilde")
        note = self.page.locator("#builder-bank .builder-bank-note")
        music.get_by_role("radio", name="Med").check()
        self.assertEqual(self.options.count(), 2)  # Tennis? and Haisommer
        self.assertEqual(note.inner_text(), "2 treff")
        picture.get_by_role("radio", name="Uten").check()
        self.assertEqual(self.options.count(), 1)
        self.assertIn("Tennis?", self.options.inner_text())
        self.page.fill("#builder-bank input[type=search]", "haisommer")  # together with the search
        self.assertIn("velg Alle", note.inner_text())
        picture.get_by_role("radio", name="Med").check()
        self.assertEqual(self.options.count(), 1)
        music.get_by_role("radio", name="Uten").check()
        self.assertEqual(self.options.count(), 0)
        self.page.fill("#builder-bank input[type=search]", "")
        picture.get_by_role("radio", name="Uten").check()
        self.assertEqual(self.options.count(), 5)
        self.page.click('[data-bank="close"]')
        self.open_bank(1)  # the next time too
        self.assertEqual(self.options.count(), 5)
        self.assertTrue(music.get_by_role("radio", name="Uten").is_checked())

    def test_only_empty_rows_offer_it(self):
        button = self.page.locator('[data-action="q-bank"][data-index="1"]')
        self.assertTrue(self.page.is_hidden('[data-action="q-bank"][data-index="0"]'))
        self.page.fill('[data-path="categories.0.questions.1.answer"]', "Noe")
        self.assertTrue(button.is_hidden())
        self.page.fill('[data-path="categories.0.questions.1.answer"]', "")
        self.assertTrue(button.is_visible())
        self.open_bank(1)
        self.page.keyboard.type("xyzzy")
        self.assertIn("Ingen treff", self.page.inner_text("#builder-bank .builder-bank-note"))
        self.page.click('[data-bank="close"]')
        self.assertEqual(self.page.evaluate("document.activeElement.dataset.action"), "q-bank")
        self.open_bank(1)
        self.page.go_back()  # doesn't leave the page locked behind the popup
        self.page.wait_for_function("!document.querySelector('#builder-bank').open")

    def test_the_bank_cannot_be_fetched(self):
        self.page.route("**/api/questions", lambda route: route.fulfill(status=500, body="nei"))
        self.page.click('[data-action="q-bank"][data-index="1"]')
        self.page.wait_for_selector("#builder-bank .builder-bank-note:has-text('Fikk ikke hentet spørsmålene')")

    def test_a_new_quiz_and_a_new_category_start_with_one_empty_row(self):
        self.new_draft()
        rows = self.page.locator(".builder-question")
        self.assertEqual(rows.count(), 1)
        self.assertEqual(self.page.input_value(".builder-q-value"), "100")
        self.assertEqual(self.page.inner_text(".builder-progress"), "Ingen spørsmål ennå")
        self.page.click('[data-action="cat-add"]')
        self.assertEqual(rows.count(), 1)
        self.page.fill(".builder-q-question", "Først?")
        self.assertEqual(rows.count(), 2)
        self.assertEqual(self.page.input_value(".ghost .builder-q-value"), "200")


class LibraryTest(BrowserTest):
    """The stored quizzes on the start page: searching them, and copying one."""

    def test_search_the_stored_quizzes(self):
        self.api_save({**QUIZ, "title": "Julekviss"})
        self.open_builder()
        names = self.page.locator("#quiz-table tbody tr:visible th a > span")
        self.assertEqual(names.all_inner_texts(), ["Julekviss", "Kilde"])  # the last one changed first
        self.page.fill("#quiz-search", "jule")
        self.assertEqual(names.all_inner_texts(), ["Julekviss"])
        self.page.fill("#quiz-search", "geografi")  # category names count too
        self.assertEqual(names.count(), 2)
        self.page.get_by_role("columnheader", name="Kviss").get_by_role("button").click()
        self.page.get_by_role("columnheader", name="Kviss").get_by_role("button").click()
        self.assertEqual(names.all_inner_texts(), ["Kilde", "Julekviss"])
        self.page.fill("#quiz-search", "ingenting")
        self.assertTrue(self.page.is_visible("#quiz-none"))

    def test_the_whole_line_opens_a_stored_quiz(self):
        self.open_builder()
        self.page.locator("#quiz-table tbody td.number").first.click()
        self.page.wait_for_url("**/kviss/rediger/kilde*")
        self.page.wait_for_selector("#builder-editor:not([hidden])")

    def test_drafts_are_lines_that_open_and_can_be_deleted(self):
        self.put_draft({**QUIZ, "title": "Halvferdig"})
        self.page.click(".builder-back")
        self.page.wait_for_selector("#builder-start:not([hidden])")
        line = self.page.locator("#builder-drafts tbody tr")
        self.assertEqual(line.locator("td.number").all_inner_texts(), ["5", "1", "–"])  # questions, music, pictures
        line.locator("td.date").click()
        self.page.wait_for_selector("#builder-editor:not([hidden])")
        self.page.click(".builder-back")
        self.page.wait_for_selector("#builder-start:not([hidden])")
        self.page.once("dialog", lambda d: d.accept())
        line.get_by_role("button", name="Slett utkastet «Halvferdig»").click()
        self.page.wait_for_selector("#builder-drafts", state="hidden")
        self.assertTrue(self.page.is_visible("text=Ingen utkast."))
        self.assertEqual(self.drafts(), [])

    def test_the_lists_fill_a_wide_screen_and_fit_a_phone(self):
        self.page.set_viewport_size({"width": 2000, "height": 900})
        self.open_builder()
        box = self.page.locator(".quiz-table-box:visible").bounding_box()
        self.assertLess(abs(2000 - box["width"] - 2 * box["x"]), 20)
        self.page.set_viewport_size({"width": 390, "height": 844})
        self.assertLessEqual(self.page.evaluate("document.documentElement.scrollWidth"), 390)
        self.assertTrue(self.page.get_by_role("button", name="Kopi: lag en kopi av «Kilde»").is_visible())

    def test_a_copy_is_a_new_quiz(self):
        self.open_builder()
        self.page.click('[data-action="quiz-copy"][data-slug="kilde"]')
        self.page.wait_for_selector("#builder-editor:not([hidden])")
        self.assertEqual(self.page.input_value("#b-title"), "Kilde (kopi)")
        self.assertIn("En kopi av «Kilde»", self.page.inner_text(".builder-replaces"))
        self.page.click('[data-action="cat-show"][data-index="1"]')
        self.page.fill('[data-path="categories.1.name"]', "Geografi 2")
        self.page.click("button[type=submit]")
        self.page.wait_for_selector("#builder-saved:not([hidden])")
        self.assertEqual(self.api_quiz("kilde-kopi")["categories"][1]["name"], "Geografi 2")
        self.assertEqual(self.api_quiz("kilde")["categories"][1]["name"], "Geografi")


class BoardPreviewTest(BrowserTest):
    def test_the_board_as_on_tv(self):
        self.put_draft({**QUIZ, "categories": [*QUIZ["categories"], {"name": "Tom", "questions": [
            {"value": 100, "question": "Uten svar?"}]}]}, origin="kilde")
        self.page.click('[data-action="preview"]')
        board = self.page.locator("#builder-board .board")
        self.assertEqual(board.locator(".cat").all_inner_texts(), ["SPORT", "GEOGRAFI", "TOM"])
        self.assertEqual(board.locator("button.cell").count(), 6)
        self.assertEqual(board.locator(".cell.empty").count(), 3)  # 3 rows × 3 columns, 6 questions
        notes = self.page.inner_text(".builder-board-notes")
        self.assertIn("«Sport» og «Tom» har færre spørsmål", notes)
        self.assertIn("Ruter med rød kant mangler noe.", notes)
        box = board.bounding_box()
        self.assertAlmostEqual(box["width"] / box["height"], 16 / 9, places=1)
        board.locator('button.cell[data-ci="2"]').click()  # goes to the question
        self.assertFalse(self.page.locator("#builder-board").is_visible())
        self.assertEqual(self.page.input_value('[data-path="categories.2.questions.0.question"]'), "Uten svar?")


class PictureTest(BrowserTest):
    """🖼 Bilder: uploading a picture to a question and the final, picking one on the server, and removing it."""

    def setUp(self):
        super().setUp()
        Image.new("RGB", (60, 40), (10, 120, 200)).save(self.media / "kraake.jpg", "JPEG")
        self.put_draft(QUIZ, origin="kilde")  # a draft from before pictures: no picture fields yet

    def photo(self, name):
        path = self.tmp / name
        exif = Image.Exif()
        exif[0x010F] = "PhoneCo"
        Image.new("RGB", (3000, 2000), (200, 200, 200)).save(path, "JPEG", exif=exif)
        return path

    def test_upload_pick_and_remove(self):
        part = self.open_part(0, "image")
        box = part.locator('[data-key="image"]')
        name = box.locator(".builder-picture-name span")
        box.locator(".builder-picture-input").set_input_files(str(self.photo("Måke på taket.JPG")))
        box.locator(".builder-picture-status", has_text="Lastet opp").wait_for()
        self.assertEqual(name.inner_text(), "make-pa-taket.jpg")
        self.assertIn("JPEG, 1920 × 1280", box.locator(".builder-picture-status").inner_text())
        box.locator(".builder-picture-preview:not([hidden])").wait_for()
        self.assertNotIn(b"PhoneCo", (self.media / "make-pa-taket.jpg").read_bytes())

        # Until the answer has its own picture, the TV keeps the question's.
        answer = part.locator('[data-key="answer_image"]')
        self.assertIn("Spørsmålsbildet blir stående", answer.inner_text())
        self.assertTrue(answer.locator(".builder-picture-preview").get_attribute("src").endswith("make-pa-taket.jpg"))
        answer.locator('[data-action="picture-pick"]').click()  # one already on the server, picked by sight
        files = part.locator(".builder-pick-file")
        files.first.wait_for()
        self.assertEqual(files.count(), 2)
        self.page.keyboard.type("kra")
        files.filter(has_text="make-pa-taket").wait_for(state="detached")
        files.click()
        self.assertTrue(part.locator(".builder-pick").is_hidden())
        self.assertEqual(answer.locator(".builder-picture-name span").inner_text(), "kraake.jpg")
        self.close_part()
        row = self.page.locator('.builder-question[data-qi="0"]')
        self.assertEqual(row.locator(".builder-q-picture img").count(), 2)
        self.assertIn("🖼", self.page.inner_text('[data-action="cat-show"][data-index="0"]'))

        # A picture that is gone from the server is caught before saving.
        self.open_part(0, "image")
        box.locator('[data-action="picture-clear"]').click()
        self.assertEqual(name.inner_text(), "Ingen")
        self.close_part()
        self.wait_saved()
        self.assertEqual(self.drafts()[0]["quiz"]["categories"][0]["questions"][0]["image"], "")
        self.page.evaluate("""() => {
            const list = JSON.parse(localStorage.getItem('kviss.utkast'));
            list[0].quiz.categories[0].questions[0].image = 'finnes-ikke.jpg';
            localStorage.setItem('kviss.utkast', JSON.stringify(list));
        }""")
        self.page.reload()
        self.page.wait_for_selector("#builder-editor:not([hidden])")
        self.page.click("button[type=submit]")
        self.page.wait_for_selector(".builder-problems:not([hidden])")
        self.page.click(".builder-problems li a")  # opens the popup at that picture
        self.assertTrue(part.is_visible())
        box.locator('[data-action="picture-clear"]').click()
        self.close_part()
        self.assertTrue(self.page.is_hidden(".builder-problems"))

        self.page.click("button[type=submit]")
        self.page.wait_for_selector("#builder-saved:not([hidden])")
        saved = self.api_quiz("kilde")["categories"][0]["questions"][0]
        self.assertEqual(saved, {"value": 100, "question": "Fotball?", "answer": "Ja", "answer_image": "kraake.jpg"})

    def test_an_upload_finishes_after_the_popup_is_closed(self):
        held = []
        self.page.route("**/api/media/bilde", lambda route: held.append(route) if route.request.method == "POST" else route.continue_())
        part = self.open_part(0, "image")
        part.locator('[data-key="image"] .builder-picture-input').set_input_files(str(self.photo("sen.jpg")))
        part.locator(".builder-picture-status", has_text="Laster opp").wait_for()
        self.close_part()
        held[0].continue_()
        self.page.wait_for_selector('.builder-question[data-qi="0"] .builder-q-picture img')
        self.wait_saved()
        self.assertEqual(self.drafts()[0]["quiz"]["categories"][0]["questions"][0]["image"], "sen.jpg")

    def test_final_pictures(self):
        self.page.click('[data-action="final-show"]')
        self.page.check('[data-path="finalOn"]')
        self.page.fill('[data-path="final.category"]', "Fugler")
        self.page.fill('[data-path="final.question"]', "Hvilken fugl?")
        self.page.fill('[data-path="final.answer"]', "Kråke")
        final = self.page.locator(".builder-final")
        self.assertIn("bare på TV-en", final.inner_text())
        self.assertEqual(final.locator(".builder-tv-answer").inner_text(), "Kråke")  # follows what is typed
        final.locator(".builder-picture-input").first.set_input_files(str(self.photo("flagg.png")))
        name = final.locator(".builder-picture-name span").first
        final.locator(".builder-picture-status", has_text="Lastet opp").wait_for()
        self.wait_saved()
        self.page.reload()  # kept in the draft, and shown again
        self.page.wait_for_selector(".builder-final")
        self.assertEqual(name.inner_text(), "flagg.jpg")
        self.page.click("button[type=submit]")
        self.page.wait_for_selector("#builder-saved:not([hidden])")
        self.assertEqual(self.api_quiz("kilde")["final"],
                         {"category": "Fugler", "question": "Hvilken fugl?", "answer": "Kråke", "image": "flagg.jpg"})
