// Small DOM helpers: h() builds an element, must() finds one the page can't work without.

export type Attrs = Record<string, string | number | boolean | null | undefined>;
export type Child = Node | string | null | undefined | false;

// The form controls that hold a value of the draft (data-path).
export type Field = HTMLInputElement | HTMLTextAreaElement;

// h("button", { type: "button", class: "tool", text: "Lukk" }): "class", "text" and "value" set
// those properties; false and null attributes are left out, and true sets an empty one.
export function h<K extends keyof HTMLElementTagNameMap>(
  tag: K,
  attrs: Attrs = {},
  ...children: Child[]
): HTMLElementTagNameMap[K] {
  const el = document.createElement(tag);
  for (const [key, value] of Object.entries(attrs)) {
    if (value === false || value == null) continue;
    if (key === "class") el.className = String(value);
    else if (key === "text") el.textContent = String(value);
    else if (key === "value" && isField(el)) el.value = String(value);
    else el.setAttribute(key, value === true ? "" : String(value));
  }
  el.append(...children.filter((c): c is Node | string => c != null && c !== false));
  return el;
}

export interface Option {
  value: string | number;
  text: string;
  disabled?: boolean;
}

// A choice between a few things, all of them visible: radio buttons drawn as one row of buttons.
// attrs go on each radio button.
export function choice(name: string, options: Option[], value: string | number, attrs: Attrs = {}): HTMLElement[] {
  return options.map((o) => h("label", { class: "choice" },
    h("input", { type: "radio", name, value: o.value, checked: String(o.value) === String(value), disabled: o.disabled, ...attrs }),
    h("span", { text: o.text })));
}

// The element the selector names, which the page's own HTML always has: a missing one is a bug.
export function must<T extends Element = HTMLElement>(selector: string, within: ParentNode): T {
  const el = within.querySelector<T>(selector);
  if (!el) throw new Error(`kviss: the page has no ${selector}`);
  return el;
}

export function byId<T extends HTMLElement = HTMLElement>(id: string): T {
  const el = document.getElementById(id);
  if (!el) throw new Error(`kviss: the page has no #${id}`);
  return el as T;
}

export function targetOf(e: Event): Element | null {
  return e.target instanceof Element ? e.target : null;
}

export function isField(el: unknown): el is Field {
  return el instanceof HTMLInputElement || el instanceof HTMLTextAreaElement;
}

// A status line that is hidden while it has nothing to say.
export function say(status: HTMLElement, message: string): void {
  status.textContent = message;
  status.hidden = !message;
}

export async function getJson<T>(url: string): Promise<T> {
  const resp = await fetch(url, { credentials: "same-origin" });
  if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
  return (await resp.json()) as T;
}
