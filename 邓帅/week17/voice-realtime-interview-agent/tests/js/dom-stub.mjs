// 极简假 DOM：只实现 report.js / history.js 用到的 API，不依赖任何第三方包。
import { readFileSync } from "node:fs";
import path from "node:path";
import vm from "node:vm";
import { fileURLToPath } from "node:url";

const PROJECT_ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..", "..");

class FakeNode {
  constructor(tag, text = "") {
    this.tagName = tag === "#text" ? "#text" : (tag ? tag.toUpperCase() : "");
    this.childNodes = [];
    this.parentNode = null;
    this.attributes = {};
    this.style = {};
    this.dataset = {};
    this.hidden = false;
    this.disabled = false;
    this._text = text;
    this.listeners = {};
  }
  get className() { return this.attributes.class || ""; }
  set className(value) { this.attributes.class = String(value); }
  get classList() {
    const self = this;
    return {
      add: (...names) => { self.className = [...new Set([...self.className.split(/\s+/).filter(Boolean), ...names])].join(" "); },
      remove: (...names) => { self.className = self.className.split(/\s+/).filter(n => n && !names.includes(n)).join(" "); },
      toggle: (name, force) => {
        const has = self.classList.contains(name);
        const next = force === undefined ? !has : Boolean(force);
        if (next) self.classList.add(name); else self.classList.remove(name);
        return next;
      },
      contains: name => self.className.split(/\s+/).includes(name),
    };
  }
  get id() { return this.attributes.id || ""; }
  set id(value) { this.attributes.id = String(value); }
  get children() { return this.childNodes.filter(node => node instanceof FakeElement); }
  set textContent(value) {
    this.childNodes = [];
    this._text = "";
    if (this.tagName === "#text") this._text = String(value);
    else if (value !== "" && value != null) this.appendChild(new FakeNode("#text", String(value)));
  }
  get textContent() { return this.tagName === "#text" ? this._text : this.childNodes.map(node => node.textContent).join(""); }
  appendChild(node) {
    if (!(node instanceof FakeNode)) node = new FakeNode("#text", String(node));
    node.parentNode = this;
    this.childNodes.push(node);
    return node;
  }
  append(...nodes) { nodes.forEach(node => this.appendChild(node)); }
  replaceChildren(...nodes) { this.childNodes = []; nodes.forEach(node => this.appendChild(node)); }
  setAttribute(name, value) { this.attributes[name] = String(value); }
  getAttribute(name) { return name in this.attributes ? this.attributes[name] : null; }
  removeAttribute(name) { delete this.attributes[name]; }
  addEventListener(type, handler) { (this.listeners[type] ||= []).push(handler); }
  matches(selector) {
    if (selector.startsWith(".")) return selector.slice(1).split(".").every(name => this.classList.contains(name));
    if (selector.startsWith("#")) return this.id === selector.slice(1);
    return this.tagName === selector.toUpperCase();
  }
  querySelectorAll(selector) {
    const found = [];
    const walk = node => node.childNodes.forEach(child => { if (child instanceof FakeElement) { if (child.matches(selector)) found.push(child); walk(child); } });
    walk(this);
    return found;
  }
  querySelector(selector) { return this.querySelectorAll(selector)[0] || null; }
  set innerHTML(value) { this.childNodes = []; if (value) this.appendChild(new FakeNode("#text", String(value))); }
}

export class FakeElement extends FakeNode {
  constructor(tag, text) { super(tag, text); }
}

export function createElementNS(namespace, tag) { const node = new FakeElement(tag); node.namespaceURI = namespace; return node; }

export function createDocument() {
  const document = {
    createElement: (tag, text) => new FakeElement(tag, text),
    createElementNS,
    body: new FakeElement("body"),
    addEventListener() {},
  };
  return document;
}

export function textOf(node) { return node.textContent; }

export function findByClass(root, className) { return root.querySelector("." + className); }
export function allByClass(root, className) { return root.querySelectorAll("." + className); }

// 在独立 vm 上下文中按顺序执行页面脚本，返回 window 供测试访问。
export function loadScripts(...relativePaths) {
  const window = {};
  const document = createDocument();
  const context = vm.createContext({ window, document, console, setTimeout, clearTimeout, setInterval, clearInterval, Date, Math, JSON });
  window.document = document;
  for (const relativePath of relativePaths) {
    const code = readFileSync(path.join(PROJECT_ROOT, relativePath), "utf8");
    vm.runInContext(code, context, { filename: relativePath });
  }
  return { window, document };
}

export function evaluationElements() {
  const document = createDocument();
  return {
    evaluationContent: document.createElement("div"),
    evaluationStatus: document.createElement("p"),
    historyDetail: document.createElement("article"),
    historyList: document.createElement("nav"),
  };
}
