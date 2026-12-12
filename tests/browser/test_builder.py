"""The quiz builder (/lag) in a real browser: what only shows with the page's own JavaScript running."""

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
        """Hold every POST /lag until it is let go, so the page can be used while it waits."""
        held = []

        def handle(route):
            if route.request.method == "POST":
                held.append(route)
            else:
                route.continue_()
        self.page.route("**/lag", handle)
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
        self.assertIn("endrer «Første»", self.page.inner_text("#builder-drafts"))


class AudioPickerTest(BrowserTest):
    """The audio field lists the files on the server and filters them as you type."""

    def music_question(self):
        self.put_draft(QUIZ, origin="kilde")  # an edit of the stored quiz, so saving replaces it
        question = self.page.locator(".builder-question").nth(1)  # Sport, 200: plays 80s/take on me.mp3
        field = question.locator('[role="combobox"]')
        return question, field

    def test_typing_filters_and_the_keyboard_picks(self):
        question, field = self.music_question()
        field.fill("")
        field.focus()
        listbox = question.locator('[role="listbox"]')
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
        question.locator('[role="option"]', has_text="applaus.wav").click()
        self.assertEqual(field.input_value(), "applaus.wav")
        self.assertTrue(question.locator('[role="listbox"]').is_hidden())

    def test_no_match_and_a_name_typed_by_hand(self):
        question, field = self.music_question()
        field.fill("finnes ikke")
        self.page.wait_for_selector("text=Ingen treff")
        field.press("Escape")
        self.assertEqual(field.input_value(), "finnes ikke")
        self.assertTrue(question.locator('[role="listbox"]').is_hidden())

    def test_without_the_list_the_field_still_works(self):
        self.page.route("**/lag/lyd", lambda route: route.fulfill(status=500, body="nei"))
        question, field = self.music_question()
        field.focus()
        self.page.wait_for_selector("text=Fant ikke lydfilene")
        field.fill("80s/take on me.mp3")
        self.page.click("button[type=submit]")
        self.page.wait_for_selector("#builder-saved:not([hidden])")
        self.assertEqual(self.api_quiz("kilde")["categories"][0]["questions"][1]["audio"], "80s/take on me.mp3")
