// The board, as the TV will show it.

import { missing } from "./check";
import { h, must, targetOf } from "./dom";
import { editing, page } from "./page";
import { focusFirst, showView } from "./render";
import { listing } from "./text";

export function openBoard(): void {
  const dialog = page.boardDialog;
  const cats = editing().quiz.categories;
  const rows = Math.max(0, ...cats.map((c) => c.questions.length));
  const board = h("div", { class: "board builder-board", style: `--cols: ${cats.length || 1}; --rows: ${rows || 1}` });
  cats.forEach((cat) => board.append(h("div", { class: "cat", text: cat.name.trim() || "—" })));
  for (let r = 0; r < rows; r++) {
    cats.forEach((cat, ci) => {
      const q = cat.questions[r];
      const lack = q ? missing(q) : [];
      board.append(q
        ? h("button", { type: "button", class: `cell${lack.length ? " builder-board-missing" : ""}`, "data-board": "cell",
          "data-ci": ci, "data-qi": r, "aria-label": `${cat.name.trim() || `Kategori ${ci + 1}`}, ${q.value.trim() || "uten poeng"}`
            + `${lack.length ? `, mangler ${listing(lack)}` : ""}`,
          text: q.value.trim() || "?" })
        : h("div", { class: "cell empty" }));
    });
  }
  must(".builder-board-frame", dialog).replaceChildren(board);
  const notes: string[] = [];
  if (!cats.length) notes.push("Kvissen har ingen kategorier ennå.");
  if (cats.length > 6) notes.push(`${cats.length} kategorier gir smale kolonner. Rundt 6 passer best på en TV.`);
  const uneven = cats.filter((c) => c.questions.length < rows);
  if (cats.length && uneven.length) {
    notes.push(`${listing(uneven.map((c) => `«${c.name.trim() || "uten navn"}»`))} har færre spørsmål enn de andre, `
      + "så noen ruter blir tomme.");
  }
  const long = cats.filter((c) => c.name.trim().split(/\s+/).some((word) => word.length > 14));
  if (long.length) notes.push(`Lange ord i ${listing(long.map((c) => `«${c.name.trim()}»`))} kan bli delt på TV-en.`);
  if (cats.some((c) => c.questions.some((q) => missing(q).length))) notes.push("Ruter med rød kant mangler noe.");
  must(".builder-board-notes", dialog).replaceChildren(...notes.map((text) => h("li", { text })));
  dialog.showModal();
  must('[data-board="close"]', dialog).focus();
}

export function setupBoard(): void {
  const dialog = page.boardDialog;
  dialog.addEventListener("click", (e) => {
    if (e.target === dialog) {
      dialog.close();
      return;
    }
    const button = targetOf(e)?.closest<HTMLElement>("[data-board]");
    if (!button) return;
    dialog.close();
    if (button.dataset.board === "cell") {
      const ci = Number(button.dataset.ci);
      showView("cat", ci);
      focusFirst(`[data-path="categories.${ci}.questions.${Number(button.dataset.qi)}.question"]`);
    } else {
      focusFirst('[data-action="preview"]', ".builder-head .builder-more summary");
    }
  });
}
