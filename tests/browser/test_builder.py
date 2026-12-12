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
