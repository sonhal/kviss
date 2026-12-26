// /nytt: search, filters and sorting for the list of quizzes. The list itself comes from the server and works
// without this file.
"use strict";

(() => {
  const table = document.getElementById("quiz-table");
  if (!table) return; // no quizzes yet

  const search = document.getElementById("quiz-search");
  const choices = document.getElementById("quiz-choices");
  const count = document.getElementById("quiz-count");
  const body = table.tBodies[0];

  // Lower case without accents, and æ ø å as ae o a, so "ost" finds "Øst". The same rule as the builder's search.
  const folded = (text) => text.toLowerCase().replace(/æ/g, "ae").replace(/ø/g, "o")
    .normalize("NFD").replace(/\p{M}/gu, "");

  const quizzes = [...body.rows].map((row) => ({
    row,
    title: row.dataset.title,
    text: folded(row.dataset.search),
    played: row.dataset.played, // an ISO time in UTC, so it sorts as text; "" if never played
    created: row.dataset.created,
    tags: row.dataset.tags.split(" "),
  }));

  const byTitle = (a, b) => a.title.localeCompare(b.title, "nb", { numeric: true });
  const compare = (a, b) => (a < b ? -1 : a > b ? 1 : 0);
  const orders = {
    title: byTitle,
    oldest: (a, b) => compare(a.played, b.played) || byTitle(a, b), // never played comes first
    newest: (a, b) => compare(b.played, a.played) || byTitle(a, b),
    created: (a, b) => compare(b.created, a.created) || byTitle(a, b),
  };

  const chosen = (name) => choices.querySelector(`input[name=${name}]:checked`).value;

  function update() {
    const query = folded(search.value.trim());
    const show = chosen("show");
    let shown = 0;
    for (const quiz of quizzes) {
      const match = quiz.text.includes(query) && (show === "all" || quiz.tags.includes(show));
      quiz.row.hidden = !match;
      if (match) shown++;
    }
    body.append(...quizzes.sort(orders[chosen("sort")]).map((quiz) => quiz.row));
    table.hidden = shown === 0;
    document.getElementById("quiz-none").hidden = shown > 0;
    count.textContent = `${shown} av ${quizzes.length} kviss vises`;
  }

  search.addEventListener("input", update);
  choices.addEventListener("change", update);

  // The whole line opens the quiz, not just its title. The title is the real link, for the keyboard and new tabs.
  body.addEventListener("click", (e) => {
    const row = e.target.closest("tr");
    if (!row || e.target.closest("a") || String(getSelection())) return;
    row.querySelector("a").click();
  });

  search.hidden = false;
  choices.hidden = false;
  update();
  // Browsers put back the search and the choices on Back and reload, after this script has run.
  addEventListener("pageshow", update);
})();
