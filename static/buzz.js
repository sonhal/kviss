// Short polls keep the single gunicorn worker free to take simultaneous taps.
(() => {
  "use strict";
  const view = document.querySelector("[data-live-url]");
  if (!view) return;
  // Looked up each time: app.js may swap what is inside the judge buttons' footer.
  const connection = () => view.querySelector("[data-connection]");
  const button = view.querySelector(".buzzer");
  const lobby = view.hasAttribute("data-lobby");
  const finalPanel = view.querySelector("[data-player-final]");
  // A proxy or a phone between networks may refuse a request or two: only this many in a row end the page.
  const REFUSALS = 5;
  let timer, pending, turn, refusals = 0, stopped = false, held = false;

  if (lobby && navigator.clipboard) {
    const copy = view.querySelector("[data-copy]");
    copy.hidden = false;
    copy.onclick = async () => {
      try {
        await navigator.clipboard.writeText(view.querySelector(".join-link").href);
        copy.textContent = "Lenke kopiert";
      } catch {
        copy.textContent = "Kopier lenken manuelt";
      }
    };
  }

  function renderFinal(final) {
    const form = finalPanel.querySelector("form");
    const field = form.querySelector("#entry");
    const betting = final.phase === "category";
    const expired = !betting && !final.left;
    const progress = finalPanel.querySelector("[data-progress]");
    const message = !final.eligible ? "Du er ikke med i finalen."
      : final.phase === "answer" ? "Se svarene på skjermen."
      : final.sent ? (betting ? "Innsatsen er låst." : "Svaret er levert.")
      : betting ? "Du har " + final.score + " poeng."
      : expired ? "Tiden er ute!" : final.left + " sekunder igjen";
    if (progress.textContent !== message) progress.textContent = message;
    form.hidden = !final.eligible || final.sent || final.phase === "answer" || expired;
    // Keep focus and unfinished input across polls, clearing the wager when the question opens.
    if (form.elements.phase.value !== final.phase || field.dataset.score !== String(final.score)) {
      form.elements.phase.value = final.phase;
      field.dataset.score = final.score;
      field.value = "";
      field.inputMode = betting ? "numeric" : "text";
      field.maxLength = betting ? 10 : 300;
      field.pattern = betting ? "[0-9]+" : ".+";
      finalPanel.querySelector("h2").textContent = final.category;
      finalPanel.querySelector("[data-question]").textContent = final.question || "";
      form.querySelector("label").textContent = betting ? "Innsats (0–" + final.score + ")" : "Ditt svar";
      form.querySelector("button").textContent = betting ? "Lås innsats" : "Lever svar";
    }
  }

  // The player's own awards, once the TV has revealed them. Built again only when they change, so each animates once.
  function renderAwards(awards) {
    const panel = view.querySelector("[data-awards]");
    const key = JSON.stringify(awards);
    if (panel.dataset.key === key) return;
    panel.dataset.key = key;
    panel.hidden = !awards.length;
    const line = (tag, className, text) => {
      const el = document.createElement(tag);
      el.className = className;
      el.textContent = text;
      return el;
    };
    panel.replaceChildren(...awards.map((award) => {
      const card = document.createElement("div");
      card.className = "award latest";
      const icon = line("span", "award-icon", award.icon);
      icon.setAttribute("aria-hidden", "true");
      card.append(icon, line("strong", "award-title", award.title), line("span", "award-detail", award.detail));
      return card;
    }));
  }

  function render(data) {
    if (lobby) {
      if (!data.players) return location.reload();
      const list = view.querySelector(".roster");
      if (list.children.length !== data.players.length) {
        list.replaceChildren(...data.players.map(name => {
          const li = document.createElement("li");
          li.textContent = name;
          return li;
        }));
        view.querySelector("[data-count]").textContent = data.players.length;
        view.querySelector("[data-empty]").hidden = data.players.length > 0;
        view.querySelector(".start").disabled = !data.players.length;
      }
    } else if (view.hasAttribute("data-final-phase")) {
      if (data.phase !== view.dataset.finalPhase) return location.reload();
      view.querySelectorAll("[data-final-player]").forEach(row => {
        const sent = data.sent.includes(Number(row.dataset.finalPlayer));
        row.querySelector("[data-sent-label]").hidden = !sent;
        row.querySelector("details").hidden = sent;
      });
      view.querySelector("[data-advance]").disabled = !data.ready;
    } else if (button) {
      document.dispatchEvent(new CustomEvent("kviss:status", { detail: data })); // the map (frontend/map/phone.ts)
      turn = data.turn;
      button.disabled = !turn;
      const awards = data.awards || [];
      renderAwards(awards);
      button.hidden = !!data.final || !!data.pin || awards.length > 0;
      finalPanel.hidden = !data.final;
      view.querySelector(".turn-status").hidden = !!data.final || !!data.pin;
      if (data.final) return renderFinal(data.final);
      button.classList.toggle("first", data.mine);
      button.textContent = data.mine ? "Først!" : "Svar";
      const status = view.querySelector(".turn-status");
      const message = data.waiting ? "Du er med! Venter på spillstart …"
        : awards.length ? "Gratulerer! Du fikk " + (awards.length > 1 ? awards.length + " utmerkelser" : "en utmerkelse")
        : data.over ? "Spillet er ferdig"
        : data.mine ? "Det er din tur til å svare!"
        : data.out ? "Du har svart på dette spørsmålet"
        : data.first ? data.first + " svarer"
        : turn ? "Trykk for å svare!" : "Venter på neste spørsmål …";
      if (status.textContent !== message) status.textContent = message;
    } else {
      const count = view.querySelector("[data-pin-count]");
      // Somebody found the place, or everybody missed: show the result. After the last question of a game with a
      // final, the answer is about the final instead (data.phase).
      if (count && data.turn !== view.dataset.turn && (data.revealed || data.phase)) return location.reload();
      // Stop polling a superseded turn. The host may still be reading this tab.
      if (data.turn !== view.dataset.turn || data.revealed !== (view.dataset.revealed === "yes")) {
        view.textContent = "Spørsmålet er endret. Gå tilbake til brettet.";
        return false;
      }
      if (count) { // a location question: who has missed, never where
        const message = data.pinned.length + " av " + count.dataset.of + " har bommet";
        if (count.textContent !== message) count.textContent = message;
        view.querySelectorAll("[data-pin-player]").forEach((el) => {
          el.classList.toggle("missed", data.pinned.includes(Number(el.dataset.pinPlayer)));
        });
        return;
      }
      view.querySelector("[data-waiting]").hidden = data.first !== null;
      const form = view.querySelector("[data-contestant]");
      if (form.hidden && data.first !== null) document.dispatchEvent(new Event("kviss:buzz")); // stops the music
      form.hidden = data.first === null;
      if (!form.hidden && form.elements.player.value !== String(data.first)) {
        form.elements.player.value = data.first;
        form.querySelector(".player-name").textContent = data.name + " svarer";
      }
    }
  }

  // The game is gone (410, or 404 on the host's pages), or no longer knows this device (403): stop polling, and say which.
  function stop(status) {
    stopped = true;
    clearTimeout(timer);
    const notice = document.createElement("div");
    notice.dataset.gone = "";
    const message = document.createElement("p");
    message.setAttribute("role", "alert");
    notice.append(message);
    if (status === 403 && button) {
      // The page shows what this browser may do now: join again while the lobby is open, or why it can't.
      message.textContent = "Denne enheten er ikke lenger koblet til spillet.";
      const reload = document.createElement("button");
      reload.type = "button";
      reload.className = "start";
      reload.textContent = "Last inn siden på nytt";
      reload.onclick = () => location.reload();
      notice.append(reload);
    } else {
      message.textContent = "Spillet er ikke lenger tilgjengelig.";
    }
    view.replaceChildren(notice);
  }

  async function refresh(tap = false) {
    if (stopped || held) return;
    clearTimeout(timer);
    // A poll sent before a tap must not overwrite its result.
    if (pending) pending.abort();
    const controller = pending = new AbortController();
    const timeout = setTimeout(() => controller.abort(), 5000);
    const options = { cache: "no-store", signal: controller.signal };
    if (tap) {
      button.disabled = true;
      options.method = "POST";
      options.body = new URLSearchParams({ turn });
    }
    try {
      const response = await fetch(tap ? view.dataset.buzzUrl : view.dataset.liveUrl, options);
      if (controller !== pending) return;
      if (response.status === 410 || response.status === 404 || response.status === 403) {
        if (++refusals >= REFUSALS) return stop(response.status);
        throw new Error();
      }
      if (!response.ok) throw new Error();
      refusals = 0;
      const data = await response.json();
      if (controller !== pending) return;
      connection().hidden = true;
      if (render(data) === false) return;
    } catch {
      if (controller !== pending) return;
      if (button) button.disabled = true;
      connection().textContent = "Mistet forbindelsen. Prøver igjen …";
      connection().hidden = false;
    } finally {
      clearTimeout(timeout);
    }
    timer = setTimeout(refresh, document.hidden ? 3000 : lobby ? 800 : 350);
  }

  if (button) button.onclick = () => refresh(true);
  // While app.js judges or reveals without leaving the page, the turn on the page is behind the server's: a poll
  // would take that for a question that has changed.
  document.addEventListener("kviss:hold", () => {
    held = true;
    clearTimeout(timer);
    if (pending) pending.abort();
    pending = null;
  });
  document.addEventListener("kviss:release", () => { held = false; refresh(); });
  addEventListener("pageshow", () => refresh());
  document.addEventListener("visibilitychange", () => { if (!document.hidden) refresh(); });
})();
