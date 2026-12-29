// The map in the popup for "Hvor er dette?" questions: a tap says where the right place is, and the circle shows how
// far from it the players' pins may be. The two fields beside it hold the values (data-path), as text; the map
// follows what is typed there.

import * as L from "leaflet";
import { addPlace, boundsOf, createMap, onPick, showAll, showArea } from "../map/base";
import { h, must } from "./dom";
import { areaOf, areaText, coordinates, radiusKm } from "./form";
import { page } from "./page";
import type { FormQuestion } from "./types";

const USUAL_RADIUS = 100; // km: around a town or a landmark, on a map of the world
const DEGREE_KM = 111.2;

// A radius that suits what is on the map: 100 km on the world, about 1 km on a city. One digit that isn't 0.
function suggestedRadius(shown: L.LatLngBounds): string {
  const km = Math.min(USUAL_RADIUS, (shown.getNorth() - shown.getSouth()) * DEGREE_KM / 20);
  const step = 10 ** Math.floor(Math.log10(km));
  return String(Number((Math.max(1, Math.round(km / step)) * step).toPrecision(1)));
}

export function placeFields(q: FormQuestion, path: string): HTMLElement {
  return h("div", { class: "builder-place" },
    h("p", { class: "muted builder-place-help",
      text: "Trykk på kartet der det riktige stedet er. Den første spilleren som setter nåla innenfor sirkelen, vinner." }),
    h("div", { class: "builder-place-map map", "data-tiles": page.map.tiles, "data-credit": page.map.credit }),
    h("div", { class: "builder-place-area" },
      h("input", { type: "hidden", "data-path": `${path}.area`, value: q.area }),
      h("p", { "aria-live": "polite" }),
      h("button", { type: "button", class: "tool builder-area-set", text: "Start med utsnittet på kartet" }),
      h("button", { type: "button", class: "tool builder-area-world", text: "Start med hele verden" })),
    h("div", { class: "builder-place-fields" },
      h("label", { class: "builder-field" }, h("span", { text: "Sted (bredde- og lengdegrad)" }),
        h("input", { type: "text", autocomplete: "off", placeholder: "59.9139, 10.7522", "data-path": `${path}.place`, value: q.place })),
      h("label", { class: "builder-field builder-field-radius" }, h("span", { text: "Riktig innen (km)" }),
        h("input", { type: "text", inputmode: "decimal", autocomplete: "off", placeholder: String(USUAL_RADIUS),
          "data-path": `${path}.radius`, value: q.radius })),
      h("button", { type: "button", class: "tool bad builder-place-clear", text: "Fjern stedet" })));
}

let map: L.Map | null = null;

// Called once the popup is open: a map can't be drawn before it has a size.
export function openPlace(fields: HTMLElement): void {
  const place = must<HTMLInputElement>('[data-path$=".place"]', fields);
  const radius = must<HTMLInputElement>('[data-path$=".radius"]', fields);
  const area = must<HTMLInputElement>('[data-path$=".area"]', fields);
  const opened = map = createMap(must(".builder-place-map", fields), true);
  const layer = L.layerGroup().addTo(opened);

  const draw = (): L.LatLngLiteral | null => {
    layer.clearLayers();
    const start = areaOf(area.value);
    if (start) L.rectangle(boundsOf(start), { className: "map-area", interactive: false }).addTo(layer);
    must(".builder-place-area p", fields).textContent = start
      ? "Spillerne starter med det stiplede utsnittet. Ikke legg stedet midt i det." : "Spillerne starter med hele verden.";
    must(".builder-area-world", fields).hidden = !start;
    const at = coordinates(place.value);
    if (!at) return null;
    const km = radiusKm(radius.value);
    addPlace(layer, { ...at, radius_km: typeof km === "number" ? km : 0 });
    return at;
  };
  const show = (): void => {
    const at = draw();
    const km = radiusKm(radius.value);
    if (at) showAll(opened, { ...at, radius_km: typeof km === "number" && km > 0 ? km : USUAL_RADIUS }, []);
    else if (area.value) showArea(opened, areaOf(area.value));
  };
  // As if typed: actions.ts puts it in the draft.
  const fill = (input: HTMLInputElement, value: string): void => {
    input.value = value;
    input.dispatchEvent(new Event("input", { bubbles: true }));
  };

  onPick(opened, ({ lat, lng }) => {
    if (!radius.value.trim()) fill(radius, suggestedRadius(opened.getBounds()));
    fill(place, `${lat.toFixed(5)}, ${lng.toFixed(5)}`);
  });
  place.addEventListener("input", () => void draw());
  radius.addEventListener("input", () => void draw());
  place.addEventListener("change", show); // typed or pasted: go there
  area.addEventListener("input", () => void draw());
  must(".builder-area-set", fields).addEventListener("click", () => {
    const shown = opened.getBounds();
    // The map may have been moved around the world: back to the copy with the ordinary degrees.
    const turn = 360 * Math.round(shown.getCenter().lng / 360);
    const within = (value: number, most: number): number => Number(Math.max(-most, Math.min(most, value)).toFixed(5));
    fill(area, areaText({ south: within(shown.getSouth(), 90), west: within(shown.getWest() - turn, 180),
      north: within(shown.getNorth(), 90), east: within(shown.getEast() - turn, 180) }));
  });
  must(".builder-area-world", fields).addEventListener("click", () => {
    fill(area, "");
    showArea(opened, null);
    must(".builder-area-set", fields).focus();
  });
  must(".builder-place-clear", fields).addEventListener("click", () => {
    fill(place, "");
    fill(radius, "");
    fill(area, "");
    place.focus();
  });
  show();
}

export function closePlace(): void {
  map?.remove();
  map = null;
}
