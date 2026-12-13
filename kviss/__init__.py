"""Kviss: a Jeopardy-style quiz for game night.

- kviss.game: the rules, as pure functions over a typed game state (no Flask, no database).
- kviss.games: a game while it is played (its lock, live state and saving) and the games in memory.
- kviss.store: the SQLite database.
- kviss.quizzes: reading and checking quiz files.
- kviss.web: the Flask app, one blueprint per part of it.
"""
