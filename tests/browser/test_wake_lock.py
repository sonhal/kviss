"""The host view keeps the screen on (static/app.js), also where the browser only allows it after a tap."""

from tests.browser.support import BrowserTest

# A stand-in for the Wake Lock API. With `needsTap` it refuses requests made without a tap, like Safari on iPhone.
FAKE = """(needsTap) => {
  window.locks = [];
  Object.defineProperty(navigator, "wakeLock", { value: { request: async () => {
    if (needsTap && !navigator.userActivation.isActive) throw new DOMException("no tap", "NotAllowedError");
    const lock = new EventTarget();
    lock.released = false;
    lock.drop = () => { lock.released = true; lock.dispatchEvent(new Event("release")); };
    window.locks.push(lock);
    return lock;
  } } });
}"""


class WakeLockTest(BrowserTest):
    def open_host(self, needs_tap):
        self.client.post("/nytt/kilde", data={"players": "A\nB"}, headers=self.auth)
        self.page.add_init_script(f"({FAKE})({str(needs_tap).lower()})")
        self.page.goto(f"/rom/{self.app.config['KVISS'].latest().code}/vert")
        self.button = self.page.get_by_role("button", name="Hold skjermen på")

    def locks(self):
        return self.page.evaluate("locks.length")

    def test_on_without_a_tap_where_the_browser_allows_it(self):
        self.open_host(needs_tap=False)
        self.page.wait_for_function("locks.length === 1")
        self.assertFalse(self.button.is_visible())
        self.page.click("h1")
        self.assertEqual(self.locks(), 1)  # one lock is enough

    def test_the_button_turns_it_on_where_a_tap_is_needed(self):
        self.open_host(needs_tap=True)
        self.button.wait_for(state="visible")
        self.assertEqual(self.locks(), 0)
        self.button.click()
        self.button.wait_for(state="hidden")
        self.assertEqual(self.locks(), 1)

    def test_a_dropped_lock_is_taken_again(self):
        self.open_host(needs_tap=False)
        self.page.wait_for_function("locks.length === 1")
        self.page.evaluate("locks[0].drop()")
        self.assertTrue(self.button.is_visible())
        self.page.wait_for_function("locks.length === 2")  # by itself, after a few seconds
        self.button.wait_for(state="hidden")
