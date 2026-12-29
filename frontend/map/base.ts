// The map behind the location questions, shared by the players' devices, the TV and the quiz builder: Leaflet, with
// the tiles the server is set up to use (KVISS_MAP_TILES, OpenStreetMap by default).

import * as L from "leaflet";

export interface Point {
  lat: number;
  lng: number;
}

// The right place, and how far from it still counts as right (Location in schemas.py).
export interface Place extends Point {
  radius_km: number;
}

// The part of the map the players start with (MapArea in schemas.py).
export interface Area {
  south: number;
  west: number;
  north: number;
  east: number;
}

export type PinKind = "mine" | "place" | "right" | "wrong";

const SIGNS: Record<PinKind, string> = { mine: "", place: "★", right: "✓", wrong: "✗" };
const WORLD: L.LatLngBoundsLiteral = [[-55, -170], [75, 170]];
const ZOOM = { closest: 18, onPins: 16 };

// el has the tiles' address in data-tiles, and their credit in data-credit: HTML from the server's own settings.
// detailed: on a sharp screen, draw the tiles of the next zoom level at half the size. That shows the streets of a whole
// city, with smaller names. Not for tiles that are made for sharp screens already (@2x).
export function createMap(el: HTMLElement, detailed: boolean): L.Map {
  const tiles = el.dataset.tiles ?? "";
  const halved = detailed && L.Browser.retina && !tiles.includes("@2x");
  const map = L.map(el, { minZoom: 1, maxZoom: ZOOM.closest, worldCopyJump: true, zoomSnap: 0.5,
    maxBounds: [[-88, -Infinity], [88, Infinity]], maxBoundsViscosity: 1 });
  map.attributionControl.setPrefix(false);
  L.tileLayer(tiles, {
    attribution: el.dataset.credit ?? "",
    detectRetina: halved,
    // Leaflet takes one off maxZoom and adds one to the tiles' zoom level when it halves them: the closest view is still
    // drawn, and no server is asked for tiles beyond ZOOM.closest.
    maxZoom: halved ? ZOOM.closest + 1 : ZOOM.closest,
    maxNativeZoom: halved ? ZOOM.closest - 1 : ZOOM.closest,
    // OpenStreetMap wants to know which site asks. Only the site: the players' addresses have the join key in them.
    referrerPolicy: "origin",
  }).addTo(map);
  // The map starts hidden or changes size with the page (a turned phone): Leaflet only looks when it is told to.
  const resized = new ResizeObserver(() => map.invalidateSize({ animate: false }));
  resized.observe(el);
  map.on("unload", () => resized.disconnect());
  showArea(map, null);
  return map;
}

export const boundsOf = (area: Area): L.LatLngBoundsLiteral => [[area.south, area.west], [area.north, area.east]];

// null: the whole world.
export function showArea(map: L.Map, area: Area | null): void {
  map.invalidateSize({ animate: false });
  map.fitBounds(area ? boundsOf(area) : WORLD, { animate: false });
}

// Zoomed so that all of it can be seen: the right place with its circle, and the pins.
export function showAll(map: L.Map, place: Place, pins: Point[]): void {
  map.invalidateSize({ animate: false });
  const bounds = L.latLng(place).toBounds(place.radius_km * 2000); // metres across
  for (const pin of pins) bounds.extend(nearest(pin, place));
  map.fitBounds(bounds, { animate: false, padding: [44, 44], maxZoom: ZOOM.onPins });
}

// The map repeats around the world. The copy of a point that is closest to another: Fiji is just west of Samoa.
export const nearest = (point: Point, to: Point): Point =>
  ({ lat: point.lat, lng: point.lng + 360 * Math.round((to.lng - point.lng) / 360) });

// name: shown beside the pin, as text.
export function addPin(target: L.Map | L.LayerGroup, at: Point, kind: PinKind, name = ""): L.Marker {
  const icon = L.divIcon({ className: `map-pin map-pin-${kind}`, html: `<span><b>${SIGNS[kind]}</b></span>`,
    iconSize: [30, 30], iconAnchor: [15, 36] });
  const marker = L.marker(at, { icon, keyboard: false, interactive: false, zIndexOffset: kind === "place" ? 1000 : 0 });
  marker.addTo(target);
  if (name) {
    const label = document.createElement("span");
    label.textContent = name;
    marker.bindTooltip(label, { permanent: true, direction: "top", offset: [0, -38], className: `map-name map-name-${kind}` });
  }
  return marker;
}

export function addPlace(target: L.Map | L.LayerGroup, place: Place, name = ""): void {
  L.circle(place, { radius: place.radius_km * 1000, className: "map-circle", interactive: false }).addTo(target);
  addPin(target, place, "place", name);
}

// Where a tap on the map is, and the same with the keyboard: arrows move the map, and Enter takes its middle.
export function onPick(map: L.Map, picked: (at: Point) => void): void {
  const pick = (at: L.LatLng): void => {
    const { lat, lng } = at.wrap();
    picked({ lat: Math.max(-90, Math.min(90, lat)), lng });
  };
  map.on("click", (e: L.LeafletMouseEvent) => pick(e.latlng));
  map.getContainer().addEventListener("keydown", (e) => {
    if (e.key !== "Enter" || e.target !== map.getContainer()) return;
    e.preventDefault();
    pick(map.getCenter());
  });
}
