// Search, filters and sorting for a .quiz-table: the quizzes on /nytt and /kviss, and the past games on the start page. The
// list itself comes from the server and works without this file. The table says how it starts (data-sort) and what it lists
// (data-noun), a heading with data-text sorts from A, and each row has its values, tags and the text to search.
"use strict";

(() => {
  const table = document.getElementById("quiz-table");
  if (!table) return; // nothing in the list yet

  const search = document.getElementById("quiz-search");
  const choices = document.getElementById("quiz-choices");
  const count = document.getElementById("quiz-count");
  const body = table.tBodies[0];

  // Lower case without accents, and æ ø å as ae o a, so "ost" finds "Øst". The same rule as the builder's search.
  const folded = (text) => text.toLowerCase().replace(/æ/g, "ae").replace(/ø/g, "o")
    .normalize("NFD").replace(/\p{M}/gu, "");

  // values: what each column sorts by. Times are ISO texts in UTC, which sort as text; "" is never played.
  const quizzes = [...body.rows].map((row) => {
    const values = JSON.parse(row.dataset.values);
    return { row, values, text: folded(row.dataset.search), tags: row.dataset.tags.split(" ") };
  });

  // Names start at A, while numbers and dates start with the most and the newest. Another click turns it around.
  const startsDescending = (key) => !table.querySelector(`th[data-key="${key}"]`).hasAttribute("data-text");
  // "started-desc" is the newest first.
  const parsed = (value) => {
    const [key, desc] = value.split("-");
    return { key, descending: Boolean(desc) };
  };
  let show = "all"; // the filter the list was last shown with
  // The browser keeps history.state for Back and reload.
  let sort = history.state?.quizSort ?? parsed(table.dataset.sort);

  const collator = new Intl.Collator("nb", { numeric: true });
  const compare = (a, b) => (typeof a === "string" ? collator.compare(a, b) : a - b);
  const inOrder = (a, b) => (sort.descending ? -1 : 1) * compare(a.values[sort.key], b.values[sort.key])
    || collator.compare(a.values.title, b.values.title);

  function update() {
    const query = folded(search.value.trim());
    show = choices.querySelector("input[name=show]:checked").value;
    let shown = 0;
    for (const quiz of quizzes) {
      const match = quiz.text.includes(query) && (show === "all" || quiz.tags.includes(show));
      quiz.row.hidden = !match;
      if (match) shown++;
    }
    body.append(...quizzes.sort(inOrder).map((quiz) => quiz.row));
    table.hidden = shown === 0;
    document.getElementById("quiz-none").hidden = shown > 0;
    count.textContent = `${shown} av ${quizzes.length} ${table.dataset.noun} vises`;

    // The headings and the phone's choices show the same order; some orders have no choice of their own.
    for (const th of table.tHead.rows[0].cells) {
      if (th.dataset.key === sort.key) th.ariaSort = sort.descending ? "descending" : "ascending";
      else th.removeAttribute("aria-sort");
    }
    const value = sort.key + (sort.descending ? "-desc" : "");
    for (const input of choices.querySelectorAll("input[name=sort]")) input.checked = input.value === value;
  }

  function sortBy(key, descending) {
    sort = { key, descending };
    history.replaceState({ ...history.state, quizSort: sort }, "");
    update();
  }

  for (const th of table.tHead.rows[0].cells) {
    const key = th.dataset.key;
    if (!key) continue; // the column with a button on each line
    const button = document.createElement("button");
    button.type = "button";
    button.append(...th.childNodes);
    button.addEventListener("click", () => sortBy(key, sort.key === key ? !sort.descending : startsDescending(key)));
    th.append(button);
  }

  search.addEventListener("input", update);
  // Another click on the filter that is on turns it off. Radio buttons don't do that themselves, and send no change
  // event for it. A click on another filter comes here before its change event, so show is still the old one.
  choices.addEventListener("click", (e) => {
    if (e.target.name !== "show" || e.target.value !== show) return;
    choices.querySelector("input[name=show][value=all]").checked = true;
    update();
  });
  choices.addEventListener("change", (e) => {
    if (e.target.name !== "sort") return update();
    const { key, descending } = parsed(e.target.value);
    sortBy(key, descending);
  });

  // The whole line opens the quiz or game, not just its title. The title is the real link, for the keyboard and new tabs.
  body.addEventListener("click", (e) => {
    const row = e.target.closest("tr");
    if (!row || e.target.closest("a, button") || String(getSelection())) return;
    row.querySelector("a").click();
  });

  search.hidden = false;
  choices.hidden = false;
  update();
  // Browsers put back the search and the choices on Back and reload, after this script has run.
  addEventListener("pageshow", update);
})();
