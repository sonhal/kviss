// The quiz builder (/lag): write a quiz in the browser, then save it to the server.
// Drafts live in localStorage while they are being written, so a closed tab or a
// reloaded phone keeps the work. The server checks the finished quiz exactly like
// an uploaded file (schemas.py), and its problems are shown next to the fields.
(() => {
  "use strict";

  const root = document.getElementById("builder");
  if (!root) return;
  root.hidden = false;

  const KEY = "kviss.utkast";
  const MAX_CATEGORIES = 12;
  const MAX_QUESTIONS = 20;
  const MAX_AUDIO_MB = Number(root.dataset.audioMaxMb) || 25;
  const MAX_IMAGE_MB = Number(root.dataset.imageMaxMb) || 20;
  const $ = (selector, el = root) => el.querySelector(selector);
  const views = { start: $("#builder-start"), editor: $("#builder-editor"), saved: $("#builder-saved") };
  const editor = views.editor;
  const sourceEl = document.getElementById("builder-source");
  const source = sourceEl ? JSON.parse(sourceEl.textContent) : null; // the stored quiz, on /lag/<slug>

  // --- drafts in localStorage ------------------------------------------------
  // Draft: { id, origin: slug of the stored quiz it was opened from or null,
  //          originTitle, updated: ISO time, rev: count of edits, quiz: the form (see fromQuiz) }.
  // rev tells a save apart from edits made while it was on its way (see upload).
  // Storage can be missing or full (private browsing); the builder still works,
  // the drafts are then only kept until the page is closed.

  let drafts = [];

  function readStored() {
    try {
      const list = JSON.parse(localStorage.getItem(KEY) || "[]");
      return Array.isArray(list) ? list.filter((d) => d && typeof d.id === "string" && d.quiz) : [];
    } catch (_) {
      return null;
    }
  }

  // Changes re-read the stored list first, so drafts written in another tab are kept.
  function writeDrafts(change) {
    drafts = readStored() ?? drafts;
    change();
    try {
      localStorage.setItem(KEY, JSON.stringify(drafts));
      return true;
    } catch (_) {
      return false;
    }
  }

  const putDraft = (draft) => writeDrafts(() => {
    const i = drafts.findIndex((d) => d.id === draft.id);
    if (i < 0) drafts.push(draft); else drafts[i] = draft;
  });
  const dropDraft = (id) => writeDrafts(() => { drafts = drafts.filter((d) => d.id !== id); });

  try {
    localStorage.setItem(`${KEY}.test`, "1");
    localStorage.removeItem(`${KEY}.test`);
  } catch (_) {
    $("#builder-no-storage").hidden = false;
  }
  drafts = readStored() ?? [];

  function newId() {
    return crypto.randomUUID ? crypto.randomUUID() : `${Date.now().toString(36)}-${Math.random().toString(36).slice(2)}`;
  }

  // --- the form: the quiz as the inputs hold it --------------------------------
  // Every value is the text in its input, so a half-typed number survives a reload.
  // toQuiz turns it into quiz JSON for the server.

  const blankQuestion = (value) => ({
    value: value ? String(value) : "", question: "", answer: "",
    source: "", youtube: "", audio: "", start: "", end: "", image: "", answer_image: "",
  });
  const blankCategory = () => ({ name: "", questions: [100, 200, 300, 400, 500].map(blankQuestion) });
  const text = (v) => (v == null ? "" : String(v));

  function fromQuiz(quiz) {
    return {
      title: text(quiz.title),
      slug: text(quiz.slug),
      players: (quiz.players || []).join("\n"),
      categories: (quiz.categories || [blankCategory()]).map((c) => ({
        name: text(c.name),
        questions: (c.questions || []).map((q) => ({
          value: text(q.value), question: text(q.question), answer: text(q.answer),
          source: q.youtube ? "youtube" : q.audio ? "audio" : "",
          youtube: text(q.youtube), audio: text(q.audio), start: text(q.start), end: text(q.end),
          image: text(q.image), answer_image: text(q.answer_image),
        })),
      })),
      finalOn: Boolean(quiz.final),
      final: { category: text(quiz.final?.category), question: text(quiz.final?.question), answer: text(quiz.final?.answer),
        image: text(quiz.final?.image), answer_image: text(quiz.final?.answer_image) },
    };
  }
  const blankForm = () => fromQuiz({});

  // Drafts from before pictures existed lack their fields.
  function upgradeForm(form) {
    for (const q of form.categories.flatMap((c) => c.questions)) {
      q.image ??= "";
      q.answer_image ??= "";
    }
    form.final.image ??= "";
    form.final.answer_image ??= "";
    return form;
  }

  // The picture fields that are filled in, as the quiz names them.
  function withPictures(out, part) {
    for (const key of ["image", "answer_image"]) {
      if (part[key]?.trim()) out[key] = part[key].trim();
    }
    return out;
  }

  // A whole number, or what was typed (the server then says what's wrong with it).
  function wholeNumber(value) {
    value = value.trim();
    if (!value) return null;
    return /^-?\d+$/.test(value) ? Number(value) : value;
  }

  // Seconds into a clip: "75", "42.5" or "1:15". Empty means left out.
  function seconds(value) {
    value = value.trim().replace(",", ".");
    if (!value) return null;
    if (/^\d+(\.\d+)?$/.test(value)) return Number(value);
    const m = value.match(/^(\d+):([0-5]?\d(\.\d+)?)$/);
    return m ? Number(m[1]) * 60 + Number(m[2]) : value;
  }

  // A pasted YouTube link becomes the 11-character video ID the quiz needs.
  function youtubeId(value) {
    value = value.trim();
    if (/^[\w-]{11}$/.test(value)) return value;
    try {
      const url = new URL(value.includes("://") ? value : `https://${value}`);
      const id = url.hostname.endsWith("youtu.be")
        ? url.pathname.slice(1)
        : url.searchParams.get("v") || url.pathname.match(/^\/(?:shorts|embed|live)\/([^/]+)/)?.[1];
      if (id && /^[\w-]{11}$/.test(id)) return id;
    } catch (_) { /* not a link: leave it for the server to explain */ }
    return value;
  }

  function toQuiz(form) {
    const quiz = { title: form.title };
    if (form.slug) quiz.slug = form.slug;
    quiz.players = form.players.split("\n").map((p) => p.trim()).filter(Boolean);
    quiz.categories = form.categories.map((c) => ({
      name: c.name,
      questions: c.questions.map((q) => {
        const out = { value: wholeNumber(q.value), question: q.question, answer: q.answer };
        if (q.source === "youtube") out.youtube = youtubeId(q.youtube);
        if (q.source === "audio") out.audio = q.audio.trim();
        if (q.source) {
          const start = seconds(q.start);
          const end = seconds(q.end);
          if (start !== null) out.start = start;
          if (end !== null) out.end = end;
        }
        return withPictures(out, q);
      }),
    }));
    if (form.finalOn) {
      const { category, question, answer } = form.final;
      quiz.final = withPictures({ category, question, answer }, form.final);
    }
    return quiz;
  }

  // "categories.0.questions.2.value" -> form.categories[0].questions[2].value
  function setPath(obj, path, value) {
    const keys = path.split(".");
    const last = keys.pop();
    for (const key of keys) obj = obj[key];
    obj[last] = value;
  }
  const getPath = (obj, path) => path.split(".").reduce((o, key) => o?.[key], obj);

  // --- views -------------------------------------------------------------------
  // The editor shows one category at a time (the list beside it, or the row of chips above it on a
  // phone, picks which), with each question as a short row; one question at a time is open for editing.

  let current = null; // the draft open in the editor
  let resumedId = null; // a draft of the quiz on /lag/<slug> that was there before the page opened
  let activeCat = 0; // the category shown
  let openQ = null; // the question open in it, or null
  let navCat = null; // the category the row of chips was last scrolled to
  let problems = []; // [{ message, location }] from the last save, until their fields are edited

  function show(name) {
    stopClip();
    for (const [key, el] of Object.entries(views)) el.hidden = key !== name;
    window.scrollTo(0, 0);
    root.closest(".admin")?.scrollTo(0, 0);
  }

  const when = (iso) => new Date(iso).toLocaleString("nb-NO", { dateStyle: "short", timeStyle: "short" });
  const count = (n, one, many) => `${n} ${n === 1 ? one : many}`;
  const draftHref = (id, ci) => `#utkast/${id}${ci ? `/k/${ci}` : ""}`;
  const listing = (items) => (items.length < 2 ? items.join("") : `${items.slice(0, -1).join(", ")} og ${items.at(-1)}`);

  function h(tag, attrs = {}, ...children) {
    const el = document.createElement(tag);
    for (const [key, value] of Object.entries(attrs)) {
      if (value === false || value == null) continue;
      if (key === "class") el.className = value;
      else if (key === "text") el.textContent = value;
      else if (key === "value") el.value = value;
      else el.setAttribute(key, value === true ? "" : value);
    }
    el.append(...children.filter((c) => c != null && c !== false));
    return el;
  }

  // A choice between a few things, all of them visible: radio buttons drawn as one row of buttons.
  // options: [{ value, text, disabled }]; attrs go on each radio button.
  function choice(name, options, value, attrs = {}) {
    return options.map((o) => h("label", { class: "choice" },
      h("input", { type: "radio", name, value: o.value, checked: String(o.value) === String(value), disabled: o.disabled, ...attrs }),
      h("span", { text: o.text })));
  }

  function showStart() {
    flushDraft();
    // A new draft nobody typed anything into isn't worth keeping.
    const blank = JSON.stringify(blankForm());
    if (drafts.some((d) => !d.origin && JSON.stringify(d.quiz) === blank)) {
      writeDrafts(() => { drafts = drafts.filter((d) => d.origin || JSON.stringify(d.quiz) !== blank); });
    }
    current = null;
    renderDrafts();
    show("start");
  }

  function renderDrafts() {
    const list = [...drafts].sort((a, b) => (b.updated || "").localeCompare(a.updated || ""));
    $("#builder-drafts").replaceChildren(...list.map((d) => {
      const questions = d.quiz.categories.reduce((n, c) => n + c.questions.length, 0);
      return h("li", { class: "builder-draft" },
        h("a", { class: "quiz-pick", href: draftHref(d.id) },
          h("strong", { text: d.quiz.title.trim() || "Uten tittel" }),
          h("span", { class: "muted", text: [
            count(d.quiz.categories.length, "kategori", "kategorier"),
            count(questions, "spørsmål", "spørsmål"),
            d.quiz.finalOn ? "finale" : null,
            d.origin ? `endrer «${d.originTitle || d.origin}»` : null,
            `sist endret ${when(d.updated)}`,
          ].filter(Boolean).join(" · ") })),
        h("button", { type: "button", class: "tool bad", "data-action": "draft-delete", "data-id": d.id,
          "aria-label": `Slett utkastet «${d.quiz.title.trim() || "Uten tittel"}»`, text: "✕" }));
    }));
    $("#builder-no-drafts").hidden = list.length > 0;
  }

  function openEditor(draft, ci = 0) {
    flushDraft();
    upgradeForm(draft.quiz);
    current = draft;
    undoStack = [];
    problems = [];
    activeCat = Math.min(ci, Math.max(0, draft.quiz.categories.length - 1));
    openQ = null;
    navCat = null;
    show("editor"); // first, so the row of categories can be measured and scrolled
    fillEditor();
  }

  function fillEditor() {
    const form = current.quiz;
    editor.querySelectorAll("[data-path]").forEach((el) => {
      if (el.closest(".builder-categories")) return;
      const value = getPath(form, el.dataset.path);
      if (el.type === "checkbox") el.checked = Boolean(value); else el.value = value ?? "";
    });
    renderFinal();
    renderSettings();
    renderReplaces();
    renderCategories();
    announce("");
    setStatus(current.updated ? `Utkast lagret ${when(current.updated)}` : "");
  }

  function renderFinal() {
    const final = $(".builder-final", editor);
    const pictures = $(".builder-final-pictures", editor);
    pictures.replaceChildren(...pictureFields("final", current.quiz.final, "finale"));
    pictures.closest("details").open = hasPicture(current.quiz.final);
    final.hidden = !current.quiz.finalOn;
    final.disabled = !current.quiz.finalOn;
  }

  function renderSettings() {
    const players = current.quiz.players.split("\n").filter((p) => p.trim()).length;
    $(".builder-settings-what", editor).textContent = players ? `· ${count(players, "deltaker", "deltakere")}` : "· deltakere";
  }

  function renderReplaces() {
    const replaces = $(".builder-replaces", editor);
    replaces.hidden = !current.origin && !current.copyOf;
    replaces.replaceChildren();
    if (!current.origin && current.copyOf) {
      replaces.append(`En kopi av «${current.copyOf}». Den blir en ny kviss når du lagrer, og originalen blir som den er.`);
    }
    if (current.origin) {
      replaces.append(`Endrer den lagrede kvissen «${current.originTitle || current.origin}». Når du lagrer, `
        + "erstattes den. Spill som allerede er startet, beholder sin egen kopi.");
      if (source && source.slug === current.origin && resumedId === current.id) {
        replaces.append(" Du fortsetter på et utkast fra ", when(current.updated), ". ",
          h("button", { type: "button", class: "tool", "data-action": "reload-source",
            text: "Hent den lagrede versjonen" }));
      }
    }
  }

  // --- what is missing --------------------------------------------------------------
  // Enough to show progress and to stop a save the server would refuse anyway. The server's
  // check (schemas.py) stays the authority: it also checks e.g. that an audio file exists.

  const AUDIO_TYPES = [".mp3", ".m4a", ".aac", ".wav"];
  const IMAGE_TYPES = [".jpg", ".jpeg", ".png", ".webp", ".gif"];

  function checkPictures(part, add, ...at) {
    for (const key of ["image", "answer_image"]) {
      const name = (part[key] || "").trim();
      if (!name) continue;
      if (!IMAGE_TYPES.some((ext) => name.toLowerCase().endsWith(ext))) {
        add("Bildet må være JPEG, PNG, WebP eller GIF. Last det opp, så ordnes det.", ...at, key);
      } else if (media.image.files && !media.image.files.some((f) => f.name === name)) {
        add(`Finner ikke bildet «${name}» på serveren. Velg et fra listen, eller last det opp.`, ...at, key);
      }
    }
  }
  const positive = (value) => {
    const n = wholeNumber(value);
    return Number.isInteger(n) && n > 0 && n <= 1_000_000;
  };

  function missing(q) {
    const out = [];
    if (!positive(q.value)) out.push("poeng");
    if (!q.question.trim()) out.push("spørsmål");
    if (!q.answer.trim()) out.push("svar");
    if (q.source === "youtube" && !/^[\w-]{11}$/.test(youtubeId(q.youtube))) out.push("YouTube-lenke");
    if (q.source === "audio" && !q.audio.trim()) out.push("lydfil");
    return out;
  }

  // The problems a save would run into, in Norwegian, with where they are.
  function check(form) {
    const found = [];
    const add = (message, ...location) => found.push({ message, location, local: true });
    if (!form.title.trim()) add("Skriv en tittel.", "title");
    if (!form.categories.length) add("Kvissen trenger minst én kategori.");
    form.categories.forEach((cat, ci) => {
      if (!cat.name.trim()) add("Gi kategorien et navn.", "categories", ci, "name");
      if (!cat.questions.length) add("Kategorien trenger minst ett spørsmål.", "categories", ci);
      cat.questions.forEach((q, qi) => {
        const at = ["categories", ci, "questions", qi];
        if (!positive(q.value)) add("Poeng må være et helt tall over 0.", ...at, "value");
        if (!q.question.trim()) add("Skriv spørsmålet.", ...at, "question");
        if (!q.answer.trim()) add("Skriv svaret.", ...at, "answer");
        if (q.source === "youtube" && !/^[\w-]{11}$/.test(youtubeId(q.youtube))) {
          add("Lim inn en YouTube-lenke eller en video-ID.", ...at, "youtube");
        }
        if (q.source === "audio") {
          const name = q.audio.trim();
          if (!name) add("Velg en lydfil.", ...at, "audio");
          else if (!AUDIO_TYPES.some((ext) => name.toLowerCase().endsWith(ext))) {
            add("Lydfilen må være MP3, M4A, AAC eller WAV.", ...at, "audio");
          } else if (media.audio.files && !media.audio.files.some((f) => f.name === name)) {
            add(`Finner ikke «${name}» på serveren. Velg en fil fra listen, eller last den opp.`, ...at, "audio");
          }
        }
        if (q.source) {
          const start = seconds(q.start);
          const end = seconds(q.end);
          if (start !== null && typeof start !== "number") {
            add("Start må være sekunder (75) eller minutter og sekunder (1:15).", ...at, "start");
          }
          if (end !== null && typeof end !== "number") {
            add("Slutt må være sekunder (90) eller minutter og sekunder (1:30).", ...at, "end");
          } else if (typeof end === "number" && end <= (typeof start === "number" ? start : 0)) {
            add("Slutt må være etter start.", ...at, "end");
          }
        }
        checkPictures(q, add, ...at);
      });
    });
    if (form.finalOn) {
      if (!form.final.category.trim()) add("Skriv finalekategorien.", "final", "category");
      if (!form.final.question.trim()) add("Skriv finalespørsmålet.", "final", "question");
      if (!form.final.answer.trim()) add("Skriv finalesvaret.", "final", "answer");
      checkPictures(form.final, add, "final");
    }
    return found;
  }

  // ["categories", 0, "questions", 1, "answer"] -> "«Sport», 200"
  function placeOf(location) {
    const [kind, ci, , qi] = location;
    if (kind === "title") return "Tittel";
    if (kind === "players") return "Deltakere";
    if (kind === "final") return "Finale";
    if (kind !== "categories" || typeof ci !== "number") return "";
    const cat = current.quiz.categories[ci];
    const name = cat?.name.trim() ? `«${cat.name.trim()}»` : `Kategori ${ci + 1}`;
    if (typeof qi !== "number") return name;
    const q = cat?.questions[qi];
    return `${name}, ${q && positive(q.value) ? q.value.trim() : `spørsmål ${qi + 1}`}`;
  }

  const sameSpot = (location, path) => location.join(".") === path;
  const within = (location, prefix) => location.slice(0, prefix.length).join(".") === prefix.join(".");

  // --- rendering the categories ----------------------------------------------------

  // After a change to the categories or questions: the problems' places may have moved.
  function renderCategories() {
    clearProblems();
    renderEditor();
  }

  function renderEditor() {
    stopClip();
    const cats = current.quiz.categories;
    activeCat = Math.min(Math.max(0, activeCat), Math.max(0, cats.length - 1));
    const cat = cats[activeCat];
    if (!cat || openQ >= cat.questions.length) openQ = null;
    renderNav();
    $(".builder-categories", editor).replaceChildren(cat ? categoryEl(cat, activeCat)
      : h("div", { class: "builder-empty" },
        h("p", { class: "muted", text: "Ingen kategorier ennå. Lag en ny, eller hent en fra en annen kviss." }),
        h("p", {}, h("button", { type: "button", class: "tool", "data-action": "import", text: "📥 Hent fra annen kviss" }))));
    markProblems();
    renderProgress();
  }

  function renderNav() {
    const cats = current.quiz.categories;
    const label = (cat, ci) => cat.name.trim() || `Kategori ${ci + 1}`;
    const summary = (cat) => {
      const done = cat.questions.filter((q) => !missing(q).length).length;
      return [`${done}/${cat.questions.length}`, cat.questions.some((q) => q.source) ? "♪" : null,
        cat.questions.some(hasPicture) ? "🖼" : null].filter(Boolean).join(" · ");
    };
    const flagged = new Set(problems.filter((p) => p.location[0] === "categories").map((p) => p.location[1]));
    const list = $(".builder-cat-list", editor);
    const scrolled = list.scrollLeft;
    list.replaceChildren(...cats.map((cat, ci) => h("li", {},
      h("button", { type: "button", class: `builder-cat-pick${flagged.has(ci) ? " has-problem" : ""}`, "data-action": "cat-show",
        "data-index": ci, "aria-current": ci === activeCat ? "true" : null },
        h("span", { class: "builder-cat-pick-name", text: label(cat, ci) }),
        h("span", { class: "muted", text: summary(cat) }),
        flagged.has(ci) ? h("span", { class: "visually-hidden", text: " (har feil)" }) : null))));
    // On a phone the list is a row that scrolls sideways: stay where it was, or go to the category just picked.
    list.scrollLeft = scrolled;
    if (navCat !== `${current.id}/${activeCat}/${cats.length}`) {
      navCat = `${current.id}/${activeCat}/${cats.length}`;
      const chip = list.children[activeCat];
      if (chip && list.scrollWidth > list.clientWidth) {
        list.scrollLeft += chip.getBoundingClientRect().left - list.getBoundingClientRect().left
          - (list.clientWidth - chip.offsetWidth) / 2;
      }
    }
    $('[data-action="cat-add"]', editor).disabled = cats.length >= MAX_CATEGORIES;
  }

  function renderProgress() {
    const questions = current.quiz.categories.flatMap((c) => c.questions);
    const done = questions.filter((q) => !missing(q).length).length;
    $(".builder-progress", editor).textContent = `${done} av ${count(questions.length, "spørsmål", "spørsmål")} utfylt`;
    const link = $(".builder-problems-link", editor);
    link.hidden = !problems.length;
    link.textContent = problems.length === 1 ? "1 ting å rette" : `${problems.length} ting å rette`;
  }

  function toolButton(action, index, text, label, attrs = {}) {
    return h("button", { type: "button", class: "tool", "data-action": action, "data-index": index,
      "aria-label": label, title: label, text, ...attrs });
  }

  function categoryEl(cat, ci) {
    const path = `categories.${ci}`;
    const id = `b-cat-${ci}`;
    const n = current.quiz.categories.length;
    return h("fieldset", { class: "builder-category", "data-loc": path, "data-ci": ci },
      h("div", { class: "builder-row" },
        h("label", { for: id, class: "builder-cat-label", text: `Kategori ${ci + 1} av ${n}` }),
        h("span", { class: "builder-tools" },
          toolButton("cat-up", ci, "↑", "Flytt kategorien opp", { disabled: ci === 0 }),
          toolButton("cat-down", ci, "↓", "Flytt kategorien ned", { disabled: ci === n - 1 }),
          toolButton("cat-dup", ci, "⧉ Kopi", "Lag en kopi av kategorien", { disabled: n >= MAX_CATEGORIES }))),
      h("input", { id, type: "text", maxlength: 100, autocomplete: "off", placeholder: "Geografi",
        "data-path": `${path}.name`, value: cat.name }),
      h("ol", { class: "builder-questions" }, ...cat.questions.map((q, qi) => questionEl(q, ci, qi, cat.questions.length))),
      h("div", { class: "builder-row builder-cat-actions" },
        h("button", { type: "button", class: "tool", "data-action": "q-add", "data-ci": ci,
          disabled: cat.questions.length >= MAX_QUESTIONS, text: "＋ Spørsmål" }),
        h("button", { type: "button", class: "tool bad builder-cat-delete", "data-action": "cat-delete", "data-index": ci,
          text: "Slett kategorien" })));
  }

  function rowContent(q) {
    const lack = missing(q);
    const excerpt = q.question.trim().replace(/\s+/g, " ");
    return [
      h("span", { class: "builder-q-points", text: q.value.trim() || "–" }),
      h("span", { class: `builder-q-text${excerpt ? "" : " muted"}`, text: excerpt || "Uten spørsmål" }),
      q.source ? h("span", { class: "builder-q-music", title: "Musikk", text: "♪" }) : null,
      hasPicture(q) ? h("span", { class: "builder-q-music", title: "Bilde", text: "🖼" }) : null,
      h("span", { class: `builder-q-state${lack.length ? "" : " done"}`,
        text: lack.length ? `mangler ${listing(lack)}` : "✓ utfylt" }),
    ];
  }

  function questionEl(q, ci, qi, length) {
    const path = `categories.${ci}.questions.${qi}`;
    const open = openQ === qi;
    const bodyId = `b-q-${ci}-${qi}`;
    return h("li", { class: `builder-question${open ? " open" : ""}`, "data-loc": path, "data-qi": qi },
      h("div", { class: "builder-q-head" },
        h("button", { type: "button", class: "builder-q-row", "data-action": "q-open", "data-index": qi,
          "aria-expanded": String(open), "aria-controls": open ? bodyId : null }, ...rowContent(q)),
        h("span", { class: "builder-tools" },
          toolButton("q-up", qi, "↑", "Flytt spørsmålet opp", { disabled: qi === 0 }),
          toolButton("q-down", qi, "↓", "Flytt spørsmålet ned", { disabled: qi === length - 1 }))),
      open ? questionBody(q, path, bodyId, qi, length) : null);
  }

  function questionBody(q, path, id, qi, length) {
    const field = (label, key, attrs = {}, tag = "input") => h("label", { class: `builder-field builder-field-${key}` },
      h("span", { text: label }),
      h(tag, { type: tag === "input" ? "text" : null, autocomplete: tag === "input" ? "off" : null,
        "data-path": `${path}.${key}`, value: q[key], ...attrs }));
    const music = h("fieldset", { class: "builder-music" },
      h("legend", { text: "♪ Musikk" }),
      h("div", { class: "choices" }, ...choice(`b-${path.replaceAll(".", "-")}-source`, [
        { value: "", text: "Ingen" }, { value: "youtube", text: "YouTube" }, { value: "audio", text: "Lydfil" },
      ], q.source, { "data-path": `${path}.source` })),
      field("YouTube-lenke eller video-ID", "youtube", { placeholder: "https://www.youtube.com/watch?v=…" }),
      h("div", { class: "builder-field builder-field-audio" },
        h("label", { for: pickerId(path, "audio") }, h("span", { text: "Lydfil" })),
        filePicker("audio", path, "audio", q.audio, "Søk, f.eks. take on me")),
      h("div", { class: "builder-row builder-upload" },
        h("button", { type: "button", class: "tool", "data-action": "upload", text: "📁 Last opp lydfil" }),
        h("input", { type: "file", class: "builder-upload-input", hidden: true,
          accept: "audio/*,.mp3,.m4a,.mp4,.aac,.wav" })),
      h("p", { class: "muted builder-upload-status", "aria-live": "polite", hidden: true }),
      h("p", { class: "muted builder-audio-help",
        text: `Velg en fil på serveren, eller last opp en ny: MP3, M4A/MP4 (AAC), AAC eller WAV, maks ${MAX_AUDIO_MB} MB.` }),
      h("div", { class: "builder-row builder-clip" },
        field("Start", "start", { placeholder: "0:00" }),
        field("Slutt", "end", { placeholder: "slutten" }),
        h("button", { type: "button", class: "tool builder-test", "data-action": "test", text: "▶ Test" })),
      h("p", { class: "muted builder-preview", "aria-live": "polite", hidden: true }));
    showMusicFields(music, q.source);
    return h("div", { class: "builder-q-body", id },
      h("div", { class: "builder-q-main" },
        field("Poeng", "value", { type: "number", min: 1, step: 1, inputmode: "numeric", class: "builder-value" }),
        field("Spørsmål (hintet som vises)", "question", { rows: 2, maxlength: 1000 }, "textarea"),
        field("Svar", "answer", { maxlength: 1000 })),
      h("details", { class: "builder-pictures disclosure", open: hasPicture(q) },
        h("summary", { text: "🖼️ Bilder" }), ...pictureFields(path, q)),
      music,
      h("div", { class: "builder-row builder-q-actions" },
        h("button", { type: "button", class: "tool", "data-action": "q-dup", "data-index": qi,
          disabled: length >= MAX_QUESTIONS, text: "⧉ Lag en kopi" }),
        h("button", { type: "button", class: "tool", "data-action": "q-open", "data-index": qi, text: "Lukk" }),
        h("button", { type: "button", class: "tool bad builder-q-delete", "data-action": "q-delete", "data-index": qi,
          text: "Slett spørsmålet" })));
  }

  // Keep the row, the list of categories and the progress in step with what is typed.
  function refreshSummaries(el) {
    const row = el.closest(".builder-question")?.querySelector(".builder-q-row");
    if (row) {
      const q = getPath(current.quiz, el.closest(".builder-question").dataset.loc);
      row.replaceChildren(...rowContent(q));
    }
    if (el.dataset.path.startsWith("categories.")) renderNav();
    if (el.dataset.path === "players") renderSettings();
    renderProgress();
  }

  function showMusicFields(music, sourceKind) {
    music.querySelector(".builder-field-youtube").hidden = sourceKind !== "youtube";
    music.querySelector(".builder-field-audio").hidden = sourceKind !== "audio";
    music.querySelector(".builder-audio-help").hidden = sourceKind !== "audio";
    music.querySelector(".builder-upload").hidden = sourceKind !== "audio";
    if (sourceKind !== "audio") music.querySelector(".builder-upload-status").hidden = true;
    music.querySelector(".builder-clip").hidden = !sourceKind;
  }

  // --- autosave ------------------------------------------------------------------

  let saveTimer = null;
  const statusEl = $(".builder-status", editor);
  const setStatus = (message) => { statusEl.textContent = message; };

  function saveSoon() {
    clearTimeout(saveTimer);
    saveTimer = setTimeout(saveNow, 400);
  }

  // Every edit of the open draft goes through here, so a save can tell whether the draft
  // changed after it was sent.
  function changed() {
    current.rev = (current.rev || 0) + 1;
    saveSoon();
  }

  // A pending autosave is written before anything that reads the stored drafts again or
  // leaves the draft: Back in the browser, another tab's draft, the list of drafts.
  function flushDraft() {
    if (saveTimer) saveNow();
  }

  function saveNow() {
    clearTimeout(saveTimer);
    saveTimer = null;
    if (!current) return;
    current.updated = new Date().toISOString();
    setStatus(putDraft(current) ? `Utkast lagret ${when(current.updated)}` : "Utkastet kunne ikke lagres i nettleseren");
  }

  addEventListener("pagehide", () => {
    stopClip();
    flushDraft();
  });
  document.addEventListener("visibilitychange", () => {
    if (document.visibilityState === "hidden") flushDraft();
  });

  // --- editing -----------------------------------------------------------------

  editor.addEventListener("input", (e) => {
    const el = e.target.closest("[data-path]");
    if (!el || !current) return;
    const value = el.type === "checkbox" ? el.checked : el.value;
    setPath(current.quiz, el.dataset.path, value);
    if (el.classList.contains("invalid")) {
      el.classList.remove("invalid");
      el.removeAttribute("aria-invalid");
      problems = problems.filter((p) => !sameSpot(p.location, el.dataset.path));
      el.closest(".builder-question.invalid")?.classList.remove("invalid");
      renderProblemList();
    }
    if (el.dataset.path === "finalOn") renderFinal();
    if (el.dataset.path.endsWith(".source")) {
      if (clip?.question === el.closest(".builder-question")) stopClip();
      showMusicFields(el.closest(".builder-music"), value);
    }
    refreshSummaries(el);
    changed();
  });

  editor.addEventListener("change", (e) => {
    const el = e.target;
    // Show the ID as soon as a whole link has been pasted, so the host sees what is saved.
    if (!el.dataset.path?.endsWith(".youtube")) return;
    const id = youtubeId(el.value);
    if (id !== el.value) {
      el.value = id;
      setPath(current.quiz, el.dataset.path, id);
      changed();
    }
  });

  function showCategory(ci, q = null) {
    activeCat = ci;
    openQ = q;
    history.replaceState(null, "", draftHref(current.id, ci));
    renderEditor();
  }

  // --- undo -------------------------------------------------------------------------
  // Moving, copying, adding and deleting can be undone, back to 20 steps, while the draft is
  // open. Typing is left to the browser's own undo in each field.

  let undoStack = []; // [{ quiz, cat, label }], the state before each change

  function remember(label) {
    undoStack.push({ quiz: structuredClone(current.quiz), cat: activeCat, label });
    if (undoStack.length > 20) undoStack.shift();
  }

  function undo() {
    const step = undoStack.pop();
    if (!step) return;
    current.quiz = step.quiz;
    activeCat = step.cat;
    openQ = null;
    renderCategories();
    changed();
    announce(`Angret: ${step.label}`);
    focusFirst(`[data-action="cat-show"][data-index="${activeCat}"]`);
  }

  function announce(message) {
    const el = $(".builder-announce", editor);
    el.replaceChildren();
    if (!message) return;
    el.append(message);
    if (undoStack.length && !message.startsWith("Angret")) {
      el.append(" ", h("button", { type: "button", class: "tool", "data-action": "undo", text: "Angre" }));
    }
  }

  document.addEventListener("keydown", (e) => {
    if (views.editor.hidden || importDialog.open || boardDialog.open || !(e.ctrlKey || e.metaKey) || e.shiftKey || e.key.toLowerCase() !== "z") return;
    if (e.target.closest("input, textarea, [contenteditable]")) return; // the field's own undo
    if (!undoStack.length) return;
    e.preventDefault();
    undo();
  });

  // --- the buttons --------------------------------------------------------------------
  // Each action changes the form and says where the focus goes after the editor is drawn again,
  // so a keyboard user stays on what they moved. false: nothing changed.

  const hasText = (q) => [q.question, q.answer, q.youtube, q.audio, q.image, q.answer_image].some((v) => v.trim());
  const catName = (ci) => current.quiz.categories[ci].name.trim() || `Kategori ${ci + 1}`;
  const qName = (q) => (q.question.trim() ? `«${q.question.trim().slice(0, 40)}${q.question.trim().length > 40 ? "…" : ""}»` : "");

  function swap(list, i, j) {
    [list[i], list[j]] = [list[j], list[i]];
  }

  // The first of these that is in the editor and can take the focus.
  function focusFirst(...selectors) {
    for (const selector of selectors) {
      const el = selector && $(selector, editor);
      if (el && !el.disabled && el.offsetParent !== null) {
        el.focus({ preventScroll: true });
        el.scrollIntoView({ block: "nearest" });
        return el;
      }
    }
    return null;
  }

  const qButton = (action, qi) => `[data-action="${action}"][data-index="${qi}"]`;

  const actions = {
    "cat-show": (i) => {
      showCategory(i);
      return { focus: [qButton("cat-show", i)], view: true };
    },
    "cat-add": () => {
      const cats = current.quiz.categories;
      if (cats.length >= MAX_CATEGORIES) return false;
      remember("ny kategori");
      cats.push(blankCategory());
      activeCat = cats.length - 1;
      openQ = null;
      return { focus: [`[data-path="categories.${activeCat}.name"]`], said: "La til en kategori." };
    },
    "cat-up": (i) => moveCategory(i, -1),
    "cat-down": (i) => moveCategory(i, 1),
    "cat-dup": (i) => {
      const cats = current.quiz.categories;
      if (cats.length >= MAX_CATEGORIES) return false;
      remember(`kopi av «${catName(i)}»`);
      const copy = structuredClone(cats[i]);
      copy.name = copy.name.trim() ? `${copy.name.trim()} (kopi)` : "";
      cats.splice(i + 1, 0, copy);
      activeCat = i + 1;
      openQ = null;
      return { focus: [`[data-path="categories.${i + 1}.name"]`], said: `Laget en kopi av «${catName(i)}».` };
    },
    "cat-delete": (i) => {
      const cat = current.quiz.categories[i];
      const name = catName(i);
      if ((cat.name.trim() || cat.questions.some(hasText))
          && !confirm(`Slette kategorien «${name}» med alle spørsmålene?`)) return false;
      remember(`slettet «${name}»`);
      current.quiz.categories.splice(i, 1);
      activeCat = Math.min(i, current.quiz.categories.length - 1);
      openQ = null;
      return { focus: [`[data-action="cat-show"][data-index="${activeCat}"]`, '[data-action="cat-add"]'],
        said: `Slettet kategorien «${name}».` };
    },
    "q-open": (i) => {
      openQ = openQ === i ? null : i;
      return { focus: [`${qButton("q-open", i)}.builder-q-row`], view: true };
    },
    "q-add": (_, ci) => {
      const questions = current.quiz.categories[ci].questions;
      if (questions.length >= MAX_QUESTIONS) return false;
      remember("nytt spørsmål");
      const last = Number(questions.at(-1)?.value);
      questions.push(blankQuestion(Number.isInteger(last) && last > 0 ? last + 100 : 100));
      openQ = questions.length - 1;
      return { focus: [`[data-path="categories.${ci}.questions.${openQ}.question"]`] };
    },
    "q-up": (i, ci) => moveQuestion(i, ci, -1),
    "q-down": (i, ci) => moveQuestion(i, ci, 1),
    "q-dup": (i, ci) => {
      const questions = current.quiz.categories[ci].questions;
      if (questions.length >= MAX_QUESTIONS) return false;
      remember("kopi av spørsmål");
      questions.splice(i + 1, 0, structuredClone(questions[i]));
      openQ = i + 1;
      return { focus: [`${qButton("q-open", i + 1)}.builder-q-row`], said: "Laget en kopi av spørsmålet under det." };
    },
    "q-delete": (i, ci) => {
      const questions = current.quiz.categories[ci].questions;
      if (hasText(questions[i]) && !confirm("Slette spørsmålet?")) return false;
      const name = qName(questions[i]);
      remember(`slettet spørsmål ${name}`.trim());
      questions.splice(i, 1);
      openQ = null;
      const next = Math.min(i, questions.length - 1);
      return { focus: [`${qButton("q-open", next)}.builder-q-row`, '[data-action="q-add"]'],
        said: `Slettet spørsmålet ${name}`.trim() + "." };
    },
    undo: () => {
      undo();
      return false;
    },
    import: () => {
      openImport();
      return false;
    },
    preview: () => {
      openBoard();
      return false;
    },
  };

  function moveCategory(i, step) {
    const cats = current.quiz.categories;
    const j = i + step;
    if (j < 0 || j >= cats.length) return false;
    remember(`flyttet «${catName(i)}»`);
    swap(cats, i, j);
    activeCat = j;
    const [same, other] = step < 0 ? ["cat-up", "cat-down"] : ["cat-down", "cat-up"];
    return { focus: [`[data-action="${same}"]`, `[data-action="${other}"]`], said: `Flyttet «${catName(j)}» til plass ${j + 1}.` };
  }

  function moveQuestion(i, ci, step) {
    const questions = current.quiz.categories[ci].questions;
    const j = i + step;
    if (j < 0 || j >= questions.length) return false;
    remember("flyttet spørsmål");
    swap(questions, i, j);
    if (openQ === i) openQ = j; else if (openQ === j) openQ = i;
    const [same, other] = step < 0 ? ["q-up", "q-down"] : ["q-down", "q-up"];
    return { focus: [qButton(same, j), qButton(other, j)], said: `Flyttet spørsmålet til plass ${j + 1}.` };
  }

  root.addEventListener("click", (e) => {
    const button = e.target.closest("button[data-action]");
    if (!button) return;
    const action = button.dataset.action;
    if (action === "draft-delete") {
      const draft = drafts.find((d) => d.id === button.dataset.id);
      if (draft && confirm(`Slette utkastet «${draft.quiz.title.trim() || "Uten tittel"}»?`)) {
        dropDraft(draft.id);
        renderDrafts();
      }
      return;
    }
    if (action === "quiz-copy") {
      copyQuiz(button);
      return;
    }
    if (action === "test") {
      testClip(button.closest(".builder-question"));
      return;
    }
    if (action === "upload") {
      button.parentElement.querySelector(".builder-upload-input").click();
      return;
    }
    if (action === "reload-source") {
      if (confirm("Forkaste endringene i utkastet og hente kvissen slik den er lagret?")) {
        current.quiz = fromQuiz(source);
        current.rev = (current.rev || 0) + 1;
        resumedId = null;
        undoStack = [];
        saveNow();
        fillEditor();
      }
      return;
    }
    if (!actions[action] || !current) return;
    const category = button.closest("[data-ci]");
    const ci = category ? Number(category.dataset.ci) : activeCat;
    const result = actions[action](Number(button.dataset.index), ci);
    if (!result) return;
    if (result.view) {
      renderEditor();
    } else {
      history.replaceState(null, "", draftHref(current.id, activeCat));
      renderCategories();
      changed();
    }
    if (result.said !== undefined) announce(result.said);
    focusFirst(...result.focus);
  });

  $(".builder-new").addEventListener("click", () => {
    const draft = { id: newId(), origin: null, originTitle: null, updated: new Date().toISOString(), rev: 0,
      quiz: blankForm() };
    putDraft(draft);
    location.hash = draftHref(draft.id);
  });

  // ⋯ Mer closes like a menu: a tap outside it, Escape, or moving on with Tab.
  const more = $(".builder-more", editor);
  document.addEventListener("click", (e) => { if (!more.contains(e.target)) more.open = false; });
  more.addEventListener("focusout", (e) => { if (e.relatedTarget && !more.contains(e.relatedTarget)) more.open = false; });
  more.addEventListener("keydown", (e) => {
    if (e.key !== "Escape" || !more.open) return;
    more.open = false;
    more.querySelector("summary").focus();
  });

  $(".builder-back", editor).addEventListener("click", () => {
    flushDraft();
    if (location.pathname === root.dataset.homeUrl) location.hash = "";
    else location.href = root.dataset.homeUrl;
  });

  $(".builder-delete", editor).addEventListener("click", () => {
    if (!confirm("Slette utkastet? Det kan ikke angres.")) return;
    clearTimeout(saveTimer);
    saveTimer = null;
    dropDraft(current.id);
    location.href = root.dataset.homeUrl;
  });

  $(".builder-download", editor).addEventListener("click", () => {
    const quiz = toQuiz(current.quiz);
    const name = (quiz.slug || quiz.title.toLowerCase().replace(/[^a-z0-9æøå]+/g, "-").replace(/^-|-$/g, "")) || "kviss";
    const link = h("a", { href: URL.createObjectURL(new Blob([JSON.stringify(quiz, null, 2)], { type: "application/json" })),
      download: `${name}.json` });
    link.click();
    setTimeout(() => URL.revokeObjectURL(link.href), 1000);
    more.open = false;
  });

  // --- testing a clip ---------------------------------------------------------------
  // ▶ Test plays the clip as the question screen will: from Start, stopping at Slutt.
  // One clip at a time. YouTube plays in the same invisible player as in the game (the
  // embed shows the title), so a video the owner won't allow outside YouTube fails here
  // too, with the same message. Audio files come from /lag/lyd/, which serves any file in
  // the media folder: /media/ only serves the files of the game on the TV.

  // The same messages as on the question screen (app.js).
  const YOUTUBE_ERRORS = {
    2: "Ugyldig YouTube-ID.",
    5: "YouTube-videoen kan ikke spilles i nettleseren.",
    100: "YouTube-videoen finnes ikke eller er privat.",
    101: "Eieren tillater ikke at denne videoen spilles utenfor YouTube.",
    150: "Eieren tillater ikke at denne videoen spilles utenfor YouTube.",
  };

  let clip = null; // the clip playing: { question, button, status, start, end, stop(message) } and its player
  const mmss = (t) => `${Math.floor(t / 60)}:${String(Math.floor(t % 60)).padStart(2, "0")}`;

  function say(status, message) {
    status.textContent = message;
    status.hidden = !message;
  }

  function stopClip(message = "") {
    if (!clip) return;
    const stopped = clip;
    clip = null;
    clearInterval(stopped.timer);
    clearTimeout(stopped.startCheck);
    stopped.player.stop();
    stopped.button.textContent = "▶ Test";
    say(stopped.status, message);
  }

  function testClip(question) {
    const button = question.querySelector(".builder-test");
    const status = question.querySelector(".builder-preview");
    if (clip?.button === button) {
      stopClip();
      return;
    }
    stopClip();
    const q = getPath(current.quiz, question.dataset.loc);
    const start = seconds(q.start) ?? 0;
    const end = seconds(q.end);
    if (typeof start !== "number") return say(status, "Start må være sekunder (75) eller minutter og sekunder (1:15).");
    if (end !== null && typeof end !== "number") {
      return say(status, "Slutt må være sekunder (90) eller minutter og sekunder (1:30).");
    }
    if (end !== null && end <= start) return say(status, "Slutt må være etter start.");
    const id = youtubeId(q.youtube);
    if (q.source === "youtube" && !/^[\w-]{11}$/.test(id)) {
      return say(status, "Lim inn en YouTube-lenke eller en video-ID først.");
    }
    if (q.source === "audio" && !q.audio.trim()) return say(status, "Skriv filnavnet først.");

    const playing = { question, button, status, start, end };
    // Errors arrive later; only the clip that caused them may stop.
    const fail = (message) => { if (clip === playing) stopClip(message); };
    playing.player = q.source === "youtube" ? youtubeClip(id, start, fail) : audioClip(q.audio.trim(), start, fail);
    clip = playing;
    button.textContent = "■ Stopp";
    say(status, "Laster …");
    playing.timer = setInterval(() => {
      if (clip !== playing || !playing.player.playing()) return;
      const t = playing.player.time();
      if (end !== null && t >= end) {
        stopClip(`Ferdig: spilte ${mmss(start)}–${mmss(end)} (${mmss(end - start)}).`);
        return;
      }
      say(status, `▶ ${mmss(t)}${end !== null ? ` · stopper ved ${mmss(end)}` : " · spiller til slutten"}`);
    }, 200);
    // Browsers may block playback; say so instead of waiting silently.
    playing.startCheck = setTimeout(() => {
      if (clip === playing && !playing.player.playing()) stopClip("Starter ikke? Trykk ▶ Test igjen.");
    }, 6000);
    playing.player.play();
  }

  function audioClip(name, start, fail) {
    const url = root.dataset.audioUrl + name.split("/").map(encodeURIComponent).join("/");
    // #t= starts the first play at `start`, even before the file has loaded (iPhone).
    const el = new Audio(`${url}#t=${start}`);
    el.addEventListener("error", () => fail(`Fant ikke lydfilen «${name}» i media-mappen på serveren.`));
    el.addEventListener("ended", () => fail("Ferdig: spilte til slutten av lydfilen."));
    return {
      play: () => el.play().catch((e) => { if (e.name !== "AbortError") fail("Lyden startet ikke. Trykk ▶ Test igjen."); }),
      stop: () => el.pause(),
      time: () => el.currentTime,
      playing: () => !el.paused && el.currentTime > 0,
    };
  }

  // --- choosing a file that is on the server ----------------------------------------------
  // The audio and picture fields are comboboxes (WAI-ARIA 1.2 pattern, list autocomplete): typing filters the files
  // in the media folder (GET /lag/lyd and /lag/bilde), ↓/↑ and Enter or a tap picks one. The text in the field is
  // still the value, so a name can be typed by hand, and the page still works if the list can't be fetched.

  const MAX_OPTIONS = 50;
  // files: [{ name, size, modified, quizzes }] once fetched; request: the one on its way; fetched: when, for
  // refreshing the list at most once a minute.
  const media = {
    audio: { url: root.dataset.audioListUrl, files: null, request: null, fetched: 0, failed: false,
      label: "Lydfiler på serveren", loading: "Henter lydfiler …", none: "Ingen lydfiler på serveren ennå. Last opp en.",
      error: "Fant ikke lydfilene. Du kan fortsatt skrive filnavnet." },
    image: { url: root.dataset.imageListUrl, files: null, request: null, fetched: 0, failed: false,
      label: "Bilder på serveren", loading: "Henter bilder …", none: "Ingen bilder på serveren ennå. Last opp et.",
      error: "Fant ikke bildene. Du kan fortsatt skrive filnavnet." },
  };
  let typing = false; // whether the open list follows what is being typed
  const pickerId = (path, key) => `b-${path.replaceAll(".", "-")}-${key}`;

  function filePicker(kind, path, key, value, placeholder, attrs = {}) {
    const id = pickerId(path, key);
    return h("div", { class: "builder-combo" },
      h("input", { id, type: "text", role: "combobox", "aria-autocomplete": "list", "aria-expanded": "false",
        "aria-controls": `${id}-list`, autocomplete: "off", spellcheck: "false", "data-path": `${path}.${key}`,
        "data-kind": kind, placeholder, value, ...attrs }),
      h("ul", { id: `${id}-list`, class: "builder-combo-list", role: "listbox", "aria-label": media[kind].label,
        hidden: true }));
  }

  function fetchFiles(kind) {
    const list = media[kind];
    if (list.request || (list.files && Date.now() - list.fetched < 60_000)) return;
    list.request = fetch(list.url, { credentials: "same-origin" })
      .then((resp) => (resp.ok ? resp.json() : Promise.reject(new Error(`HTTP ${resp.status}`))))
      .then((files) => {
        list.files = files;
        list.failed = false;
        list.fetched = Date.now();
      }, () => { list.failed = !list.files; })
      .finally(() => {
        list.request = null;
        const input = document.activeElement;
        if (isCombo(input) && input.dataset.kind === kind && input.getAttribute("aria-expanded") === "true") {
          renderOptions(input);
        }
      });
  }

  // A file just uploaded is in the list at once.
  function addFile(kind, name, size) {
    const { files } = media[kind];
    if (!files || files.some((f) => f.name === name)) return;
    files.push({ name, size, modified: new Date().toISOString(), quizzes: [] });
    files.sort((a, b) => a.name.localeCompare(b.name, "nb"));
  }

  // Lower case without accents, and æ ø å as ae o a, so "ost" finds "Øst". Also where each character
  // of the result came from, to mark the match in the original name.
  function folded(value) {
    let out = "";
    const from = [];
    [...value].forEach((ch, i) => {
      const plain = ({ æ: "ae", ø: "o", Æ: "ae", Ø: "o" })[ch]
        ?? ch.normalize("NFD").replace(/\p{M}/gu, "").toLowerCase();
      for (const c of plain) {
        out += c;
        from.push(i);
      }
    });
    return { text: out, from, chars: [...value] };
  }

  function matches(files, query) {
    const q = folded(query.trim()).text;
    const found = [];
    for (const file of files) {
      const name = folded(file.name);
      const at = q ? name.text.indexOf(q) : 0;
      if (at < 0) continue;
      const base = name.text.lastIndexOf("/") + 1;
      // A match at the start of the file name (or folder) first, then by name.
      const rank = !q || at === base || at === 0 ? 0 : 1;
      const end = q ? name.from[at + q.length - 1] + 1 : 0;
      found.push({ file, rank, start: q ? name.from[at] : 0, end, chars: name.chars });
    }
    return found.sort((a, b) => a.rank - b.rank || a.file.name.localeCompare(b.file.name, "nb"));
  }

  function renderOptions(input) {
    const list = document.getElementById(input.getAttribute("aria-controls"));
    const note = (text) => h("li", { class: "builder-combo-note", role: "presentation", text });
    input.removeAttribute("aria-activedescendant");
    const kind = media[input.dataset.kind];
    if (!kind.files) {
      list.replaceChildren(note(kind.failed ? kind.error : kind.loading));
      return;
    }
    // A file chosen before doesn't filter: opening the list again shows what else there is.
    const chosen = !typing && kind.files.some((f) => f.name === input.value.trim());
    const found = matches(kind.files, chosen ? "" : input.value);
    const shown = found.slice(0, MAX_OPTIONS);
    list.replaceChildren(...shown.map(({ file, start, end, chars }, i) => {
      const name = h("span", { class: "builder-combo-name" }, chars.slice(0, start).join(""),
        end > start ? h("mark", { text: chars.slice(start, end).join("") }) : null, chars.slice(end).join(""));
      const meta = [file.size ? megabytes(file.size) : null, file.quizzes.length ? `brukes i ${file.quizzes.map((t) => `«${t}»`).join(", ")}` : null];
      return h("li", { id: `${list.id}-${i}`, role: "option", class: "builder-combo-option", "aria-selected": "false",
        "data-name": file.name },
        kind === media.image ? h("img", { class: "builder-combo-thumb", src: pictureUrl(file.name), alt: "", loading: "lazy" }) : null,
        h("span", { class: "builder-combo-text" }, name, h("span", { class: "muted", text: meta.filter(Boolean).join(" · ") })));
    }));
    if (!found.length) {
      list.append(note(kind.files.length ? "Ingen treff. Du kan skrive filnavnet selv, eller laste opp filen." : kind.none));
    } else if (found.length > shown.length) {
      list.append(note(`Viser ${shown.length} av ${found.length}. Skriv mer for å finne resten.`));
    }
  }

  function openOptions(input) {
    const list = document.getElementById(input.getAttribute("aria-controls"));
    fetchFiles(input.dataset.kind);
    renderOptions(input);
    list.hidden = false;
    input.setAttribute("aria-expanded", "true");
  }

  function closeOptions(input) {
    const list = document.getElementById(input.getAttribute("aria-controls"));
    if (!list) return;
    list.hidden = true;
    input.setAttribute("aria-expanded", "false");
    input.removeAttribute("aria-activedescendant");
  }

  function activeOption(input) {
    const id = input.getAttribute("aria-activedescendant");
    return id ? document.getElementById(id) : null;
  }

  function moveActive(input, step) {
    const options = [...document.getElementById(input.getAttribute("aria-controls"))
      .querySelectorAll('[role="option"]')];
    if (!options.length) return;
    const at = options.indexOf(activeOption(input));
    const next = options[at < 0 ? (step > 0 ? 0 : options.length - 1) : (at + step + options.length) % options.length];
    options.forEach((o) => o.setAttribute("aria-selected", String(o === next)));
    input.setAttribute("aria-activedescendant", next.id);
    next.scrollIntoView({ block: "nearest" });
  }

  function chooseFile(input, name) {
    closeOptions(input);
    if (input.value === name) return;
    const question = input.closest(".builder-question");
    if (clip?.question === question) stopClip();
    input.value = name;
    input.dispatchEvent(new Event("input", { bubbles: true })); // saved like typing
  }

  const isCombo = (el) => el?.getAttribute?.("role") === "combobox";

  editor.addEventListener("focusin", (e) => { if (isCombo(e.target)) { typing = false; openOptions(e.target); } });
  editor.addEventListener("focusout", (e) => {
    if (isCombo(e.target) && !e.target.parentElement.contains(e.relatedTarget)) closeOptions(e.target);
  });
  // Only typing filters: chooseFile's own input event (isTrusted false) leaves the list closed.
  editor.addEventListener("input", (e) => { if (isCombo(e.target) && e.isTrusted) { typing = true; openOptions(e.target); } });
  editor.addEventListener("keydown", (e) => {
    const input = e.target;
    if (!isCombo(input)) return;
    const open = input.getAttribute("aria-expanded") === "true";
    if (e.key === "ArrowDown" || e.key === "ArrowUp") {
      e.preventDefault();
      if (!open) openOptions(input);
      moveActive(input, e.key === "ArrowDown" ? 1 : -1);
    } else if (e.key === "Enter" && open) {
      e.preventDefault(); // never submits the quiz from here
      const option = activeOption(input);
      if (option) chooseFile(input, option.dataset.name); else closeOptions(input);
    } else if (e.key === "Escape" && open) {
      e.preventDefault();
      closeOptions(input);
    }
  });
  // mousedown would take the focus from the field and close the list before the click.
  editor.addEventListener("mousedown", (e) => {
    if (e.target.closest(".builder-combo-list")) e.preventDefault();
  });
  editor.addEventListener("click", (e) => {
    const option = e.target.closest(".builder-combo-option");
    if (option) chooseFile(option.closest(".builder-combo").querySelector("input"), option.dataset.name);
  });

  // --- uploading an audio file -----------------------------------------------------------
  // 📁 Last opp lydfil sends the file to POST /lag/lyd, which checks what it really is, stores it in the media
  // folder and answers with the file name; that name is put in the question's audio field. XHR rather than
  // fetch, for the progress: a song is several MB, and phones upload slowly.

  editor.addEventListener("change", (e) => {
    const input = e.target;
    if (!input.classList.contains("builder-upload-input") || !input.files.length) return;
    const file = input.files[0];
    input.value = ""; // choosing the same file again fires change again
    uploadAudio(input.closest(".builder-question"), file);
  });

  const megabytes = (bytes) => (bytes < 1024 * 1024 ? `${Math.max(1, Math.round(bytes / 1024))} kB`
    : `${(bytes / 1024 / 1024).toFixed(1).replace(".", ",")} MB`);

  function uploadAudio(question, file) {
    const status = question.querySelector(".builder-upload-status");
    const button = question.querySelector('[data-action="upload"]');
    if (file.size > MAX_AUDIO_MB * 1024 * 1024) {
      return say(status, `«${file.name}» er ${megabytes(file.size)}. Maks er ${MAX_AUDIO_MB} MB.`);
    }
    // The question may be moved, or the editor closed, before the upload is done: keep its form object.
    const draft = current;
    const q = getPath(draft.quiz, question.dataset.loc);
    const body = new FormData();
    body.append("file", file);
    const xhr = new XMLHttpRequest();
    xhr.open("POST", root.dataset.uploadUrl);
    xhr.responseType = "json";
    xhr.upload.addEventListener("progress", (e) => {
      if (e.lengthComputable) say(status, `Laster opp «${file.name}» … ${Math.round((e.loaded / e.total) * 100)} %`);
    });
    const done = (message) => {
      button.disabled = false;
      say(status, message);
    };
    xhr.addEventListener("error", () => done("Fikk ikke kontakt med serveren. Prøv igjen."));
    xhr.addEventListener("load", () => {
      const reply = xhr.response;
      if (xhr.status !== 200 && xhr.status !== 201) {
        return done(reply?.error || `Opplastingen feilet (HTTP ${xhr.status}).`);
      }
      q.source = "audio";
      q.audio = reply.file;
      addFile("audio", reply.file, file.size);
      draft.rev = (draft.rev || 0) + 1;
      if (draft === current) {
        const field = question.isConnected && question.querySelector(".builder-field-audio input");
        if (field) {
          field.value = reply.file;
          field.classList.remove("invalid");
          field.removeAttribute("aria-invalid");
          refreshSummaries(field);
        }
        saveSoon();
      } else {
        draft.updated = new Date().toISOString();
        putDraft(draft);
      }
      done(reply.reused
        ? `«${reply.file}» fantes allerede på serveren, og brukes. Trykk ▶ Test for å høre den.`
        : `Lastet opp som «${reply.file}» (${reply.format}, ${megabytes(file.size)}). Trykk ▶ Test for å høre den.`);
    });
    if (clip?.question === question) stopClip();
    button.disabled = true;
    say(status, `Laster opp «${file.name}» …`);
    xhr.send(body);
  }

  // --- pictures ------------------------------------------------------------------------------
  // A question (and the final) can show a picture with the question and another with the answer. Each field is the
  // file's name in the media folder, typed or picked from the pictures already there (see
  // filePicker), or set by 📁 Last opp bilde, which sends the file to POST /lag/bilde. The server turns it the
  // right way up, scales it down and stores it without the camera's metadata (images.py).

  const hasPicture = (q) => Boolean(q.image?.trim() || q.answer_image?.trim());
  const pictureUrl = (name) => root.dataset.imageUrl + name.split("/").map(encodeURIComponent).join("/");
  // place: what the fields are for, in the hint ("finale" says they're never shown on the phones).
  function pictureFields(path, part, place = "") {
    const field = (key, label) => {
      const id = pickerId(path, key);
      const box = h("div", { class: "builder-picture" },
        h("label", { class: "builder-field", for: id }, h("span", { text: label })),
        filePicker("image", path, key, part[key] || "", "Søk, eller last opp", { class: "builder-picture-name" }),
        h("img", { class: "builder-picture-preview", alt: "", hidden: true }),
        h("div", { class: "builder-row" },
          h("button", { type: "button", class: "tool", "data-action": "picture-upload", text: "📁 Last opp bilde" }),
          h("button", { type: "button", class: "tool", "data-action": "picture-clear", text: "Fjern" }),
          h("input", { type: "file", class: "builder-picture-input", hidden: true,
            accept: "image/jpeg,image/png,image/webp,image/gif,.jpg,.jpeg,.png,.webp,.gif" })),
        h("p", { class: "muted builder-picture-status", "aria-live": "polite", hidden: true }));
      showPicture(box);
      return box;
    };
    return [
      h("div", { class: "builder-picture-pair" },
        field("image", "Bilde med spørsmålet"),
        field("answer_image", "Bilde med svaret")),
      h("p", { class: "muted", text: `JPEG, PNG, WebP eller GIF, maks ${MAX_IMAGE_MB} MB. Bildet med svaret erstatter `
        + "bildet med spørsmålet når svaret vises. Bilder lagres snudd riktig vei, mindre og uten GPS-posisjon og "
        + "annen informasjon fra kameraet."
        + (place === "finale" ? " I finalen vises bildene bare på TV-en, ikke på telefonene." : "") }),
    ];
  }

  function showPicture(box) {
    const name = box.querySelector(".builder-picture-name").value.trim();
    const img = box.querySelector(".builder-picture-preview");
    const clear = box.querySelector('[data-action="picture-clear"]');
    clear.disabled = !name;
    if (!name || !IMAGE_TYPES.some((ext) => name.toLowerCase().endsWith(ext))) {
      img.hidden = true;
      img.removeAttribute("src");
      return;
    }
    img.onerror = () => { img.hidden = true; };
    img.onload = () => { img.hidden = false; };
    if (img.getAttribute("src") !== pictureUrl(name)) img.src = pictureUrl(name);
  }

  function setPicture(box, name) {
    const input = box.querySelector(".builder-picture-name");
    input.value = name;
    input.dispatchEvent(new Event("input", { bubbles: true })); // saved like typing
    showPicture(box);
  }

  // A name picked from the list, or typed and left: show it.
  editor.addEventListener("change", (e) => {
    if (e.target.matches(".builder-picture-name")) showPicture(e.target.closest(".builder-picture"));
  });
  editor.addEventListener("input", (e) => {
    const box = e.target.closest?.(".builder-picture");
    // Picked from the list, or typed in full: show it at once.
    if (box && e.target.matches(".builder-picture-name") && media.image.files?.some((f) => f.name === e.target.value.trim())) {
      showPicture(box);
    }
  });
  editor.addEventListener("click", (e) => {
    const button = e.target.closest("button[data-action]");
    const box = button?.closest(".builder-picture");
    if (!box) return;
    if (button.dataset.action === "picture-upload") box.querySelector(".builder-picture-input").click();
    if (button.dataset.action === "picture-clear") {
      setPicture(box, "");
      say(box.querySelector(".builder-picture-status"), "");
      box.querySelector(".builder-picture-name").focus();
    }
  });
  editor.addEventListener("change", (e) => {
    const input = e.target;
    if (!input.classList.contains("builder-picture-input") || !input.files.length) return;
    const file = input.files[0];
    input.value = ""; // choosing the same file again fires change again
    uploadPicture(input.closest(".builder-picture"), file);
  });

  function uploadPicture(box, file) {
    const status = box.querySelector(".builder-picture-status");
    const button = box.querySelector('[data-action="picture-upload"]');
    if (file.size > MAX_IMAGE_MB * 1024 * 1024) {
      return say(status, `«${file.name}» er ${megabytes(file.size)}. Maks er ${MAX_IMAGE_MB} MB.`);
    }
    // The question may be moved, or the editor closed, before the upload is done: keep the object it belongs to.
    const draft = current;
    const path = box.querySelector(".builder-picture-name").dataset.path.split(".");
    const key = path.pop();
    const part = getPath(draft.quiz, path.join("."));
    const body = new FormData();
    body.append("file", file);
    const xhr = new XMLHttpRequest();
    xhr.open("POST", root.dataset.imageUploadUrl);
    xhr.responseType = "json";
    xhr.upload.addEventListener("progress", (e) => {
      if (e.lengthComputable) say(status, `Laster opp «${file.name}» … ${Math.round((e.loaded / e.total) * 100)} %`);
    });
    const done = (message) => {
      button.disabled = false;
      say(status, message);
    };
    xhr.addEventListener("error", () => done("Fikk ikke kontakt med serveren. Prøv igjen."));
    xhr.addEventListener("load", () => {
      const reply = xhr.response;
      if (xhr.status !== 200 && xhr.status !== 201) {
        return done(reply?.error || `Opplastingen feilet (HTTP ${xhr.status}).`);
      }
      addFile("image", reply.file, 0); // the server scales it down: its size is not known here
      if (draft === current && box.isConnected) {
        setPicture(box, reply.file);
      } else {
        part[key] = reply.file;
        draft.rev = (draft.rev || 0) + 1;
        draft.updated = new Date().toISOString();
        if (draft === current) saveSoon(); else putDraft(draft);
      }
      done(reply.reused ? `«${reply.file}» fantes allerede på serveren, og brukes.`
        : `Lastet opp som «${reply.file}» (${reply.format}).`);
    });
    button.disabled = true;
    say(status, `Laster opp «${file.name}» …`);
    xhr.send(body);
  }

  // One hidden YouTube player for the page, made the first time a YouTube clip is tested.
  let youtubePlayer = null;

  function loadYouTube() {
    youtubePlayer ??= new Promise((resolve, reject) => {
      const create = () => {
        const holder = h("div", { class: "music-yt", "aria-hidden": "true" }, h("div"));
        document.body.append(holder);
        const player = new YT.Player(holder.firstElementChild, {
          host: "https://www.youtube-nocookie.com",
          width: 200,
          height: 200,
          playerVars: { controls: 0, disablekb: 1, fs: 0, rel: 0, playsinline: 1, iv_load_policy: 3, origin: location.origin },
          events: {
            onReady: () => resolve(player),
            onError: (e) => clip?.player.fail?.(YOUTUBE_ERRORS[e.data] || `YouTube-feil ${e.data}.`),
          },
        });
      };
      if (window.YT?.Player) {
        create();
        return;
      }
      const previous = window.onYouTubeIframeAPIReady;
      window.onYouTubeIframeAPIReady = () => { if (previous) previous(); create(); };
      const script = h("script", { src: "https://www.youtube.com/iframe_api" });
      script.onerror = () => {
        youtubePlayer = null; // try again next time
        reject(new Error("no YouTube"));
      };
      document.head.append(script);
    });
    return youtubePlayer;
  }

  function youtubeClip(id, start, fail) {
    let player = null;
    let stopped = false;
    const state = () => player?.getPlayerState?.() ?? -1;
    return {
      fail,
      play: () => loadYouTube().then((p) => {
        if (stopped) return;
        player = p;
        p.loadVideoById({ videoId: id, startSeconds: start });
      }, () => fail("Fikk ikke kontakt med YouTube.")),
      stop: () => {
        stopped = true;
        player?.stopVideo();
      },
      time: () => player?.getCurrentTime() || 0,
      playing: () => {
        if (state() === YT.PlayerState.ENDED) fail("Ferdig: spilte til slutten av videoen.");
        return state() === YT.PlayerState.PLAYING;
      },
    };
  }

  // --- copying from another quiz -------------------------------------------------------
  // "Hent fra annen kviss" lists the stored quizzes (GET /api/quizzes); picking one loads it
  // (GET /api/quizzes/<slug>) and shows its categories and questions. A whole category, or the
  // questions ticked, are copied into the draft: copies, so later edits in either quiz don't
  // touch the other. Audio is copied as the file name and clip, not the file. The limits are
  // checked first, and the copy can be undone like any other change.

  const importDialog = $("#builder-import");
  const importEl = (selector) => $(selector, importDialog);
  let library = null; // [{ slug, title, categories, questions, ... }] of the stored quizzes
  let importFrom = null; // { slug, title, form } of the quiz being looked at
  let picked = new Map(); // "ci.qi" -> the points to give the copy (text, as typed)

  const quizzesUrl = root.dataset.quizzesUrl;
  const sameText = (q) => `${q.question.trim().toLowerCase()}\n${q.answer.trim().toLowerCase()}`;

  function openImport() {
    importFrom = null;
    picked = new Map();
    importEl(".builder-import-search").value = "";
    showImportPick();
    importDialog.showModal();
    importEl(".builder-import-search").focus();
    importEl(".builder-import-note").textContent = "Henter lagrede kviss …";
    fetch(quizzesUrl, { credentials: "same-origin" })
      .then((resp) => (resp.ok ? resp.json() : Promise.reject(new Error(`HTTP ${resp.status}`))))
      .then((list) => {
        library = list;
        renderLibrary();
      }, () => {
        importEl(".builder-import-note").textContent = "Fikk ikke hentet de lagrede kvissene. Prøv igjen.";
      });
  }

  function showImportPick() {
    importEl(".builder-import-pick").hidden = false;
    importEl(".builder-import-browse").hidden = true;
    importEl(".builder-import-foot").hidden = true;
  }

  function renderLibrary() {
    const query = folded(importEl(".builder-import-search").value.trim()).text;
    const shown = (library || []).filter((q) => !query || folded(q.title).text.includes(query));
    importEl(".builder-import-note").textContent = !library ? "" : !library.length ? "Ingen kviss er lagret ennå."
      : !shown.length ? "Ingen treff." : "";
    importEl(".builder-import-quizzes").replaceChildren(...shown.map((q) => h("li", {},
      h("button", { type: "button", class: "quiz-pick", "data-import": "quiz", "data-slug": q.slug },
        h("strong", { text: q.title }),
        h("span", { class: "muted", text: [count(q.categories, "kategori", "kategorier"), count(q.questions, "spørsmål", "spørsmål"),
          q.music ? `${q.music} med musikk` : null, current?.origin === q.slug ? "denne kvissen, slik den er lagret" : null]
          .filter(Boolean).join(" · ") })))));
  }

  function loadImport(slug) {
    importEl(".builder-import-note").textContent = "Henter kvissen …";
    fetch(`${quizzesUrl}/${encodeURIComponent(slug)}`, { credentials: "same-origin" })
      .then((resp) => (resp.ok ? resp.json() : Promise.reject(new Error(`HTTP ${resp.status}`))))
      .then((quiz) => {
        importFrom = { slug, title: quiz.title, form: fromQuiz(quiz) };
        picked = new Map();
        importEl(".builder-import-note").textContent = "";
        importEl(".builder-import-pick").hidden = true;
        importEl(".builder-import-browse").hidden = false;
        importEl(".builder-import-foot").hidden = false;
        importEl(".builder-import-title").textContent = quiz.title;
        importEl(".builder-import-filter").value = "";
        renderTargets(); // before renderImport, which checks what fits there
        renderImport();
        importEl('[data-import="back"]').focus();
      }, () => {
        importEl(".builder-import-note").textContent = "Fikk ikke hentet kvissen. Prøv igjen.";
      });
  }

  // Questions already in the draft, by their text, so copies of them can be pointed out.
  function inDraft() {
    const found = new Map();
    current.quiz.categories.forEach((cat, ci) => cat.questions.forEach((q) => {
      if (q.question.trim()) found.set(sameText(q), cat.name.trim() || `Kategori ${ci + 1}`);
    }));
    return found;
  }

  function renderImport() {
    const query = folded(importEl(".builder-import-filter").value.trim()).text;
    const have = inDraft();
    const full = current.quiz.categories.length >= MAX_CATEGORIES;
    let shown = 0;
    const sections = importFrom.form.categories.map((cat, ci) => {
      const items = cat.questions.map((q, qi) => {
        const text = folded(`${q.question} ${q.answer}`).text;
        if (query && !text.includes(query) && !folded(cat.name).text.includes(query)) return null;
        shown++;
        const key = `${ci}.${qi}`;
        const id = `b-import-${ci}-${qi}`;
        const dup = have.get(sameText(q));
        const chosen = picked.has(key);
        return h("li", { class: `builder-import-q${chosen ? " chosen" : ""}` },
          h("input", { type: "checkbox", id, "data-key": key, checked: chosen }),
          h("label", { for: id, class: "builder-import-text" },
            h("span", { class: "builder-q-points", text: q.value }),
            h("span", {}, q.question, q.source ? h("span", { class: "builder-q-music", text: " ♪" }) : null),
            h("span", { class: "muted builder-import-answer", text: `Svar: ${q.answer}` }),
            dup ? h("span", { class: "builder-import-dup", text: `Finnes allerede i «${dup}»` }) : null),
          chosen ? h("label", { class: "builder-import-points" }, h("span", { class: "muted", text: "Poeng" }),
            h("input", { type: "number", min: 1, step: 1, inputmode: "numeric", "data-points": key,
              value: picked.get(key), "aria-label": `Poeng for kopien av «${q.question}»` })) : null);
      }).filter(Boolean);
      if (!items.length) return null;
      return h("section", { class: "builder-import-cat" },
        h("div", { class: "builder-row" },
          h("h4", { text: cat.name || `Kategori ${ci + 1}` }),
          h("button", { type: "button", class: "tool", "data-import": "add-category", "data-ci": ci, disabled: full,
            title: full ? `Kvissen har allerede ${MAX_CATEGORIES} kategorier.` : null,
            text: `Legg til hele kategorien (${count(cat.questions.length, "spørsmål", "spørsmål")})` })),
        h("ul", { class: "builder-import-list" }, ...items));
    }).filter(Boolean);
    importEl(".builder-import-cats").replaceChildren(...sections);
    importEl(".builder-import-count").textContent = query ? `${count(shown, "treff", "treff")}` : "";
    renderImportLimit();
  }

  function renderTargets() {
    const cats = current.quiz.categories;
    importEl(".builder-import-target").replaceChildren(...choice("builder-import-target", [
      ...cats.map((cat, ci) => ({ value: ci,
        text: `${cat.name.trim() || `Kategori ${ci + 1}`} (${cat.questions.length}/${MAX_QUESTIONS})` })),
      { value: "new", text: "＋ Ny kategori", disabled: cats.length >= MAX_CATEGORIES },
    ], cats.length ? activeCat : "new"));
    importEl(".builder-import-target :checked")?.parentElement.scrollIntoView({ block: "nearest", inline: "center" });
  }

  const importTarget = () => importEl(".builder-import-target :checked").value;

  // Whether the ticked questions fit where they are going; the button says why not.
  function renderImportLimit() {
    const button = importEl('[data-import="add-selected"]');
    const target = importTarget();
    const n = picked.size;
    const room = target === "new" ? MAX_QUESTIONS : MAX_QUESTIONS - (current.quiz.categories[Number(target)]?.questions.length ?? 0);
    const badPoints = [...picked.values()].some((v) => !positive(v));
    let why = "";
    if (target === "new" && current.quiz.categories.length >= MAX_CATEGORIES) why = `Kvissen har allerede ${MAX_CATEGORIES} kategorier.`;
    else if (n > room) {
      why = room ? `Kategorien har plass til ${count(room, "spørsmål", "spørsmål")} til (maks ${MAX_QUESTIONS}).`
        : `Kategorien er full (maks ${MAX_QUESTIONS} spørsmål).`;
    } else if (badPoints) why = "Poeng må være et helt tall over 0.";
    button.textContent = n ? `Legg til ${count(n, "spørsmål", "spørsmål")}` : "Velg spørsmål å legge til";
    button.disabled = !n || Boolean(why);
    importEl(".builder-import-limit").textContent = why;
  }

  // The copied questions are marked for a moment, so it's clear where they went.
  function markFresh(from, to) {
    for (let qi = from; qi < to; qi++) $(`.builder-question[data-qi="${qi}"]`, editor)?.classList.add("fresh");
  }

  function noteImport(what) {
    current.imports = [...(current.imports || []), { slug: importFrom.slug, title: importFrom.title, what,
      at: new Date().toISOString() }].slice(-50); // only in the draft: the quiz schema has no place for it
  }

  function finishImport(said, focus) {
    importDialog.close();
    history.replaceState(null, "", draftHref(current.id, activeCat));
    renderCategories();
    changed();
    announce(said);
    focusFirst(...focus);
  }

  function addCategory(ci) {
    if (current.quiz.categories.length >= MAX_CATEGORIES) return;
    const cat = structuredClone(importFrom.form.categories[ci]);
    remember(`kategori fra «${importFrom.title}»`);
    current.quiz.categories.push(cat);
    activeCat = current.quiz.categories.length - 1;
    openQ = null;
    noteImport(cat.name);
    finishImport(`La til kategorien «${cat.name || "uten navn"}» fra «${importFrom.title}».`,
      [`[data-action="cat-show"][data-index="${activeCat}"]`]);
    markFresh(0, cat.questions.length);
  }

  function addSelected() {
    const target = importTarget();
    const keys = [...picked.keys()].sort((a, b) => {
      const [ac, aq] = a.split(".").map(Number);
      const [bc, bq] = b.split(".").map(Number);
      return ac - bc || aq - bq;
    });
    const copies = keys.map((key) => {
      const [ci, qi] = key.split(".").map(Number);
      return { ...structuredClone(importFrom.form.categories[ci].questions[qi]), value: picked.get(key).trim() };
    });
    const sources = new Set(keys.map((k) => k.split(".")[0]));
    remember(`${count(copies.length, "spørsmål", "spørsmål")} fra «${importFrom.title}»`);
    let cat;
    if (target === "new") {
      // Named after where they came from, when that was one category.
      const name = sources.size === 1 ? importFrom.form.categories[Number([...sources][0])].name : "";
      cat = { name, questions: [] };
      current.quiz.categories.push(cat);
      activeCat = current.quiz.categories.length - 1;
    } else {
      activeCat = Number(target);
      cat = current.quiz.categories[activeCat];
    }
    const from = cat.questions.length;
    cat.questions.push(...copies);
    openQ = null;
    noteImport(`${copies.length} spørsmål`);
    finishImport(`La til ${count(copies.length, "spørsmål", "spørsmål")} fra «${importFrom.title}» i `
      + `«${cat.name.trim() || `Kategori ${activeCat + 1}`}».`, [`.builder-q-row[data-index="${from}"]`]);
    markFresh(from, cat.questions.length);
  }

  importDialog.addEventListener("click", (e) => {
    if (e.target === importDialog) { // the backdrop
      importDialog.close();
      return;
    }
    const button = e.target.closest("[data-import]");
    if (!button) return;
    const what = button.dataset.import;
    if (what === "close") importDialog.close();
    else if (what === "back") {
      showImportPick();
      renderLibrary();
      importEl(".builder-import-search").focus();
    } else if (what === "quiz") loadImport(button.dataset.slug);
    else if (what === "add-category") addCategory(Number(button.dataset.ci));
    else if (what === "add-selected") addSelected();
  });

  importDialog.addEventListener("input", (e) => {
    const el = e.target;
    if (el.matches(".builder-import-search")) renderLibrary();
    else if (el.matches(".builder-import-filter")) renderImport();
    else if (el.dataset.points) {
      picked.set(el.dataset.points, el.value);
      renderImportLimit();
    }
  });

  importDialog.addEventListener("change", (e) => {
    const el = e.target;
    if (el.name === "builder-import-target") renderImportLimit();
    else if (el.dataset.key) {
      const [ci, qi] = el.dataset.key.split(".").map(Number);
      if (el.checked) picked.set(el.dataset.key, importFrom.form.categories[ci].questions[qi].value);
      else picked.delete(el.dataset.key);
      renderImport();
      $(`[data-key="${el.dataset.key}"]`, importDialog)?.focus();
    }
  });

  importDialog.addEventListener("close", () => {
    // Back to the button that opened it, unless the import moved the focus to the copies.
    if (!editor.contains(document.activeElement) || document.activeElement === document.body) {
      focusFirst('[data-action="import"]');
    }
  });

  // --- the stored quizzes on the start page: search, and copies -----------------------------
  // ⧉ Kopi makes a new draft from a stored quiz, with no slug, so saving it makes a new quiz
  // (named from the title) instead of replacing the original.

  const librarySearch = $(".builder-library-search input");
  librarySearch?.addEventListener("input", () => {
    const query = folded(librarySearch.value.trim()).text;
    let shown = 0;
    root.querySelectorAll(".builder-library > li").forEach((li) => {
      li.hidden = Boolean(query) && !folded(li.dataset.search).text.includes(query);
      if (!li.hidden) shown++;
    });
    $(".builder-library-none").hidden = shown > 0;
  });

  function copyQuiz(button) {
    button.disabled = true;
    fetch(`${quizzesUrl}/${encodeURIComponent(button.dataset.slug)}`, { credentials: "same-origin" })
      .then((resp) => (resp.ok ? resp.json() : Promise.reject(new Error(`HTTP ${resp.status}`))))
      .then((quiz) => {
        const form = fromQuiz(quiz);
        form.slug = "";
        form.title = `${form.title} (kopi)`.slice(0, 100);
        const draft = { id: newId(), origin: null, originTitle: null, copyOf: quiz.title,
          updated: new Date().toISOString(), rev: 0, quiz: form };
        putDraft(draft);
        if (location.pathname === root.dataset.homeUrl) location.hash = draftHref(draft.id);
        else location.href = root.dataset.homeUrl + draftHref(draft.id);
      }, () => {
        button.disabled = false;
        alert("Fikk ikke hentet kvissen. Prøv igjen.");
      });
  }

  // --- the board, as the TV will show it -------------------------------------------------

  const boardDialog = $("#builder-board");

  function openBoard() {
    const cats = current.quiz.categories;
    const rows = Math.max(0, ...cats.map((c) => c.questions.length));
    const board = h("div", { class: "board builder-board", style: `--cols: ${cats.length || 1}; --rows: ${rows || 1}` });
    cats.forEach((cat) => board.append(h("div", { class: "cat", text: cat.name.trim() || "—" })));
    for (let r = 0; r < rows; r++) {
      cats.forEach((cat, ci) => {
        const q = cat.questions[r];
        board.append(q
          ? h("button", { type: "button", class: `cell${missing(q).length ? " builder-board-missing" : ""}`, "data-board": "cell",
            "data-ci": ci, "data-qi": r, "aria-label": `${cat.name.trim() || `Kategori ${ci + 1}`}, ${q.value.trim() || "uten poeng"}`
              + `${missing(q).length ? `, mangler ${listing(missing(q))}` : ""}`,
            text: q.value.trim() || "?" })
          : h("div", { class: "cell empty" }));
      });
    }
    $(".builder-board-frame", boardDialog).replaceChildren(board);
    const notes = [];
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
    $(".builder-board-notes", boardDialog).replaceChildren(...notes.map((text) => h("li", { text })));
    boardDialog.showModal();
    $('[data-board="close"]', boardDialog).focus();
  }

  boardDialog.addEventListener("click", (e) => {
    if (e.target === boardDialog) {
      boardDialog.close();
      return;
    }
    const button = e.target.closest("[data-board]");
    if (!button) return;
    boardDialog.close();
    if (button.dataset.board === "cell") {
      const qi = Number(button.dataset.qi);
      showCategory(Number(button.dataset.ci), qi);
      focusFirst(`.builder-q-row[data-index="${qi}"]`);
    } else {
      focusFirst('[data-action="preview"]');
    }
  });

  // --- problems ------------------------------------------------------------------------
  // From the check before saving, or from the server. Each is listed with where it is; the
  // field (or, for a closed question, its row, and for another category, its place in the list)
  // is outlined, and a tap on the problem opens and focuses the field.

  const problemsBox = $(".builder-problems", editor);

  function clearProblems() {
    problems = [];
    renderProblemList();
    unmark();
  }

  function unmark() {
    editor.querySelectorAll(".invalid").forEach((el) => {
      el.classList.remove("invalid");
      el.removeAttribute("aria-invalid");
    });
  }

  // ["categories", 0, "questions", 1, "answer"] -> the answer input; for a problem with a
  // whole question or category (e.g. "'end' must be after 'start'"), its box.
  function fieldFor(where) {
    for (let n = where.length; n > 0; n--) {
      const key = where.slice(0, n).join(".");
      const el = editor.querySelector(`[data-path="${key}"], [data-loc="${key}"]`);
      if (el) return el;
    }
    return null;
  }

  function markProblems() {
    unmark();
    for (const { location } of problems) {
      if (location[0] === "categories" && location[1] !== activeCat && location.length > 1) continue;
      const el = fieldFor(location);
      if (!el) continue;
      el.classList.add("invalid");
      el.setAttribute("aria-invalid", "true");
      el.closest("details")?.setAttribute("open", "");
    }
    renderProblemList();
  }

  function renderProblemList() {
    problemsBox.querySelector("ul").replaceChildren(...problems.map((problem) => {
      const place = problem.local ? placeOf(problem.location) : "";
      const link = h("a", { href: "#", class: "gold", text: place ? `${place}: ${problem.message}` : problem.message });
      link.addEventListener("click", (e) => {
        e.preventDefault();
        reveal(problem.location);
      });
      return h("li", {}, link);
    }));
    problemsBox.hidden = !problems.length;
    if (current) renderProgress();
  }

  // Open what holds the field (its category, its question, the settings), then focus it.
  function reveal(location) {
    const [kind, ci, , qi] = location;
    if (kind === "categories" && typeof ci === "number") {
      activeCat = ci;
      openQ = typeof qi === "number" ? qi : null;
      history.replaceState(null, "", draftHref(current.id, ci));
      renderEditor();
    }
    if (kind === "players") $(".builder-settings", editor).open = true;
    const el = fieldFor(location);
    if (!el) return;
    el.closest("details")?.setAttribute("open", "");
    el.scrollIntoView({ block: "center" });
    (el.matches("input, textarea") ? el : el.querySelector("input, textarea, button"))
      ?.focus({ preventScroll: true });
  }

  function showProblems(list) {
    problems = list.map((p) => ({ message: p.message, location: p.location || [], local: Boolean(p.local) }));
    renderNav();
    markProblems();
    problemsBox.scrollIntoView({ block: "nearest" });
    problemsBox.focus({ preventScroll: true });
  }

  $(".builder-problems-link", editor).addEventListener("click", () => {
    if (problems[0]) reveal(problems[0].location);
  });

  // --- saving to the server ---------------------------------------------------------

  // A save sends a snapshot of the draft: { id, rev, origin, quiz, form }. The page stays editable
  // while it is on its way, so when the server answers, the draft may have changed (rev is higher),
  // or the author may have gone to another draft. Only a draft still as it was sent is done; one
  // with later edits is kept, now pointing at the quiz it was saved as.

  const submit = editor.querySelector('button[type="submit"]');
  let saving = null; // the snapshot being saved

  const isOpen = (snapshot) => current?.id === snapshot.id;

  function storedDraft(id) {
    if (current?.id === id) return current;
    drafts = readStored() ?? drafts;
    return drafts.find((d) => d.id === id) ?? null;
  }

  async function upload(snapshot, overwrite) {
    if (isOpen(snapshot)) {
      clearProblems();
      setStatus("Lagrer …");
    }
    let resp;
    let body = null;
    try {
      resp = await fetch(root.dataset.saveUrl, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        credentials: "same-origin",
        body: JSON.stringify({ quiz: snapshot.quiz, replaces: snapshot.origin, overwrite }),
      });
      body = await resp.json().catch(() => null);
    } catch (_) {
      failed(snapshot, [{ message: "Fikk ikke kontakt med serveren. Utkastet er tatt vare på, så prøv igjen." }]);
      return;
    }
    if (resp.status === 409 && body?.conflict) {
      if (confirm(`Det finnes allerede en kviss med samme navn: «${body.conflict.title}». Vil du erstatte den?`)) {
        await upload(snapshot, true);
      } else {
        failed(snapshot, [{ message: "Ikke lagret. Gi kvissen en annen tittel for å beholde begge.", location: ["title"] }]);
      }
      return;
    }
    if (resp.status === 413) {
      failed(snapshot, [{ message: "Kvissen er for stor (maks 1 MB)." }]);
      return;
    }
    if (!resp.ok || !body) {
      failed(snapshot, body?.problems || [{ message: `Noe gikk galt (HTTP ${resp.status}). Utkastet er tatt vare på.` }]);
      return;
    }
    saved(snapshot, body);
  }

  function failed(snapshot, problems) {
    if (!isOpen(snapshot)) return; // the draft is kept; its problems show when it is saved again
    setStatus(current.updated ? `Utkast lagret ${when(current.updated)}` : "");
    showProblems(problems);
  }

  function saved(snapshot, body) {
    const draft = storedDraft(snapshot.id);
    if (draft && (draft.rev || 0) !== snapshot.rev) {
      // Edited while saving: keep those edits as a draft of the quiz that was just saved.
      draft.origin = body.slug;
      draft.originTitle = body.title;
      draft.quiz.slug = body.slug;
      if (isOpen(snapshot)) {
        saveNow();
        renderReplaces();
        setStatus("Lagret. Du har endringer etter lagringen, som ikke er lagret ennå.");
      } else {
        putDraft(draft);
        if (!views.start.hidden) renderDrafts();
      }
      return;
    }
    dropDraft(snapshot.id);
    if (!isOpen(snapshot)) {
      if (!views.start.hidden) renderDrafts();
      return;
    }
    clearTimeout(saveTimer);
    saveTimer = null;
    current = null;
    const form = snapshot.form;
    const questions = form.categories.reduce((n, c) => n + c.questions.length, 0);
    $(".builder-saved-title").textContent = body.title;
    $(".builder-saved-what").textContent = [
      body.created ? "lagt til" : "erstattet kvissen med samme navn",
      count(form.categories.length, "kategori", "kategorier"), count(questions, "spørsmål", "spørsmål"),
    ].join(" · ");
    $(".builder-start-game").href = body.start;
    $(".builder-edit-again").href = body.edit;
    history.replaceState(null, "", root.dataset.homeUrl);
    show("saved");
  }

  editor.addEventListener("submit", async (e) => {
    e.preventDefault();
    if (saving) return; // one save at a time; the next one sends whatever came after
    flushDraft();
    const found = check(current.quiz);
    if (found.length) {
      showProblems(found);
      return;
    }
    saving = { id: current.id, rev: current.rev || 0, origin: current.origin, quiz: toQuiz(current.quiz),
      form: structuredClone(current.quiz) };
    submit.setAttribute("aria-busy", "true");
    try {
      await upload(saving, false);
    } finally {
      saving = null;
      submit.removeAttribute("aria-busy");
    }
  });

  // --- routing: #utkast/<id>[/k/<category>] opens a draft, no hash lists them ---------------

  function route() {
    flushDraft(); // before re-reading storage, or a pending edit is lost
    drafts = readStored() ?? drafts;
    const [, id, ci] = location.hash.match(/^#utkast\/([\w-]+)(?:\/k\/(\d+))?$/) || [];
    const draft = id && drafts.find((d) => d.id === id);
    if (!draft) showStart();
    else if (current?.id === id && !views.editor.hidden) showCategory(Number(ci || 0));
    else openEditor(draft, Number(ci || 0));
  }

  addEventListener("hashchange", route);
  addEventListener("storage", (e) => {
    if (e.key === KEY && !views.start.hidden) {
      drafts = readStored() ?? drafts;
      renderDrafts();
    }
  });

  // /lag/<slug>: continue the draft already made from that quiz, or start one from it.
  if (source && !location.hash) {
    let draft = drafts.find((d) => d.origin === source.slug);
    if (draft) {
      resumedId = draft.id;
    } else {
      draft = { id: newId(), origin: source.slug, originTitle: source.title,
        updated: new Date().toISOString(), quiz: fromQuiz(source) };
      putDraft(draft);
    }
    history.replaceState(null, "", draftHref(draft.id));
  }
  route();
})();
