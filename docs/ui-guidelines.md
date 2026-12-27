# UI guidelines

How Kviss should look, read and behave. Read this before changing a template, `static/style.css` or anything
`static/*.js` draws. When a page and this document disagree, fix one of them in the same pull request.

## Two kinds of screens

| | Game screens | Workspace pages |
|---|---|---|
| Which | Board, question, final, podium, awards, rules | Lag kviss, Admin, Mediefiler, Last opp kviss, Nytt spill |
| Seen | On a TV, from the sofa | On a phone or laptop, up close |
| Goal | Drama, readable from 3 metres | Getting something done quickly and safely |
| Sizes | Scale with the screen (`vmin`) | Fixed (`px`/`rem`), text at least 14 px, body 16 px |
| Class | One per screen | `<main class="admin workspace">` |

Both share the blue and gold. This document is mostly about the workspace pages. The start page, results and
statistics are in between: they share the top bar, and should move to `.workspace` when they are next reworked.

## Principles

1. **Show the choices.** If there are few enough to show, show them. Don't make people open something to find out
   what is in it.
2. **One main thing per view.** Someone who glances at the page should see what to do next.
3. **Hard to do harm.** Deleting looks different, sits apart, and can be undone or asks first.
4. **Phone first.** The host is often standing up with a phone in one hand. Everything must work at 390 px wide.
5. **Playful, never in the way.** The fun is in the words, emoji, colour and the game itself, not in controls that
   behave in surprising ways.

## Choosing a control

| The user should … | Use | Class or helper |
|---|---|---|
| pick one of 2–4 short, fixed things | Joined buttons (radio buttons) | `.choices` > `.choice`; `choice()` in `frontend/builder/dom.ts` |
| pick one of a list that varies (up to about 12) | Chips in a row that scrolls sideways | `.choices.choices-row`; the builder's category list |
| pick one of many files by name | A field that searches, with a list under it | `audioPicker()` in `frontend/builder/picker.ts` |
| pick one of many pictures | Thumbnails in a grid, with a search field above | `.builder-pick`; `frontend/builder/pictures.ts` |
| find one of very many by what is in it | A popup with a search field that stays put over a list that scrolls. ↓ ↑ and Enter pick | `frontend/builder/bank.ts` |
| pick one of many, each with details | A list of cards, with search if it can get long | `.quiz-list` > `.quiz-pick` |
| get an overview of a long list and pick from it | A table with one line each, with search and filters above (another click on a filter turns it off), and headings that sort. On a phone, only the columns needed to choose, and chips for the order | `.quiz-table`, `.wide` on the columns a phone leaves out, `.narrow` on what only a phone shows; `.col-action` for a button at the end of the line; `quizzes.js` (Nytt spill, Lag kviss, and Tidligere spill on the start page) |
| turn something on or off | A checkbox where the whole line can be tapped | `.check` |
| see something most people don't need | A fold-out section with an arrow | `<details class="disclosure">` |
| fill in many things of the same kind | Rows of fields that are always open, with an empty dashed row at the end that becomes the next one | `.builder-question`, `.ghost` |
| set up something a row has no room for | A popup from a button in the row, which shows what was chosen. A sheet from the bottom on a phone | `<dialog class="builder-dialog">`; `openPart()` in `frontend/builder/part.ts` |
| do something rare | The **⋯ Mer** menu; **⋯** alone, with an `aria-label`, at the end of a row | `.builder-more` |

**Don't use `<select>` or `<datalist>`.** The browser draws them, so they look out of place and different on every
device, and they hide the choices. The options above cover what they were used for.

Keep the real HTML control under the styling: a radio button, checkbox, `<details>`, `<dialog>` or
`<input type="file">`. The keyboard, screen readers and drag-and-drop then work without extra code.
A menu or list that opens on top of the page closes on Escape and on a tap outside it, and fits on a phone screen.

## Buttons

| Kind | Class | When |
|---|---|---|
| Main | `.start` (green) | The one thing the view is for: **Lagre kvissen**, **Start spillet**. At most one in view per section |
| Normal | `.tool` (outline) | Everything else |
| Dangerous | `.tool.bad` (red outline) | Deletes or resets. At the far end of the row, never next to the main button |
| Confirm danger | `.tool.bad.sure` (solid red) | Only on the step that asks "are you sure?" |

- A button says what it does, with a verb: **Slett spørsmålet**, not **OK** or **Slett**, unless the thing is
  obvious from the card it sits in.
- At least 44 × 44 px, with 8 px between neighbours where there is room.
- A disabled button needs a visible reason nearby. A `title` isn't enough: phones don't show it.
- Prefer undo to asking. When something can't be undone, ask, and name it: "Slette «fjell.jpg»?"

## Layout

- One centred column of at most 760 px. The quiz builder may use 1280 px for its rows of fields.
  Pages with a wide table take the whole width: the start page, Statistikk, Nytt spill (`.workspace-wide`) and the lists on Lag kviss.
- Each topic is a card: a `<section>` directly in `.workspace`, starting with an `<h2>`. Don't put cards in cards
  more than one level deep.
- Lists of small things are `.rows`, with a thin line between, not bullets.
- A row of buttons is `.actions`, which wraps with even gaps.
- Labels stand above their fields. Short fields that belong together (Poeng and Spørsmål, Start and Slutt) can share a row.
- The page never scrolls sideways. Only a chip row, a code block or a wide table does, inside its own box.
- On long forms, the save button and the status stay in view, in a bar at the top (`.builder-head`).

## Colour and text

- Use the variables at the top of `style.css`, not new hex values.

| Variable | For |
|---|---|
| `--bg`, `--panel`, `--used` | Page, card, and fields or rows inside a card |
| `--tile` | Things to pick, such as a quiz or the category that is open |
| `--gold` | Headings, links, points, what is selected, and the focus ring |
| `--go`, `--danger` | The main button, and dangerous buttons |
| `--muted` | Help text and borders. Not for the text on a button |

- Text has a contrast of at least 4.5:1 against what is behind it (WCAG AA). `--muted` on `--tile` is exactly at the
  limit, so don't make either closer to the other. White on `--ok` is below it; use `--go` under normal-size text.
- Colour never carries the meaning alone: add a word or a mark ("mangler svar", ✓).
- Capitals are for the TV and the page title, not for buttons or help text.
- Fields use text of at least 16 px, or iPhones zoom in when they are tapped.

## Emoji and tone

- The screens are in Norwegian (bokmål): short, friendly and direct, and they say "du". Jokes belong in the game, not in
  error messages.
- An emoji goes **before** a word and helps people find it again: 📺 Se brettet, 📁 Last opp. It never replaces the word.
  Only signs everyone knows can stand alone (✕, ↑, ↓, ⋯, and 🔍 inside a field), and they need an `aria-label`.
- One emoji per label, the same one for the same thing everywhere, and none on most buttons. If everything has one,
  none of them helps.
- Use real emoji rather than rare technical symbols (⤒, ⇲, ⊞), which many fonts lack.
- Help text is one or two sentences beside what it is about. Longer explanations go in a `.disclosure`.
- An error says what is wrong and what to do about it: "Slutt må være etter start."
- An empty list says so, and offers the way on: "Ingen utkast." with **＋ Ny kviss**.

## Keyboard, screen readers and motion

- Everything works with the keyboard, and the focus ring is always visible.
- After an action redraws part of the page, the focus goes to what was changed, not to the top.
- An `aria-label` starts with the words on the button: "Ny enhet for Liv" on **Ny enhet**.
- Every field has a `<label>`; a group of radio buttons has a `<legend>`.
- News that appears without a page load (saved, uploading, failed) is in an `aria-live` area.
- Animations are short on these pages and off under `prefers-reduced-motion`.

## Before you push

- [ ] Looked at it at 390 px and 1280 px wide, with long names, with nothing in the lists, and with a lot in them.
- [ ] Went through it with only the keyboard.
- [ ] Reused the classes above, or added the new part to this document.
- [ ] Updated the labels in `docs/` if they changed.
- [ ] Ran the browser tests if the builder's JavaScript or markup changed.
