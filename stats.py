"""Statistics across games for /statistikk: who plays, who wins, which categories suit whom, and how it
develops over time.

Everything is worked out from the games table each time the page is opened. A game stores what is needed:
who answered each question right (state["used"]) and wrong (state["wrong"]), Daily Double bets, the final,
and the end scores. It doesn't keep the order the questions were played in (only the last few undo steps),
so trends go game by game, not question by question.

A player is a name. The same name in another game is the same player, whatever its letter case or spacing,
so "Ola", "ola " and "OLA" are one player, shown with the spelling of their latest game.
"""

import json
import math
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import UTC, datetime

SERIES_SLOTS = 8  # colours in the charts (style.css --series-1..8); more players than that are not charted
FORM_GAMES = 5  # the latest placings shown per player
MIN_ACCURACY_ANSWERS = 5  # answers needed to compete for the best hit rate


def player_key(name):
    """The name that identifies a player across games."""
    return " ".join(name.split()).casefold()


def category_key(name):
    return " ".join(name.split()).casefold()


# --- one game -----------------------------------------------------------------


@dataclass
class Answer:
    category: str  # as written in that game's quiz
    points: int  # won or lost: the tile's value, or the bet on a Daily Double
    correct: bool
    daily_double: bool


@dataclass
class PlayerGame:
    """One player's part in one game."""
    game: GameFacts
    key: str
    name: str
    score: int
    place: int
    answers: list = field(default_factory=list)
    final_wager: int | None = None
    final_correct: bool | None = None  # None: not in the final, or not judged

    @property
    def won(self):
        return self.game.finished and self.place == 1


@dataclass
class GameFacts:
    code: str
    name: str
    started_at: str
    date: str  # started_at as dd.mm.yy, in the app's time zone
    finished: bool  # played to the end; a game ended early has no winner
    players: list = field(default_factory=list)  # PlayerGame, in the game's own order


def parse_game(row, tz=UTC):
    """The facts of a games row, or None if nothing was scored in it. tz: for the date shown."""
    quiz = json.loads(row["quiz"])
    names = json.loads(row["players"])
    state = {"daily_doubles": [], "wagers": {}, "final": None, "pins": {}, **json.loads(row["state"])}
    scores = state["scores"]
    if not state["used"] and not state["wrong"] and not any(scores):
        return None
    facts = GameFacts(code=row["code"], name=row["name"] or quiz["title"], started_at=row["started_at"],
                      date=datetime.fromisoformat(row["started_at"]).astimezone(tz).strftime("%d.%m.%y"),
                      finished=bool(row["finished_at"]))
    # Tied scores share a place, as on the podium: 1, 1, 3.
    places = [1 + sum(other > score for other in scores) for score in scores]
    seen = set()
    for i, (name, score) in enumerate(zip(names, scores)):
        key = player_key(name)
        if key in seen:  # only possible with names that differ by spacing alone; count the first
            facts.players.append(None)
            continue
        seen.add(key)
        facts.players.append(PlayerGame(facts, key, " ".join(name.split()), score, places[i]))

    def player(i):
        return facts.players[i] if 0 <= i < len(facts.players) else None

    categories = quiz["categories"]
    for tile in sorted(set(state["used"]) | set(state["wrong"])):
        c, r = (int(n) for n in tile.split("-"))
        if not (0 <= c < len(categories) and 0 <= r < len(categories[c]["questions"])):
            continue
        bet = state["wagers"].get(tile)
        points = bet["amount"] if bet else categories[c]["questions"][r]["value"]
        cat = categories[c]["name"]
        winner, wrong = state["used"].get(tile), state["wrong"].get(tile, [])
        right = set() if winner is None else {winner}
        if tile in state["pins"]:  # a location question on the players' devices: before they became a race, several could be right
            right = {int(p) for p in state["pins"][tile]} - set(wrong)
        for p in sorted(right):
            if player(p):
                player(p).answers.append(Answer(cat, points, True, bool(bet)))
        for p in wrong:
            if player(p):
                player(p).answers.append(Answer(cat, points, False, bool(bet)))
    final = state["final"]
    if final:
        for p, correct in final.get("results", {}).items():
            pg = player(int(p))
            wager = final.get("wagers", {}).get(p)
            if pg and wager is not None:
                pg.final_wager, pg.final_correct = wager, correct
    facts.players = [p for p in facts.players if p]
    return facts


# --- one player across games ----------------------------------------------------


def _decimal(x, digits=1):
    """Norwegian style: a decimal comma."""
    return f"{x:.{digits}f}".replace(".", ",")


@dataclass
class CategoryStat:
    name: str
    net: int = 0
    correct: int = 0
    wrong: int = 0


@dataclass
class PlayerStats:
    key: str
    name: str
    first_seen: int  # the index of their first game, for a stable colour order
    games: list = field(default_factory=list)  # PlayerGame, oldest first
    slot: int | None = None  # 1..SERIES_SLOTS when charted

    @property
    def played(self):
        return len(self.games)

    @property
    def finished(self):
        return [pg for pg in self.games if pg.game.finished]

    @property
    def wins(self):
        return sum(pg.won for pg in self.games)

    @property
    def podiums(self):
        return sum(pg.place <= 3 for pg in self.finished)

    @property
    def total(self):
        return sum(pg.score for pg in self.games)

    @property
    def average(self):
        return self.total / self.played

    @property
    def best(self):
        return max(self.games, key=lambda pg: pg.score)

    @property
    def worst(self):
        return min(self.games, key=lambda pg: pg.score)

    @property
    def answers(self):
        return [a for pg in self.games for a in pg.answers]

    @property
    def correct(self):
        return sum(a.correct for a in self.answers)

    @property
    def wrong(self):
        return sum(not a.correct for a in self.answers)

    @property
    def accuracy(self):
        """Right answers out of all answers, or None without any."""
        given = self.correct + self.wrong
        return self.correct / given if given else None

    @property
    def daily_doubles(self):
        dd = [a for a in self.answers if a.daily_double]
        return sum(a.correct for a in dd), len(dd)

    @property
    def finals(self):
        played = [pg for pg in self.games if pg.final_correct is not None]
        return sum(pg.final_correct for pg in played), len(played)

    @property
    def form(self):
        """The latest placings, newest last."""
        return [{"place": pg.place, "of": len(pg.game.players), "finished": pg.game.finished,
                 "title": f"{pg.game.name} ({pg.game.date}): {pg.place}. plass, {pg.score} poeng"}
                for pg in self.games[-FORM_GAMES:]]

    @property
    def longest_streak(self):
        """The most wins in a row, counting the games played to the end."""
        best = run = 0
        for pg in self.finished:
            run = run + 1 if pg.won else 0
            best = max(best, run)
        return best

    @property
    def categories(self):
        """Points won and lost per category, best first."""
        stats = {}
        for a in self.answers:
            stat = stats.setdefault(category_key(a.category), CategoryStat(a.category))
            stat.name = a.category  # the latest spelling
            stat.net += a.points if a.correct else -a.points
            stat.correct += a.correct
            stat.wrong += not a.correct
        return sorted(stats.values(), key=lambda s: (-s.net, -s.correct, s.name.casefold()))

    @property
    def best_categories(self):
        return [c for c in self.categories if c.net > 0][:3]

    @property
    def worst_category(self):
        worst = self.categories[-1:] if self.categories else []
        return worst[0] if worst and worst[0].net < 0 else None

    def row(self):
        """The leaderboard row, formatted."""
        dd_won, dd_played = self.daily_doubles
        final_won, final_played = self.finals
        accuracy = self.accuracy
        return {
            "average": _decimal(self.average, 0) if self.average == int(self.average) else _decimal(self.average),
            "accuracy": f"{round(accuracy * 100)} %" if accuracy is not None else "–",
            "daily_doubles": f"{dd_won} av {dd_played}" if dd_played else "–",
            "finals": f"{final_won} av {final_played}" if final_played else "–",
        }


# --- charts ---------------------------------------------------------------------


def nice_ticks(low, high, count=5):
    """Round tick values that cover low..high, about `count` of them."""
    if low == high:
        low, high = low - 1, high + 1
    raw = (high - low) / max(count - 1, 1)
    magnitude = 10 ** math.floor(math.log10(raw))
    step = next(m * magnitude for m in (1, 2, 2.5, 5, 10) if m * magnitude >= raw)
    first, last = math.floor(low / step), math.ceil(high / step)
    ticks = [round(k * step, 6) for k in range(first, last + 1)]
    return [int(t) if t == int(t) else t for t in ticks]


CHART_W, CHART_H = 640, 260
PAD_L, PAD_R, PAD_T, PAD_B = 48, 96, 12, 28  # right padding leaves room for names at the line ends


def line_chart(players, columns, values):
    """An SVG line chart, laid out here so the page needs no script to show it.

    columns: the x positions (games), each {"label": short date, "title": game name and date}.
    values: per player, a list as long as columns with a number or None (not in that game).
    Returns the geometry for templates/stats.html and the data for the hover readout in static/stats.js."""
    numbers = [v for vs in values for v in vs if v is not None]
    if not columns or not numbers:
        return None
    ticks = nice_ticks(min(0, *numbers), max(0, *numbers))
    low, high = ticks[0], ticks[-1]
    plot_w, plot_h = CHART_W - PAD_L - PAD_R, CHART_H - PAD_T - PAD_B

    def x(i):
        return PAD_L + (plot_w * i / (len(columns) - 1) if len(columns) > 1 else plot_w / 2)

    def y(v):
        return PAD_T + plot_h * (high - v) / (high - low)

    series = []
    for player, vs in zip(players, values):
        points = [(x(i), y(v)) for i, v in enumerate(vs) if v is not None]
        path = " ".join(f"{'M' if j == 0 else 'L'}{px:.1f},{py:.1f}" for j, (px, py) in enumerate(points))
        series.append({"name": player.name, "slot": player.slot, "path": path,
                       "markers": [{"x": round(px, 1), "y": round(py, 1)} for px, py in points] if len(columns) <= 40 else [],
                       "end": {"x": points[-1][0], "y": points[-1][1]} if points else None})
    # Name the lines at their ends when there are few enough to read; nudge labels apart vertically.
    labelled = sorted((s for s in series if s["end"]), key=lambda s: s["end"]["y"])
    if len(labelled) <= 4:
        last = -math.inf
        for s in labelled:
            s["label_y"] = max(s["end"]["y"] + 4, last + 14)
            last = s["label_y"]
    step = max(1, math.ceil(len(columns) / 6))
    return {
        "width": CHART_W, "height": CHART_H, "left": PAD_L, "right": CHART_W - PAD_R,
        "top": PAD_T, "bottom": CHART_H - PAD_B,
        "y_ticks": [{"value": t, "y": round(y(t), 1)} for t in ticks],
        "zero": round(y(0), 1),
        "x_ticks": [{"label": columns[i]["label"], "x": round(x(i), 1)}
                    for i in range(0, len(columns), step)],
        "series": series,
        "direct_labels": len(labelled) <= 4,
        "data": {"x": [round(x(i), 1) for i in range(len(columns))],
                 "titles": [c["title"] for c in columns],
                 "series": [{"name": p.name, "slot": p.slot, "values": vs,
                             "y": [round(y(v), 1) if v is not None else None for v in vs]}
                            for p, vs in zip(players, values)]},
    }


# --- the page -------------------------------------------------------------------


def join_names(names):
    """A, B og C."""
    names = list(names)
    return " og ".join([", ".join(names[:-1]), names[-1]]) if len(names) > 1 else "".join(names)


def _who(players):
    return join_names(p.name for p in players)


def _top(players, measure, keep=lambda value: True):
    """The players with the highest `measure` (several on a tie), and that value; None if nobody counts."""
    scored = [(measure(p), p) for p in players]
    scored = [(v, p) for v, p in scored if v is not None and keep(v)]
    if not scored:
        return None
    best = max(v for v, _ in scored)
    return [p for v, p in scored if v == best], best


def awards(players):
    """Fun titles among the selected players. Each is left out when nobody qualifies."""
    found = []

    def add(icon, title, winner, detail):
        if winner:
            found.append({"icon": icon, "title": title, "who": _who(winner[0]), "detail": detail(winner)})

    add("👑", "Kvissmester", _top(players, lambda p: p.wins, lambda v: v > 0),
        lambda w: f"{w[1]} {'seier' if w[1] == 1 else 'seire'}")
    record = _top(players, lambda p: p.best.score, lambda v: v > 0)
    if record:
        pg = record[0][0].best
        add("🚀", "Rekordkveld", record,
            lambda w: f"{w[1]} poeng i {pg.game.name} ({pg.game.date})")
    add("🎯", "Skarpskytter",
        _top(players, lambda p: p.accuracy if p.correct + p.wrong >= MIN_ACCURACY_ANSWERS else None),
        lambda w: f"{round(w[1] * 100)} % riktige svar ({w[0][0].correct} av {w[0][0].correct + w[0][0].wrong})")
    add("⚡", "Lynet på knappen", _top(players, lambda p: p.correct / p.played, lambda v: v > 0),
        lambda w: f"{_decimal(w[1])} riktige svar per spill")
    add("🔥", "Seiersrekke", _top(players, lambda p: p.longest_streak, lambda v: v >= 2),
        lambda w: f"{w[1]} seire på rad")

    def biggest_bet(p):
        bets = [(a.points, a.correct, "dagens dobbel") for a in p.answers if a.daily_double]
        bets += [(pg.final_wager, pg.final_correct, "finalen") for pg in p.games if pg.final_correct is not None]
        return max(bets, default=None)
    gambler = _top(players, lambda p: biggest_bet(p)[0] if biggest_bet(p) else None, lambda v: v > 0)
    if gambler:
        amount, correct, where = biggest_bet(gambler[0][0])
        add("🎲", "Gambleren", gambler,
            lambda w: f"Satset {amount} på {where} – og {'vant' if correct else 'tapte'}")

    def biggest_miss(p):
        """The most points lost on one answer: a tile, a Daily Double or the final. Ties go to the latest."""
        misses = [(a.points, i, a.category) for i, pg in enumerate(p.games) for a in pg.answers if not a.correct]
        misses += [(pg.final_wager, i, "finalen") for i, pg in enumerate(p.games) if pg.final_correct is False]
        return max(misses, default=None)
    miss = _top(players, lambda p: biggest_miss(p)[0] if biggest_miss(p) else None, lambda v: v > 0)
    if miss:
        add("💥", "Dyreste bom", miss, lambda w: f"−{w[1]} i {biggest_miss(w[0][0])[2]}")
    add("🧠", "Finalesjef", _top(players, lambda p: p.finals[0], lambda v: v > 0),
        lambda w: f"{w[1]} {'finale' if w[1] == 1 else 'finaler'} riktig")
    add("🌍", "Allrounder",
        _top(players, lambda p: len({category_key(a.category) for a in p.answers if a.correct}), lambda v: v >= 3),
        lambda w: f"Riktig svar i {w[1]} ulike kategorier")
    add("🥶", "Kaldeste kveld", _top(players, lambda p: -p.worst.score, lambda v: v > 0),
        lambda w: f"{-w[1]} poeng i {w[0][0].worst.game.name}")
    return found


def head_to_head(players):
    """For every pair, the shared games each finished ahead in. Rows and columns follow `players`."""
    by_game = [{pg.game.code: pg for pg in p.games} for p in players]
    grid, rivals = [], None
    for i, a in enumerate(players):
        row = []
        for j, b in enumerate(players):
            if i == j:
                row.append(None)
                continue
            shared = by_game[i].keys() & by_game[j].keys()
            ahead = sum(by_game[i][c].score > by_game[j][c].score for c in shared)
            behind = sum(by_game[i][c].score < by_game[j][c].score for c in shared)
            row.append({"ahead": ahead, "behind": behind, "shared": len(shared),
                        "title": f"{a.name} har slått {b.name} i {ahead} av {len(shared)} felles spill"})
            # Arch-rivals: the pair with the most shared games, closest record first.
            if i < j and len(shared) >= 2:
                rank = (len(shared), -abs(ahead - behind))
                if rivals is None or rank > rivals[0]:
                    lead, trail = (a, b) if ahead >= behind else (b, a)
                    rivals = (rank, {"names": f"{a.name} og {b.name}", "games": len(shared),
                                     "detail": (f"{max(ahead, behind)}–{min(ahead, behind)} til {lead.name}"
                                                if ahead != behind else f"Helt likt: {ahead}–{behind}"),
                                     "trail": trail.name})
        grid.append(row)
    return grid, rivals[1] if rivals else None


def category_kings(players, limit=10):
    """The categories the selected players met most often, each with whoever won the most points in it."""
    totals = defaultdict(lambda: {"name": "", "answers": 0, "best": []})
    for p in players:
        for stat in p.categories:
            entry = totals[category_key(stat.name)]
            entry["name"] = entry["name"] or stat.name
            entry["answers"] += stat.correct + stat.wrong
            entry["best"].append((stat.net, stat.correct, p))
    rows = []
    for entry in sorted(totals.values(), key=lambda e: (-e["answers"], e["name"].casefold()))[:limit]:
        net = max(n for n, _, _ in entry["best"])
        if net <= 0:
            continue
        kings = [p for n, _, p in entry["best"] if n == net]
        rows.append({"category": entry["name"], "who": _who(kings), "net": net, "answers": entry["answers"],
                     "slot": kings[0].slot if len(kings) == 1 else None})
    return rows


def build(rows, selected_keys=(), tz=UTC):
    """Everything /statistikk shows. rows: the games table, oldest first. selected_keys: player_key()s from the
    filter; none (or none known) means everyone. tz: the time zone dates are shown in."""
    games = [g for g in (parse_game(row, tz) for row in rows) if g]
    players = {}
    for index, game in enumerate(games):
        for pg in game.players:
            stats = players.setdefault(pg.key, PlayerStats(pg.key, pg.name, index))
            stats.name = pg.name  # the latest spelling
            stats.games.append(pg)
    everyone = sorted(players.values(), key=lambda p: (-p.played, p.name.casefold()))
    chosen = [players[k] for k in dict.fromkeys(selected_keys) if k in players]
    filtered = bool(chosen)
    selected = chosen or everyone

    # Colours follow the player, not their rank. With at most SERIES_SLOTS players overall each keeps theirs
    # whatever the filter; with more, the charted players share the colours in the order they first played.
    charted = sorted(selected, key=lambda p: (-p.played, p.first_seen))[:SERIES_SLOTS]
    stable = sorted(players.values(), key=lambda p: (p.first_seen, p.name.casefold()))
    order = stable if len(stable) <= SERIES_SLOTS else sorted(charted, key=lambda p: (p.first_seen, p.name.casefold()))
    for slot, p in enumerate(order, 1):
        p.slot = slot if p in charted else None
    charted.sort(key=lambda p: p.slot)

    # The games any charted player took part in, oldest first: the x axis of the trend charts.
    codes = {pg.game.code for p in charted for pg in p.games}
    timeline = [g for g in games if g.code in codes]
    columns = [{"label": g.date, "title": f"{g.name} · {g.date}"} for g in timeline]
    per_game, cumulative = [], []
    for p in charted:
        scores = {pg.game.code: pg.score for pg in p.games}
        per_game.append([scores.get(g.code) for g in timeline])
        running, started, values = 0, False, []
        for g in timeline:
            if g.code in scores:
                running += scores[g.code]
                started = True
            values.append(running if started else None)
        cumulative.append(values)

    selected_games = {pg.game.code for p in selected for pg in p.games}
    correct = sum(p.correct for p in selected)
    given = correct + sum(p.wrong for p in selected)
    leaderboard = sorted(selected, key=lambda p: (-p.wins, -p.total, p.name.casefold()))
    grid, rivals = head_to_head(charted) if len(charted) >= 2 else ([], None)
    return {
        "games": len(games),
        "everyone": everyone,
        "selected": selected,
        "selected_keys": {p.key for p in chosen},
        "filtered": filtered,
        "charted": charted,
        "not_charted": len(selected) - len(charted),
        "summary": {"games": len(selected_games), "points": sum(p.total for p in selected),
                    "correct": correct, "accuracy": f"{round(100 * correct / given)} %" if given else "–"},
        "leaderboard": leaderboard,
        "cumulative": line_chart(charted, columns, cumulative),
        "per_game": line_chart(charted, columns, per_game),
        "awards": awards(selected),
        "head_to_head": grid,
        "rivals": rivals,
        "kings": category_kings(selected),
    }
