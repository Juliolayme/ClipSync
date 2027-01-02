/* Just enough of a browser's document to run a page's own scripts in Node. It knows nothing about layout. */
import {readFileSync} from 'node:fs';

const VOID = new Set(['meta', 'link', 'input', 'br', 'img', 'path', 'use', 'rect', 'circle']);
const dashed = name => name.replace(/[A-Z]/g, letter => `-${letter.toLowerCase()}`);

class Target {
  listeners = new Map();
  addEventListener(name, run) { this.listeners.set(name, [...this.listeners.get(name) ?? [], run]); }
  /** Runs the listeners here and further up. Returns the event. */
  fire(name, more = {}) {
    const event = {type: name, target: this, currentTarget: this, defaultPrevented: false, preventDefault() { this.defaultPrevented = true; }, stopPropagation() { this.stopped = true; }, ...more};
    for (let one = this; one && !event.stopped; one = one.parentElement) {
      event.currentTarget = one;
      for (const run of one.listeners.get(name) ?? []) run(event);
      one[`on${name}`]?.(event);
    }
    return event;
  }
  dispatchEvent(event) { this.fire(event.type, event); }
}

class Text {
  constructor(data) { this.data = String(data); }
  get textContent() { return this.data; }
  remove() { this.parentElement?.drop(this); }
}

class Element extends Target {
  constructor(document, tag) {
    super();
    Object.assign(this, {ownerDocument: document, tag, attributes: new Map(), childNodes: [], parentElement: null, value: '', style: {}, validity: {}});
    this.dataset = new Proxy({}, {
      get: (_, name) => typeof name === 'string' ? this.getAttribute(`data-${dashed(name)}`) ?? undefined : undefined,
      set: (_, name, value) => (this.setAttribute(`data-${dashed(name)}`, value), true),
      deleteProperty: (_, name) => (this.removeAttribute(`data-${dashed(name)}`), true),
      has: (_, name) => typeof name === 'string' && this.attributes.has(`data-${dashed(name)}`),
    });
    const words = () => (this.getAttribute('class') ?? '').split(/\s+/).filter(Boolean);
    this.classList = {
      add: name => this.setAttribute('class', [...new Set([...words(), name])].join(' ')), remove: name => this.setAttribute('class', words().filter(word => word !== name).join(' ')),
      contains: name => words().includes(name), toggle(name, on = !this.contains(name)) { this[on ? 'add' : 'remove'](name); },
    };
  }
  getAttribute(name) { return this.attributes.get(name) ?? null; }
  setAttribute(name, value) { this.attributes.set(name, String(value)); }
  removeAttribute(name) { this.attributes.delete(name); }
  hasAttribute(name) { return this.attributes.has(name); }
  get children() { return this.childNodes.filter(child => child instanceof Element); }
  get firstElementChild() { return this.children[0] ?? null; }
  get nextElementSibling() { const all = this.parentElement.children; return all[all.indexOf(this) + 1] ?? null; }
  get textContent() { return this.childNodes.map(child => child.textContent).join(''); }
  set textContent(text) { this.replaceChildren(String(text)); }
  drop(child) { this.childNodes.splice(this.childNodes.indexOf(child), 1); child.parentElement = null; }
  insert(at, nodes) {
    const ready = nodes.map(node => typeof node === 'object' ? node : new Text(node));
    const next = this.childNodes[at];
    for (const node of ready) node.remove();
    this.childNodes.splice(next ? this.childNodes.indexOf(next) : this.childNodes.length, 0, ...ready);
    for (const node of ready) node.parentElement = this;
  }
  append(...nodes) { this.insert(this.childNodes.length, nodes); }
  prepend(...nodes) { this.insert(0, nodes); }
  after(...nodes) { this.parentElement.insert(this.parentElement.childNodes.indexOf(this) + 1, nodes); }
  replaceChildren(...nodes) { for (const child of [...this.childNodes]) this.drop(child); this.append(...nodes); }
  replaceWith(node) { this.after(node); this.remove(); }
  remove() {
    if (this.ownerDocument.activeElement && this.contains(this.ownerDocument.activeElement)) this.ownerDocument.activeElement = this.ownerDocument.body;
    this.parentElement?.drop(this);
  }
  contains(node) { for (let one = node; one; one = one.parentElement) if (one === this) return true; return false; }
  closest(selector) { for (let one = this; one; one = one.parentElement) if (one.matches(selector)) return one; return null; }
  /** Tags, ids, classes and attributes, with spaces for "anywhere inside". */
  matches(selector) {
    return selector.split(',').some(one => {
      const steps = one.trim().split(/\s+/);
      const fits = (node, step) => [...step.matchAll(/^[a-z][\w-]*|#[\w-]+|\.[\w-]+|\[([\w-]+)(?:="?([^"\]]*)"?)?\]/g)].every(([part, name, value]) =>
        part[0] === '#' ? node.id === part.slice(1) : part[0] === '.' ? node.classList.contains(part.slice(1))
          : part[0] === '[' ? node.hasAttribute(name) && (value === undefined || node.getAttribute(name) === value) : node.tag === part);
      if (!fits(this, steps.pop())) return false;
      for (let node = this.parentElement; steps.length; node = node.parentElement) {
        if (!node) return false;
        if (fits(node, steps[steps.length - 1])) steps.pop();
      }
      return true;
    });
  }
  *all() { for (const child of this.children) { yield child; yield* child.all(); } }
  querySelectorAll(selector) { return [...this.all()].filter(node => node.matches(selector)); }
  querySelector(selector) { return this.querySelectorAll(selector)[0] ?? null; }
  get isShown() { for (let one = this; one; one = one.parentElement) if (one.hidden) return false; return true; }
  get offsetParent() { return this.isShown ? this.parentElement : null; }
  focus() { this.ownerDocument.activeElement = this; }
  /** Like a person: only what is there and switched on can be pressed. */
  click() {
    if (!this.isShown || this.disabled) throw new Error(`Nobody can press ${this.id || this.textContent}`);
    const {defaultPrevented} = this.fire('click');
    if (this.getAttribute('type') === 'submit' && !defaultPrevented) this.closest('form').fire('submit');
  }
  showModal() { this.open = true; }
  close() { this.open = false; this.fire('close'); }
  play() {}
  scrollIntoView() { this.wasBroughtIntoView = true; }
}
for (const [name, attribute] of [['id', 'id'], ['className', 'class'], ['href', 'href'], ['type', 'type']]) {
  Object.defineProperty(Element.prototype, name, {get() { return this.getAttribute(attribute) ?? ''; }, set(value) { this.setAttribute(attribute, value); }});
}
for (const name of ['hidden', 'disabled', 'webkitdirectory']) {
  Object.defineProperty(Element.prototype, name, {get() { return this.attributes.has(name); }, set(on) { if (on) this.setAttribute(name, ''); else this.removeAttribute(name); }});
}

/** Reads one of our own pages. Thymeleaf's conditions are given as names that are true. */
export function readPage(file, isTrue = []) {
  const document = new Target();
  const make = tag => new Element(document, tag);
  Object.assign(document, {
    hidden: false, readyState: 'loading', createElement: make, createElementNS: (_, tag) => make(tag), documentElement: make('html'),
    getElementById: id => document.documentElement.querySelector(`#${id}`),
    querySelectorAll: selector => document.documentElement.querySelectorAll(selector), querySelector: selector => document.documentElement.querySelector(selector),
  });
  let at = document.documentElement;
  const html = readFileSync(file, 'utf8').replace(/<!--[\s\S]*?-->|<!DOCTYPE[^>]*>/g, '');
  for (const [whole, closing, tag, attributes, , text] of html.matchAll(/<(\/?)([\w:]+)((?:\s+[\w:-]+(?:="[^"]*")?)*)\s*(\/?)>|([^<]+)/g)) {
    if (text !== undefined) { if (text.trim()) at.append(text.replace(/&amp;/g, '&')); continue; }
    if (closing) { at = at.parentElement ?? at; continue; }
    const node = tag === 'html' ? at : make(tag);
    for (const [, name, value = ''] of attributes.matchAll(/([\w:-]+)(?:="([^"]*)")?/g)) node.setAttribute(name, value);
    if (tag !== 'html') { at.append(node); if (!VOID.has(tag) && !whole.endsWith('/>')) at = node; }
  }
  for (const node of [...document.documentElement.all()]) {
    const known = condition => isTrue.includes(/\w+/.exec(condition)[0]);
    if (node.hasAttribute('th:if') && !known(node.getAttribute('th:if')) || node.hasAttribute('th:unless') && known(node.getAttribute('th:unless'))) node.remove();
  }
  document.body = document.activeElement = document.querySelector('body');
  return document;
}
export {Target};
