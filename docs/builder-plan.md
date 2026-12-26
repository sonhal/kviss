# Quiz builder improvement plan

Status: implemented (all five steps), with the browser tests in `tests/browser/test_builder.py`. Follows the review
of the builder (`/lag`) at commit `73cb097`, and covers making and editing quizzes, the editor's layout, and reusing
questions, categories and audio files. [docs/quizzes.md](quizzes.md#building-a-quiz-in-the-browser) describes the
result for users; the differences from this plan are listed at the end.

The work is in five steps. Each step leaves the builder usable and can be merged and released on its own. Step 1
fixes ways to lose data and comes first. Later steps rebuild parts of the editor, and their browser checks build on
step 1's.

| Step | What | Release |
|---|---|---|
| 1 | Stop losing recent edits; browser regression checks | `fix:` (patch) |
| 2 | Pick a stored audio file from a searchable list | `feat:` (minor) |
| 3 | Category overview, compact questions, sticky save bar, Norwegian hints, touch/focus | `feat:` (minor) |
| 4 | **Hent fra annen kviss**: copy whole categories or selected questions, with undo | `feat:` (minor) |
| 5 | **Lag en kopi** of a whole quiz, library search, board preview | `feat:` (minor) |

A good result for steps 1–4: someone builds a new quiz from two categories and a few single questions taken from
other quizzes, picks a stored song for one question, edits the copies, reloads the page, and saves the quiz. Neither
source quiz changes.

---

## Step 1: stop losing recent edits

Two cases were reproduced in Chromium.

### 1a. Browser Back while an autosave is waiting

`saveSoon()` waits 400 ms before writing the draft. If Back is pressed in that time, `hashchange` calls `route()`
(`static/builder.js:833`), which reloads the list with `drafts = readStored() ?? drafts`. That reload discards the
unsaved change, and then `showStart()` sets `current = null`, so `pagehide` has nothing left to save. The
**← Alle utkast** button doesn't lose data, because it calls `saveNow()` first. The bug affects only browser
navigation.

Fix: save pending edits before any change of view.

```js
function flushDraft() {
  if (saveTimer) saveNow();
}

function route() {
  flushDraft();                         // before re-reading storage, or the pending edit is lost
  drafts = readStored() ?? drafts;
  ...
}
```

Also call `flushDraft()` from `showStart()` and `openEditor()`, so any future path that changes view is covered.
`saveNow()` already re-reads storage before writing (`writeDrafts`), so changes from another tab are still merged.

### 1b. Typing while the quiz is being saved

`upload()` (`static/builder.js:771`) posts `toQuiz(current.quiz)`, disables only the submit button, and when the
server responds it calls `dropDraft(current.id)` and shows the "Lagret" view. If the author typed during the request,
the server stores the old text, and the draft with the newer edit is deleted.

Fix: treat a save as a snapshot of one draft revision.

- Add a revision counter to each draft, `rev: 0`. Increase it in the `input` handler and in every structural action
  (move, delete, add, import). Old drafts without `rev` read as 0. Don't change `updated`: it records when the draft
  was last written.
- When saving starts, record `{ id: current.id, rev: current.rev }` together with the quiz that is sent.
- On success:
  - **Same revision:** drop the draft and show "Lagret", as now.
  - **Newer revision:** keep the draft and stay in the editor. Set `current.origin = body.slug`,
    `current.originTitle = body.title` and `current.quiz.slug = body.slug`, so the next save replaces this quiz
    instead of getting a 409. Show the status "Lagret. Du har endringer etter lagringen, som ikke er lagret ennå."
    with a **Lagre igjen** button.
  - **Draft closed in the meantime:** the user has navigated away, so `current` is now another draft or null. Use
    the recorded id and revision, never `current`. Drop the draft only if its stored revision still matches.
    Otherwise update its `origin` as above.
- Keep the fields editable while saving, so a slow connection doesn't block typing. Set `aria-busy` on the save bar
  and show "Lagrer …".
- Ignore a second submit while a save is running.
- The 409 confirm currently calls `upload(true)` again. That retry must send the same recorded snapshot, not the
  current form.

### 1c. Browser regression checks

There are no browser tests yet, and CI only runs `unittest`. Add them without making Playwright a requirement for
everyone:

- `tests/browser/test_builder.py`, a `unittest.TestCase` marked `skipUnless(playwright is importable)`, so
  `python -m unittest discover -s tests -t .` still passes without it.
- The fixture runs `create_app(db_path=<tmp sqlite>, password=..., media_dir=<tmp dir>)` with
  `werkzeug.serving.make_server` on a free port in a thread. The browser context sends the password with
  `http_credentials`.
- `requirements-dev.txt` with `playwright` pinned. The CI job `browser` installs it and runs
  `playwright install --with-deps chromium`, then runs only `tests/browser`. Keep it a separate job, so a Chromium
  download problem doesn't hide unit test results.

Cases for step 1:

1. A new draft: type a title, go Back within 400 ms (`page.go_back()` right after `fill`), open the draft again, and
   check that the title is still there.
2. Hold `POST /lag` open with `page.route(...)`, type a new title, then let the request finish. Check that the
   server has the old title, the draft still exists with the new title, and its `origin` is the saved slug. Then
   save again and check that the server has the new title and the draft is gone.
3. The same as 2 with no typing: the draft is dropped and "Lagret" is shown, as before.

Update `docs/quizzes.md`: say that a draft is kept when it changes during a save.

---

## Step 2: choose a stored audio file from a searchable list

Today the author types a file name from the media folder into **Filnavn i media-mappen**, so they need to remember
or look up exact names such as `80s/take on me.mp3`. Instead, make that field a combobox: it lists the files on the
server and filters them as the author types.

### Server

The builder's page doesn't have the list of files, and `/lydfiler` only returns HTML. Add a JSON route next to the
builder's other audio routes:

`GET /lag/lyd` returns `[{ "name": "80s/take on me.mp3", "size": 3145728, "modified": "2026-11-02T18:04:00+00:00",
"quizzes": ["Fredagskviss"] }, ...]`, sorted by name.

- Reuse `media_files()` (`app.py:1295`), which already finds the audio files and the quizzes that use them. Return
  only the name, size, date and quiz titles. The response leaves out disk usage and the on-TV flag.
- `GET /lag/lyd` without a path doesn't conflict with `GET /lag/lyd/<path:name>` (playback) or `POST /lag/lyd`
  (upload). Like all routes, it is behind the app password. It is a GET, so the same-origin check for POSTs doesn't
  apply. It returns only names that the builder can already play through `/lag/lyd/<name>`.
- Unit tests in `tests/test_app.py`: the list matches the media folder, files in subfolders are listed, non-audio
  files aren't, each file shows the quizzes that use it, the route needs the password, and an empty folder gives
  `[]`.

### Builder

- Keep the existing text input (`data-path="...audio"`) as the value. The list is a way to fill it in, not a
  replacement. Typing a name by hand still works, and the server still checks that the file exists.
- Make the input an ARIA combobox (`role="combobox"`, `aria-autocomplete="list"`, `aria-expanded`,
  `aria-controls`) with a `role="listbox"` popup below it. Don't use `<datalist>`. Its filtering and appearance vary
  between browsers, it is weak in iOS Safari, and it can't show metadata.
- Load the list the first time a combobox gets focus in a session. Reuse it for all questions. Reload it after an
  upload, and when a reload is asked for, at most once a minute. While it loads, show "Henter lydfiler …". If
  loading fails, show "Fant ikke lydfilene. Du kan fortsatt skrive filnavnet." and keep the field working.
- Filtering: compare case-insensitively against the whole path and ignore diacritics, so `ost` finds `Øst.mp3`. The
  search text may appear anywhere in the name, and matches at the start of a name come first. Highlight the matched
  part, show at most 50 results, and show "Ingen treff" when nothing matches.
- Each result shows the file name, folder, size, and "brukes i …" when quizzes use it. This helps the author choose
  between near-duplicates, but reuse is allowed.
- Keyboard: ↓/↑ move through the results, Enter selects, Esc closes and keeps the typed text, and Tab leaves the
  field without selecting. On touch screens, each result is at least 44 px tall.
- Selecting a file sets the value with the same `setPath`/`saveSoon()` call as typing. It clears an `invalid` mark
  and stops a clip that is playing for that question. **▶ Test** and Start/Slutt then work as now.
- **Last opp lydfil** stays next to the field. After an upload, the new file is added to the list and selected, as
  the upload already fills in the name.

Browser checks: put two files in the temporary media folder, type part of a name, choose a file with the keyboard,
and check the field value and draft. Check that a hand-typed name still saves, and that a failed list request still
leaves the field usable.

Update `docs/quizzes.md`: describe the list.

---

## Step 3: overview and focused editing

The bundled quiz (5 categories × 5 questions) is 9,149 px tall at 1440 × 1000 and 8,877 px at 390 × 844, with
every question open and **Lagre** at the bottom.

### Layout

- **Desktop (≥ 900 px):** a category list on the left. Each item shows the name, the number of questions, a music
  mark ♪, and completion, such as `4/5`. The active category's editor is on the right.
- **Phone:** a category `<select>` with the same information at the top, then the same rows in one column.
- **Question rows:** each row shows the points, a one-line excerpt of the question, ♪ for music, and its status
  (complete, or "mangler svar"/"mangler spørsmål"). Tapping a row opens the full editor for that question. Open
  one question at a time by default.
- Which category and question are open is view state. Keep it in memory and in the hash
  (`#utkast/<id>/k/<ci>`), not in the quiz. A reload brings the author back to the same category.
- The `[data-path]` model doesn't change. Rows render from `current.quiz`, and only the open question has inputs.
  `fieldFor()` in `showProblems` must switch to the problem's category and open the question before it focuses the
  field.

### Around the questions

- **Sticky save bar** at the bottom of the viewport: draft status, progress ("18 av 25 spørsmål utfylt"), the number
  of problems, and **Lagre kvissen**. The less frequent actions (download, delete draft) move to a "⋯" menu at the
  top.
- **Progress** counts questions whose question and answer are both filled in, and whose music, if music is chosen,
  has a video or file. Say "utfylt", not "gyldig": only the server's check is complete.
- **Settings:** title and slug stay at the top. Participants go into a collapsed **Innstillinger** section, so
  writing questions starts sooner.
- **Finale:** a checkbox. Its fields show only when it is checked.
- Keep the blue and gold styling. Text fields are at most about 60ch wide. Leave clear space between the
  navigation, the content, and the secondary actions.

### Norwegian hints, focus and touch

- Check the quiz in the browser before sending it. The checks cover a missing title, category name, question or
  answer, points that aren't a positive whole number, and a music question without a video or file. The messages
  are short and Norwegian, such as "Skriv et svar." and "Poeng må være et helt tall over 0.". Show them next to the
  field and in the problems list. If any are found, don't send the quiz. The server stays the authority: whatever
  it reports is still shown as now. The server's English messages aren't changed.
- Move and delete buttons are at least 44 × 44 px. Delete is visually and physically separated from ↑ ↓.
- After a move, focus returns to the same action button on the moved item, at its new index. If that button is now
  disabled at the edge, focus goes to the item's other move button. This replaces the current loss of focus to
  `BODY`. After a delete, focus goes to the next item, or to the previous one if the deleted item was last.
- **Dupliser** for a question and for a category, within the quiz. Limits apply (see step 4).
- **Undo** for structural changes: an in-memory stack (the last 20) of `structuredClone(current.quiz)` taken before
  each move, delete, duplicate or import. Changes are announced in an `aria-live` region with **Angre**. Ctrl/Cmd+Z
  works outside text fields; inside a field, the browser's own undo is left alone.

Browser checks: the category list switches categories. Open, edit and close a question. A move keeps focus on its
button. Undo restores a deleted question. A server problem in category 3 switches to it and focuses the field. The
save bar stays visible while scrolling. Check touch target sizes at 390 × 844.

---

## Step 4: Hent fra annen kviss

*Since changed: the popup is now **Hent kategori**, for whole categories, and single questions are fetched from
**Spørsmålsbanken** (🔍 in an empty row). See [quizzes.md](quizzes.md#building-a-quiz-in-the-browser).*

Today there is no way to reuse a category or question except retyping it. Opening a stored quiz makes a draft that
**replaces** that quiz, and changing the title doesn't make a copy.

### Workflow

1. Next to **＋ Kategori** (and in an empty category), add **Hent fra annen kviss**.
2. A dialog (`<dialog>`, modal, focus kept inside, Esc closes) lists **lagrede kviss** from `GET /api/quizzes`, with
   a title filter. The heading says "Lagrede kviss": drafts in this browser aren't listed.
3. Choosing a quiz loads `GET /api/quizzes/<slug>` and shows its categories with each question's points, question
   and a short answer preview, and ♪ for music. A filter searches the loaded quiz's questions and answers.
4. Two actions:
   - **Legg til hele kategorien**: adds a copy of the category at the end, keeping the order and points.
   - **Select questions** (checkboxes), choose the target category in the draft (an existing one or "ny kategori"),
     and click **Legg til n spørsmål**. Points are kept by default and can be changed per question before they are
     added.
5. After adding, the dialog closes, the editor switches to the target category, the new rows are briefly highlighted,
   and a status says "La til 5 spørsmål fra «Fredagskviss» i «Sport» – Angre". **Angre** uses step 3's undo stack.

### Rules

- **Copies, not links.** Convert with the existing `fromQuiz` mapping, so the question, answer, points, YouTube or
  audio reference, start and end come along together. Later edits in either quiz don't affect the other. There are
  no shared question IDs.
- **Audio** on the same server: copy the file name and clip times, not the file. Saving still checks that the file
  exists. If a file has been deleted since, the server's problem points at the field, and step 2's list helps pick
  another one.
- **Limits** (12 categories, 20 questions per category): check before adding. Disable the action and say why, for
  example "Kategorien har plass til 3 spørsmål til". Never cut an import short without saying so.
- **Likely duplicates:** if a question with the same question and answer text (trimmed, case-insensitive) is already
  in the draft, mark it in the dialog with "finnes allerede i «Sport»". Don't block it.
- **Source attribution**, if kept, goes in draft metadata (`draft.imports: [{ slug, title, category }]`), which is
  only in localStorage. `toQuiz` doesn't send it, because the schema rejects unknown keys.
- Fetching the full quiz per pick is enough for a first version. If libraries get large, add
  `GET /api/questions?q=` to search on the server instead of loading every quiz in the browser.

Browser checks: import a whole category into an empty draft, import 3 selected questions into an existing category,
and test **Angre**. Check that an import over 20 questions is refused with a message. Reload the page and check that
the copies are still in the draft. Save, then check with the API that the source quiz hasn't changed.

---

## Step 5: whole-quiz copy, library search, preview

- **Lag en kopi** in the list of stored quizzes on `/lag`. It makes a new draft with `origin: null`, the title
  "<tittel> (kopi)" and an **empty slug**, so saving creates a new quiz from the title instead of replacing the
  original. The existing 409 still guards against name clashes.
- **Library search:** a filter over the stored-quiz list on `/lag`, and if needed the server search from step 4.
- **Board preview:** a read-only view of the draft as the TV board shows it, for checking category name lengths and
  point layout.

---

## Out of scope

- Shared or synced questions (one question in several quizzes, updated everywhere). This needs IDs, versions and
  update rules, and copying is enough for now.
- Sharing drafts between browsers. Drafts stay in localStorage.
- Translating the API's validation messages. They stay English, as `schemas.py` intends.

## Checks for every step

- `ruff check .` and `python -m unittest discover -s tests -t .`, plus the browser tests where Playwright is
  installed.
- Manual check at 1440 × 1000 and 390 × 844. If possible, check once on a real iPhone in Safari, which the review
  didn't cover, especially for the combobox, the sticky bar and `<dialog>`.
- `docs/quizzes.md` describes what changed.

## As built: differences from the plan

- **Step 1:** after a save that had edits made during it, the status says so and the ordinary **Lagre kvissen**
  saves again; there is no separate **Lagre igjen** button.
- **Step 3:** on a phone, ↑ ↓ for a question show once it is opened, to leave room for the question in each row.
  Category names in the list get a red outline when something in them needs fixing. Only the builder's own
  (Norwegian) check prefixes a problem with its place ("«Geografi», 300: …"); the server's messages already name it.
- **Step 4:** copies are recorded in the draft as `imports` (source slug, title, what, when), which only lives in
  localStorage. Picking the quiz being edited copies from its stored version.
- **Step 5:** the board preview reuses the TV board's CSS classes, sized with container query units. The library
  search filters the server-rendered list in the browser; no search endpoint was needed yet.
