"""Spillets utmerkelser: the awards of one finished game, worked out from what the game already remembers.

`used` keeps the tiles in the order they were played, so the board can be replayed answer by answer. Scores changed by
hand have no place in that order: the awards about the course of the game count answers only.

Awards shared with the statistics page (stats.py) mean the same here: Skarpskytter, Gambleren, Dyreste bom, Allrounder.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from .model import Player

if TYPE_CHECKING:
    from .rules import Queries

MAX_AWARDS = 6
"""The most awards one game hands out."""

MIN_ANSWERS = 5  # for the hit rate, as on the statistics page
MIN_BUZZES = 3
MIN_STREAK = 3
MIN_LEAD = 3  # questions
MIN_WRONG = 3
MIN_CATEGORIES = 3
MIN_RESCUES = 2
MIN_BIG_GAME = 2
MIN_IN_CATEGORY = 2
MIN_BOARD = 6  # questions, for the last third to mean anything


@dataclass(frozen=True)
class Award:
    icon: str
    title: str
    players: tuple[Player, ...]
    detail: str


@dataclass(frozen=True)
class _Answer:
    """One judged answer on the board. question: how many questions were played before this one."""

    player: Player
    question: int
    category: int
    points: int
    correct: bool
    rescue: bool  # right, after someone else was wrong
    top: bool  # one of the board's most expensive questions


type _Best = tuple[Any, str]
"""How good a player is at something (higher is better), and the text that says so."""


def awards(game: Queries) -> list[Award]:
    """The awards of a finished game, in the order they are revealed: the best one last. Empty if the game is played
    without awards or isn't over."""
    if not game.state.awards or not game.is_over():
        return []
    found = [award for award in _candidates(game) if award]
    order = [award.title for award in found]
    chosen: list[Award] = []
    held: Counter[Player] = Counter()
    # Spread them: next is always an award for whoever has the fewest, and the most fun of those.
    while found and len(chosen) < MAX_AWARDS:
        award = min(found, key=lambda a: min(held[p] for p in a.players))  # the first of equals
        found.remove(award)
        chosen.append(award)
        held.update(award.players)
    return sorted(chosen, key=lambda a: -order.index(a.title))


def _candidates(game: Queries) -> Iterator[Award | None]:
    """Every award, the most fun first. None: nobody qualifies, or too many share it."""
    facts = _Facts(game)

    def award(icon: str, title: str, measure: Callable[[Player], _Best | None], shared: str = "") -> Award | None:
        """The award for the players with the highest measure. shared: the text when two share it and theirs differ."""
        measured = [(p, m) for p in range(len(game.players)) if (m := measure(p)) is not None]
        if not measured:
            return None
        best = max(value for _, (value, _) in measured)
        winners = [(p, text) for p, (value, text) in measured if value == best]
        # Shared by three or more, or by everyone, it says nothing about anybody.
        if len(winners) > 2 or 1 < len(winners) == len(game.players):
            return None
        texts = {text for _, text in winners}
        return Award(icon, title, tuple(p for p, _ in winners), texts.pop() if len(texts) == 1 else shared)

    yield award("🚀", "Tidenes comeback", facts.comeback)
    yield award("👑", "Lengst i ledelsen", facts.lead)
    yield award("🎲", "Gambleren", facts.gamble, "Satset like mye, og mest av alle")
    yield award("🧊", "Iskald i finalen", facts.ice_cold)
    yield award("🔥", "På hugget", facts.streak)
    yield award("⚡", "Kjappest på knappen", facts.fastest)
    yield award("🎯", "Skarpskytter", facts.accuracy)
    yield award("🐢", "Sterk avslutning", facts.strong_finish)
    yield award("🦅", "Redningsmannen", facts.rescues)
    yield award("💎", "Storviltjeger", facts.big_game)
    yield award("🧠", "Kategorikonge", facts.category_king, "Like mange poeng i hver sin kategori")
    yield award("💥", "Dyreste bom", facts.expensive_miss, "Tapte like mye på ett eneste svar")
    yield award("🌍", "Allrounder", facts.allrounder)
    yield award("🙈", "Modigste forsøk", facts.bravest)


class _Facts:
    """The board replayed, and one method per award."""

    def __init__(self, game: Queries) -> None:
        self.game = game
        self.answers = list(self._replay())
        self.questions = len(game.state.used)
        self.leaders: Counter[Player] = Counter()  # after how many questions each player led alone
        self.lowest = [0] * len(game.players)  # the lowest score each player has had, and what it ended as
        self.ended = [0] * len(game.players)
        by_question: dict[int, list[_Answer]] = {}
        for a in self.answers:
            by_question.setdefault(a.question, []).append(a)
        for question in range(self.questions):
            for a in by_question.get(question, []):
                self._score(a.player, a.points if a.correct else -a.points)
            top = max(self.ended, default=0)
            if top > 0 and self.ended.count(top) == 1:
                self.leaders[self.ended.index(top)] += 1
        final = game.state.final
        self.final = {p: (final.wagers.get(p, 0), ok) for p, ok in final.results.items()} if final else {}
        for p, (wager, ok) in self.final.items():
            self._score(p, wager if ok else -wager)

    def _score(self, player: Player, points: int) -> None:
        self.ended[player] += points
        self.lowest[player] = min(self.lowest[player], self.ended[player])

    def _replay(self) -> Iterator[_Answer]:
        """Every judged answer in the order it was given."""
        game = self.game
        for i, (tile, winner) in enumerate(game.state.used.items()):
            question, bet = game.question(tile), game.wager(tile)
            if question is None:
                continue
            value: int = question["value"]
            points, top = bet.amount if bet else value, value == game.top_value()
            wrong = game.wrong_players(tile)
            for p in wrong:
                yield _Answer(p, i, tile.c, points, correct=False, rescue=False, top=top)
            pins = game.state.pins.get(tile)
            # Before location questions became a race, everybody's pins were judged at once: several could be right, and
            # nobody was saved by the others' mistakes.
            right = [p for p in pins if p not in wrong] if pins is not None else [] if winner is None else [winner]
            for p in right:
                yield _Answer(p, i, tile.c, points, correct=True, rescue=bool(wrong) and len(right) == 1, top=top)

    def _of(self, player: Player) -> list[_Answer]:
        return [a for a in self.answers if a.player == player]

    def _right(self, player: Player) -> list[_Answer]:
        return [a for a in self._of(player) if a.correct]

    def _category(self, category: int) -> str:
        name: str = self.game.quiz["categories"][category]["name"]
        return name

    def comeback(self, player: Player) -> _Best | None:
        low, end = self.lowest[player], self.ended[player]
        return (end - low, f"Hentet inn {end - low} poeng fra bunnen på {_points(low)}") if low < 0 < end else None

    def lead(self, player: Player) -> _Best | None:
        led = self.leaders[player]
        if led < MIN_LEAD:
            return None
        won = self.game.state.scores[player] == max(self.game.state.scores)
        ending = "" if won else " – men det holdt ikke helt inn"
        return led, f"Ledet etter {led} av {self.questions} spørsmål{ending}"

    def gamble(self, player: Player) -> _Best | None:
        bets = [(w.amount, self.game.winner(t) == w.player, "Dagens dobbel")
                for t, w in self.game.state.wagers.items() if w.player == player]
        if player in self.final:
            bets.append((*self.final[player], "finalen"))
        amount, won, where = max(bets, default=(0, False, ""))
        return (amount, f"Satset {amount} på {where} – og {'vant' if won else 'tapte'}") if amount > 0 else None

    def ice_cold(self, player: Player) -> _Best | None:
        wager, correct = self.final.get(player, (0, False))
        before = self.game.state.scores[player] - wager
        if not correct or wager <= 0 or before <= 0:
            return None
        share = min(1.0, wager / before)
        return share, ("Satset alt på finalen – og svarte riktig" if share == 1
                       else f"Satset {max(1, int(share * 100))} % av poengene på finalen – og svarte riktig")

    def streak(self, player: Player) -> _Best | None:
        best = run = 0
        for a in self._of(player):
            run = run + 1 if a.correct else 0
            best = max(best, run)
        return (best, f"{best} riktige på rad uten en eneste bom") if best >= MIN_STREAK else None

    def fastest(self, player: Player) -> _Best | None:
        times = [b.ms for b in self.game.state.buzzes.values() if b.player == player]
        if len(times) < MIN_BUZZES:
            return None
        # Compared in tenths, as shown: phones and networks aren't more exact than that.
        tenths = round(sum(times) / len(times) / 100)
        return -tenths, f"{tenths // 10},{tenths % 10} sekunder i snitt"

    def accuracy(self, player: Player) -> _Best | None:
        given, right = len(self._of(player)), len(self._right(player))
        if given < MIN_ANSWERS or not right:
            return None
        return (right / given, given), f"{round(100 * right / given)} % riktige svar ({right} av {given})"

    def strong_finish(self, player: Player) -> _Best | None:
        last = self.questions // 3
        net = _net(a for a in self._of(player) if a.question >= self.questions - last)
        if self.questions < MIN_BOARD or net <= 0:
            return None
        return net, f"{net} poeng på de siste {last} spørsmålene"

    def rescues(self, player: Player) -> _Best | None:
        n = sum(a.rescue for a in self._right(player))
        return (n, f"Svarte riktig {n} ganger etter at andre bommet") if n >= MIN_RESCUES else None

    def big_game(self, player: Player) -> _Best | None:
        n = sum(a.top for a in self._right(player))
        return (n, f"Tok {n} av de dyreste spørsmålene") if n >= MIN_BIG_GAME else None

    def category_king(self, player: Player) -> _Best | None:
        right = Counter(a.category for a in self._right(player))
        nets = [(_net(a for a in self._of(player) if a.category == c), -c)
                for c, n in right.items() if n >= MIN_IN_CATEGORY]
        net, category = max(nets, default=(0, 0))
        return (net, f"{net} poeng i {self._category(-category)}") if net > 0 else None

    def expensive_miss(self, player: Player) -> _Best | None:
        misses = [(a.points, self._category(a.category)) for a in self._of(player) if not a.correct]
        if player in self.final and not self.final[player][1]:
            misses.append((self.final[player][0], "finalen"))
        points, where = max(misses, default=(0, ""))
        return (points, f"{_points(-points)} i {where}") if points > 0 else None

    def allrounder(self, player: Player) -> _Best | None:
        n = len({a.category for a in self._right(player)})
        return (n, f"Riktig svar i {n} ulike kategorier") if n >= MIN_CATEGORIES else None

    def bravest(self, player: Player) -> _Best | None:
        n = len(self._of(player)) - len(self._right(player))
        return (n, f"{n} feil svar – men ga seg aldri") if n >= MIN_WRONG else None


def _net(answers: Iterator[_Answer]) -> int:
    return sum(a.points if a.correct else -a.points for a in answers)


def _points(n: int) -> str:
    """With a real minus sign."""
    return str(n).replace("-", "−")
