// Short polls keep the single gunicorn worker free to take simultaneous taps.
(() => {
  "use strict";
  const view = document.querySelector("[data-live-url]");
  if (!view) return;
  const connection = view.querySelector("[data-connection]");
  const button = view.querySelector(".buzzer");
  const lobby = view.hasAttribute("data-lobby");
  let timer, pending, turn;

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
    } else if (button) {
      turn = data.turn;
      button.disabled = !turn;
      button.classList.toggle("first", data.mine);
      button.textContent = data.mine ? "Først!" : "Svar";
      const status = view.querySelector(".turn-status");
      const message = data.waiting ? "Du er med! Venter på spillstart …"
        : data.over ? "Spillet er ferdig"
        : data.mine ? "Det er din tur til å svare!"
        : data.out ? "Du har svart på dette spørsmålet"
        : data.first ? data.first + " svarer"
        : turn ? "Trykk for å svare!" : "Venter på neste spørsmål …";
      if (status.textContent !== message) status.textContent = message;
    } else {
      // Never reload a stale question URL: that would switch the TV back to it.
      if (data.turn !== view.dataset.turn || data.revealed !== (view.dataset.revealed === "yes")) {
        view.textContent = "Spørsmålet er endret. Gå tilbake til brettet.";
        return false;
      }
      view.querySelector("[data-waiting]").hidden = data.first !== null;
      const form = view.querySelector("[data-contestant]");
      form.hidden = data.first === null;
      if (!form.hidden && form.elements.player.value !== String(data.first)) {
        form.elements.player.value = data.first;
        form.querySelector(".player-name").textContent = data.name + " svarer";
      }
    }
  }

  async function refresh(tap = false) {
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
      if (response.status === 410 || response.status === 403) {
        view.textContent = "Spillet er ikke lenger tilgjengelig.";
        return;
      }
      if (!response.ok) throw new Error();
      const data = await response.json();
      if (controller !== pending) return;
      connection.hidden = true;
      if (render(data) === false) return;
    } catch {
      if (controller !== pending) return;
      if (button) button.disabled = true;
      connection.textContent = "Mistet forbindelsen. Prøver igjen …";
      connection.hidden = false;
    } finally {
      clearTimeout(timeout);
    }
    timer = setTimeout(refresh, document.hidden ? 3000 : lobby ? 800 : 350);
  }

  if (button) button.onclick = () => refresh(true);
  addEventListener("pageshow", () => refresh());
  document.addEventListener("visibilitychange", () => { if (!document.hidden) refresh(); });
})();
