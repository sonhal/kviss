"""/statistikk in a real browser: the filter and the chart readout from static/stats.js."""

from tests.browser.support import BrowserTest


class StatsTest(BrowserTest):
    def setUp(self):
        super().setUp()
        # Two finished games of A and B, on the QUIZ board (2 + 3 questions).
        for scorers in ([0, 0, 1, 0, 1], [1, 1, 1, 0, 0]):
            self.client.post("/nytt/kilde", data={"players": "A\nB"}, headers=self.auth)
            code = self.app.config["KVISS"].latest().code
            tiles = [(0, 0), (0, 1), (1, 0), (1, 1), (1, 2)]
            for (c, r), player in zip(tiles, scorers):
                self.client.post(f"/rom/{code}/sporsmal/{c}/{r}/judge", headers=self.auth,
                                 data={"result": "correct", "player": str(player)})

    def test_ticking_a_player_filters_at_once(self):
        self.page.goto("/statistikk")
        self.assertFalse(self.page.is_visible(".stats-filter-actions button"))  # no need to press Vis
        with self.page.expect_navigation():
            self.page.click(".stats-chip:has-text('B')")
        self.assertTrue(self.page.url.endswith("/statistikk?spiller=B"))
        self.assertEqual(self.page.locator(".stats-leaderboard tbody tr").count(), 1)

    def test_chart_readout_follows_the_pointer_and_the_keys(self):
        self.page.goto("/statistikk")
        chart = self.page.locator("[data-chart='cumulative']")
        tip = chart.locator(".chart-tooltip")
        self.assertFalse(tip.is_visible())
        chart.scroll_into_view_if_needed()
        box = chart.locator("svg").bounding_box()
        self.page.mouse.move(box["x"] + 60, box["y"] + box["height"] / 2)  # near the first game
        self.assertTrue(tip.is_visible())
        self.assertEqual(tip.locator(".chart-tooltip-row strong").all_inner_texts(), ["500", "400"])
        self.assertEqual(chart.locator(".chart-focus").count(), 2)
        chart.locator("svg").focus()
        self.page.keyboard.press("ArrowRight")
        self.assertEqual(tip.locator(".chart-tooltip-row strong").all_inner_texts(), ["1000", "800"])
        self.page.mouse.move(0, 0)
        self.page.keyboard.press("Tab")
        self.assertFalse(tip.is_visible())
