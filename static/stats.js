// /statistikk: polish on a page that works without it. Ticking a player applies the filter at once, and
// the charts get a crosshair with a readout of every line at the game under the pointer (or the arrow keys).
"use strict";

(() => {
  const filter = document.querySelector("[data-stats-filter]");
  if (filter) {
    filter.addEventListener("change", () => filter.requestSubmit());
    filter.querySelector("button[type=submit]").hidden = true; // ticking a chip applies it at once
  }

  const SVG_NS = "http://www.w3.org/2000/svg";

  for (const figure of document.querySelectorAll("[data-chart]")) {
    const svg = figure.querySelector("svg");
    const hair = figure.querySelector(".chart-crosshair");
    const tip = figure.querySelector(".chart-tooltip");
    const data = JSON.parse(figure.querySelector("script[type='application/json']").textContent);
    let marks = [];
    let current = -1;

    function nearest(clientX) {
      const box = svg.getBoundingClientRect();
      const x = (clientX - box.left) * (svg.viewBox.baseVal.width / box.width);
      let best = 0;
      data.x.forEach((px, i) => {
        if (Math.abs(px - x) < Math.abs(data.x[best] - x)) best = i;
      });
      return best;
    }

    function show(i) {
      current = i;
      const x = data.x[i];
      hair.setAttribute("x1", x);
      hair.setAttribute("x2", x);
      hair.hidden = false;
      for (const m of marks) m.remove();
      marks = [];

      tip.replaceChildren();
      const title = document.createElement("div");
      title.className = "chart-tooltip-title";
      title.textContent = data.titles[i];
      tip.append(title);
      // Highest value first, so the readout reads like the standings at that game.
      const rows = data.series
        .map((s) => ({ ...s, value: s.values[i] }))
        .filter((s) => s.value !== null)
        .sort((a, b) => b.value - a.value);
      for (const s of rows) {
        const row = document.createElement("div");
        row.className = "chart-tooltip-row";
        const key = document.createElement("span");
        key.className = `legend-line series-${s.slot}`;
        const value = document.createElement("strong");
        value.textContent = s.value;
        const name = document.createElement("span");
        name.textContent = s.name;
        row.append(key, value, name);
        tip.append(row);
      }
      if (!rows.length) {
        const none = document.createElement("div");
        none.textContent = "Ingen av de valgte var med";
        tip.append(none);
      }
      // Ring the points on the crosshair so the eye finds them.
      const groups = svg.querySelectorAll(".chart-series");
      data.series.forEach((s, n) => {
        if (s.values[i] === null) return;
        const dot = document.createElementNS(SVG_NS, "circle");
        dot.setAttribute("cx", x);
        dot.setAttribute("cy", s.y[i]);
        dot.setAttribute("r", 6);
        dot.setAttribute("class", "chart-focus");
        groups[n].append(dot);
        marks.push(dot);
      });
      tip.hidden = false;
      const box = svg.getBoundingClientRect();
      const left = (x / svg.viewBox.baseVal.width) * box.width;
      const flip = left > box.width / 2;
      tip.style.left = flip ? "" : `${left + 12}px`;
      tip.style.right = flip ? `${box.width - left + 12}px` : "";
    }

    function hide() {
      hair.hidden = true;
      tip.hidden = true;
      for (const m of marks) m.remove();
      marks = [];
      current = -1;
    }

    svg.addEventListener("pointermove", (e) => show(nearest(e.clientX)));
    svg.addEventListener("pointerleave", () => {
      if (document.activeElement !== svg) hide();
    });
    svg.addEventListener("focus", () => show(current < 0 ? data.x.length - 1 : current));
    svg.addEventListener("blur", hide);
    svg.addEventListener("keydown", (e) => {
      const step = { ArrowLeft: -1, ArrowRight: 1 }[e.key];
      if (step === undefined) return;
      e.preventDefault();
      show(Math.min(data.x.length - 1, Math.max(0, current + step)));
    });
  }
})();
