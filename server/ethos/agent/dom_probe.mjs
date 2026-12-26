// Dependency-free DOM interaction probe used when Playwright/Chromium is not
// installed. It parses the fetched HTML, runs the site's classic scripts in a
// Node VM with a small DOM shim, then exercises buttons, links, inputs, selects
// and forms while capturing runtime errors. It also runs conservative CSS/HTML
// overflow and basic accessibility checks. Real pixel layout is only available
// through the Playwright probe; this fallback catches interactive JS failures.
import vm from 'node:vm';
import path from 'node:path';

const input = JSON.parse(await new Promise((resolve, reject) => {
  let data = '';
  process.stdin.setEncoding('utf8');
  process.stdin.on('data', (chunk) => { data += chunk; });
  process.stdin.on('end', () => resolve(data || '{}'));
  process.stdin.on('error', reject);
}));

const PAGE_DATA = {
  pages: input.pages || {},
  scripts: input.scripts || {},
  styles: input.styles || {},
  data: input.data || {},
};
const ENTRY = input.entry || 'index.html';
const VIEWPORT_WIDTH = Number(input.viewport_width || 390);
const VOID_TAGS = new Set(['area', 'base', 'br', 'col', 'embed', 'hr', 'img', 'input', 'link', 'meta', 'param', 'source', 'track', 'wbr']);
const RAW_TAGS = new Set(['script', 'style', 'textarea', 'title']);
const EVENT_ATTR_RE = /^on[a-z]+$/;

const runtime = {
  active: false,
  page: ENTRY,
  phase: 'load',
  ctx: null,
  errors: [],
  consoleErrors: [],
  timers: [],
  nextTimer: 1,
  navigations: [],
  formSubmits: [],
  winListeners: new Map(),
};

process.on('unhandledRejection', (reason) => {
  if (runtime.active) recordError(reason, runtime.phase);
});

function errMessage(err) {
  if (err && typeof err === 'object') {
    const name = err.name ? String(err.name) : 'Error';
    const msg = err.message ? String(err.message) : String(err);
    return (msg.startsWith(name + ':') ? msg : name + ': ' + msg).slice(0, 300);
  }
  return String(err).slice(0, 300);
}

function recordError(err, phase) {
  if (!runtime.active) return;
  const ph = phase || runtime.phase || 'load';
  const code = ['click', 'form', 'input'].includes(ph) ? 'browser_interaction_error' : 'browser_page_error';
  runtime.errors.push({ code, path: runtime.page, message: errMessage(err), phase: ph });
}

function recordConsoleError(message) {
  if (!runtime.active) return;
  runtime.consoleErrors.push({ code: 'browser_console_error', path: runtime.page, message: String(message).slice(0, 300), phase: runtime.phase });
}

function decodeEntities(text) {
  return String(text || '')
    .replace(/&nbsp;/gi, ' ')
    .replace(/&lt;/gi, '<')
    .replace(/&gt;/gi, '>')
    .replace(/&quot;/gi, '"')
    .replace(/&#39;/gi, "'")
    .replace(/&amp;/gi, '&');
}

function escapeHtml(text) {
  return String(text || '').replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
}

function parseAttributes(raw) {
  const attrs = new Map();
  const re = /([^\s=/>]+)(?:\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s"'=<>`]+)))?/g;
  let m;
  while ((m = re.exec(String(raw || '')))) {
    const name = m[1].toLowerCase();
    const value = m[2] !== undefined ? m[2] : (m[3] !== undefined ? m[3] : (m[4] !== undefined ? m[4] : ''));
    attrs.set(name, decodeEntities(value));
  }
  return attrs;
}

function parseStyleText(text) {
  const out = {};
  for (const part of String(text || '').split(';')) {
    const idx = part.indexOf(':');
    if (idx < 0) continue;
    const prop = part.slice(0, idx).trim().toLowerCase();
    const val = part.slice(idx + 1).trim();
    if (prop) out[prop] = val;
  }
  return out;
}

function camelToKebab(name) {
  return String(name).replace(/[A-Z]/g, (m) => '-' + m.toLowerCase());
}

function addToMap(map, type, fn, opts) {
  if (typeof fn !== 'function') return;
  const key = String(type);
  if (!map.has(key)) map.set(key, []);
  const once = !!(opts && typeof opts === 'object' && opts.once);
  map.get(key).push({ fn, once });
}

function removeFromMap(map, type, fn) {
  const key = String(type);
  const list = map.get(key);
  if (!list) return;
  map.set(key, list.filter((entry) => entry.fn !== fn));
}

function makeEvent(type, opts = {}) {
  return {
    type: String(type),
    bubbles: opts.bubbles !== false,
    cancelable: opts.cancelable !== false,
    defaultPrevented: false,
    _stopped: false,
    target: null,
    currentTarget: null,
    timeStamp: Date.now(),
    preventDefault() { if (this.cancelable) this.defaultPrevented = true; },
    stopPropagation() { this._stopped = true; },
    stopImmediatePropagation() { this._stopped = true; },
  };
}

class NodeBase {
  constructor(nodeType, doc) {
    this.nodeType = nodeType;
    this.ownerDocument = doc;
    this.parentNode = null;
    this._children = [];
    this._listeners = new Map();
  }
  get childNodes() { return this._children; }
  get children() { return this._children.filter((c) => c.nodeType === 1); }
  get firstChild() { return this._children[0] || null; }
  get lastChild() { return this._children[this._children.length - 1] || null; }
  get firstElementChild() { return this.children[0] || null; }
  get lastElementChild() { const c = this.children; return c[c.length - 1] || null; }
  get parentElement() { return this.parentNode && this.parentNode.nodeType === 1 ? this.parentNode : null; }
  get nextSibling() {
    if (!this.parentNode) return null;
    const sib = this.parentNode._children;
    const i = sib.indexOf(this);
    return i >= 0 ? (sib[i + 1] || null) : null;
  }
  get previousSibling() {
    if (!this.parentNode) return null;
    const sib = this.parentNode._children;
    const i = sib.indexOf(this);
    return i > 0 ? sib[i - 1] : null;
  }
  get nextElementSibling() {
    let n = this.nextSibling;
    while (n && n.nodeType !== 1) n = n.nextSibling;
    return n || null;
  }
  get previousElementSibling() {
    let n = this.previousSibling;
    while (n && n.nodeType !== 1) n = n.previousSibling;
    return n || null;
  }
  appendChild(child) {
    if (!child) return child;
    if (child.nodeType === 11) {
      for (const c of child._children.slice()) this.appendChild(c);
      return child;
    }
    if (child.parentNode) child.parentNode.removeChild(child);
    child.parentNode = this;
    if (this.ownerDocument) child.ownerDocument = this.ownerDocument;
    this._children.push(child);
    return child;
  }
  insertBefore(child, ref) {
    if (!child) return child;
    if (!ref) return this.appendChild(child);
    if (child.parentNode) child.parentNode.removeChild(child);
    const i = this._children.indexOf(ref);
    if (i < 0) return this.appendChild(child);
    child.parentNode = this;
    if (this.ownerDocument) child.ownerDocument = this.ownerDocument;
    this._children.splice(i, 0, child);
    return child;
  }
  removeChild(child) {
    const i = this._children.indexOf(child);
    if (i >= 0) {
      this._children.splice(i, 1);
      child.parentNode = null;
    }
    return child;
  }
  replaceChildren(...nodes) {
    for (const c of this._children) c.parentNode = null;
    this._children = [];
    for (const n of nodes) this.appendChild(n);
  }
  replaceWith(...nodes) {
    if (!this.parentNode) return;
    for (const n of nodes) this.parentNode.insertBefore(n, this);
    this.parentNode.removeChild(this);
  }
  remove() { if (this.parentNode) this.parentNode.removeChild(this); }
  contains(other) {
    let cur = other;
    while (cur) {
      if (cur === this) return true;
      cur = cur.parentNode;
    }
    return false;
  }
  get textContent() {
    if (this.nodeType === 3 || this.nodeType === 8) return this._text || '';
    return this._children.map((c) => c.textContent).join('');
  }
  set textContent(value) {
    if (this.nodeType === 3 || this.nodeType === 8) { this._text = String(value ?? ''); return; }
    for (const c of this._children) c.parentNode = null;
    this._children = [];
    const text = value === null || value === undefined ? '' : String(value);
    if (text) this.appendChild(this.ownerDocument.createTextNode(text));
  }
  get innerText() { return this.textContent; }
  set innerText(value) { this.textContent = value; }
  addEventListener(type, fn, opts) { addToMap(this._listeners, type, fn, opts); }
  removeEventListener(type, fn) { removeFromMap(this._listeners, type, fn); }
  dispatchEvent(ev) {
    if (!ev) return true;
    if (!ev.target) ev.target = this;
    let node = this;
    while (node) {
      ev.currentTarget = node;
      const list = node._listeners && node._listeners.get(ev.type);
      if (list) {
        for (const entry of list.slice()) {
          if (entry.once) removeFromMap(node._listeners, ev.type, entry.fn);
          try { entry.fn.call(node, ev); } catch (err) { recordError(err, runtime.phase); }
        }
      }
      if (node.nodeType === 1 && typeof node.getAttribute === 'function') {
        const inline = node.getAttribute('on' + ev.type);
        if (inline && runtime.ctx) {
          const prevThis = runtime.ctx.__inlineThis;
          const prevEvent = runtime.ctx.__inlineEvent;
          runtime.ctx.__inlineThis = node;
          runtime.ctx.__inlineEvent = ev;
          try {
            vm.runInContext('(function(event){' + inline + '}).call(__inlineThis, __inlineEvent)', runtime.ctx, { filename: 'inline-' + ev.type });
          } catch (err) {
            recordError(err, runtime.phase);
          } finally {
            runtime.ctx.__inlineThis = prevThis;
            runtime.ctx.__inlineEvent = prevEvent;
          }
        }
      }
      if (ev._stopped) break;
      if (node.nodeType === 9) {
        const win = node._window;
        if (win && win._winListeners && ev.bubbles) {
          const wl = win._winListeners.get(ev.type);
          if (wl) {
            for (const entry of wl.slice()) {
              if (entry.once) removeFromMap(win._winListeners, ev.type, entry.fn);
              try { entry.fn.call(win, ev); } catch (err) { recordError(err, runtime.phase); }
            }
          }
        }
        break;
      }
      if (!ev.bubbles) break;
      node = node.parentNode;
    }
    return !ev.defaultPrevented;
  }
}

class TextNode extends NodeBase {
  constructor(text, doc) {
    super(3, doc);
    this._text = String(text ?? '');
    this.nodeName = '#text';
  }
  get nodeValue() { return this._text; }
  set nodeValue(v) { this._text = String(v ?? ''); }
  get data() { return this._text; }
  set data(v) { this._text = String(v ?? ''); }
}

class DocumentFragment extends NodeBase {
  constructor(doc) { super(11, doc); this.nodeName = '#document-fragment'; }
}

function matchesCompound(el, compound) {
  if (!el || el.nodeType !== 1) return false;
  let text = compound.trim();
  if (!text) return false;
  // Pseudo classes handled separately so nested :not(...) selectors stay intact.
  const pseudos = [];
  text = text.replace(/:([a-zA-Z-]+)\(([^()]*)\)/g, (m, name, arg) => {
    pseudos.push({ name: name.toLowerCase(), arg });
    return '';
  });
  text = text.replace(/:([a-zA-Z-]+)/g, (m, name) => {
    pseudos.push({ name: name.toLowerCase(), arg: null });
    return '';
  });
  const tagMatch = text.match(/^[a-zA-Z][\w-]*|^\*/);
  if (tagMatch) {
    if (tagMatch[0] !== '*' && el.tagName.toLowerCase() !== tagMatch[0].toLowerCase()) return false;
    text = text.slice(tagMatch[0].length);
  }
  while (text.length) {
    if (text[0] === '#') {
      const m = text.match(/^#([\w-]+)/);
      if (!m) return false;
      if (el.getAttribute('id') !== m[1]) return false;
      text = text.slice(m[0].length);
    } else if (text[0] === '.') {
      const m = text.match(/^\.([\w-]+)/);
      if (!m) return false;
      const classes = (el.getAttribute('class') || '').split(/\s+/).filter(Boolean);
      if (!classes.includes(m[1])) return false;
      text = text.slice(m[0].length);
    } else if (text[0] === '[') {
      let end = -1;
      let quote = '';
      for (let i = 1; i < text.length; i++) {
        const ch = text[i];
        if (quote) { if (ch === quote) quote = ''; }
        else if (ch === '"' || ch === "'") quote = ch;
        else if (ch === ']') { end = i; break; }
      }
      if (end < 0) return false;
      const body = text.slice(1, end).trim();
      const am = body.match(/^([^\s~|^$*!=]+)\s*(?:([~|^$*]?=)\s*(?:"([^"]*)"|'([^']*)'|([^\s\]]+)))?$/);
      if (!am) return false;
      const attr = am[1].toLowerCase();
      const actual = el.getAttribute(attr);
      if (!am[2]) {
        if (actual === null) return false;
      } else {
        const expected = am[3] !== undefined ? am[3] : (am[4] !== undefined ? am[4] : (am[5] !== undefined ? am[5] : ''));
        if (actual === null) return false;
        if (am[2] === '=' && actual !== expected) return false;
        if (am[2] === '^=' && !actual.startsWith(expected)) return false;
        if (am[2] === '$=' && !actual.endsWith(expected)) return false;
        if (am[2] === '*=' && !actual.includes(expected)) return false;
        if (am[2] === '~=' && !actual.split(/\s+/).includes(expected)) return false;
        if (am[2] === '|=' && actual !== expected && !actual.startsWith(expected + '-')) return false;
      }
      text = text.slice(end + 1);
    } else {
      return false;
    }
  }
  for (const ps of pseudos) {
    if (ps.name === 'not') {
      if (matchesCompound(el, ps.arg || '')) return false;
    } else if (ps.name === 'first-child') {
      if (el.previousElementSibling) return false;
    } else if (ps.name === 'last-child') {
      if (el.nextElementSibling) return false;
    } else if (ps.name === 'nth-child') {
      const parent = el.parentElement;
      if (!parent) return false;
      const idx = parent.children.indexOf(el) + 1;
      const n = parseInt(ps.arg || '0', 10);
      if (idx !== n) return false;
    } else if (ps.name === 'nth-of-type') {
      const parent = el.parentElement;
      if (!parent) return false;
      const same = parent.children.filter((c) => c.tagName === el.tagName);
      const idx = same.indexOf(el) + 1;
      const n = parseInt(ps.arg || '0', 10);
      if (idx !== n) return false;
    } else if (ps.name === 'checked') {
      if (!el.checked) return false;
    } else if (ps.name === 'disabled') {
      if (!el.disabled) return false;
    } else if (ps.name === 'enabled') {
      if (el.disabled) return false;
    } else if (ps.name === 'hover' || ps.name === 'focus' || ps.name === 'active' || ps.name === 'visited') {
      return false;
    }
  }
  return true;
}

function parseComplexSelector(selector) {
  const tokens = [];
  let buf = '';
  let depth = 0;
  let quote = '';
  let pendingSpace = false;
  const flush = () => {
    if (buf.trim()) tokens.push({ type: 'compound', text: buf.trim() });
    buf = '';
  };
  const s = String(selector || '').trim();
  for (let i = 0; i < s.length; i++) {
    const ch = s[i];
    if (quote) {
      buf += ch;
      if (ch === quote) quote = '';
      continue;
    }
    if (ch === '"' || ch === "'") { quote = ch; buf += ch; continue; }
    if (ch === '[' || ch === '(') { depth += 1; buf += ch; continue; }
    if (ch === ']' || ch === ')') { depth = Math.max(0, depth - 1); buf += ch; continue; }
    if (depth === 0 && /\s/.test(ch)) {
      flush();
      pendingSpace = tokens.length > 0;
      continue;
    }
    if (depth === 0 && ch === '>') {
      flush();
      if (pendingSpace && tokens.length && tokens[tokens.length - 1].type === 'comb') tokens.pop();
      tokens.push({ type: 'comb', value: '>' });
      pendingSpace = false;
      continue;
    }
    if (pendingSpace && tokens.length && tokens[tokens.length - 1].type !== 'comb') {
      tokens.push({ type: 'comb', value: ' ' });
    }
    pendingSpace = false;
    buf += ch;
  }
  flush();
  while (tokens.length && tokens[tokens.length - 1].type === 'comb') tokens.pop();
  return tokens;
}

function matchesComplex(el, tokens) {
  if (!tokens.length || tokens[tokens.length - 1].type !== 'compound') return false;
  let idx = tokens.length - 1;
  if (!matchesCompound(el, tokens[idx].text)) return false;
  idx -= 1;
  let current = el;
  while (idx >= 0) {
    const comb = tokens[idx];
    idx -= 1;
    if (!comb || comb.type !== 'comb') return false;
    const comp = tokens[idx];
    idx -= 1;
    if (!comp || comp.type !== 'compound') return false;
    if (comb.value === '>') {
      current = current.parentElement;
      if (!current || !matchesCompound(current, comp.text)) return false;
    } else {
      let anc = current.parentElement;
      let found = null;
      while (anc) {
        if (matchesCompound(anc, comp.text)) { found = anc; break; }
        anc = anc.parentElement;
      }
      if (!found) return false;
      current = found;
    }
  }
  return true;
}

function splitSelectorList(selector) {
  const parts = [];
  let buf = '';
  let depth = 0;
  let quote = '';
  for (const ch of String(selector || '')) {
    if (quote) { buf += ch; if (ch === quote) quote = ''; continue; }
    if (ch === '"' || ch === "'") { quote = ch; buf += ch; continue; }
    if (ch === '[' || ch === '(') depth += 1;
    if (ch === ']' || ch === ')') depth = Math.max(0, depth - 1);
    if (ch === ',' && depth === 0) { parts.push(buf); buf = ''; continue; }
    buf += ch;
  }
  if (buf.trim()) parts.push(buf);
  return parts;
}

function matchesSelector(el, selector) {
  return splitSelectorList(selector).some((part) => matchesComplex(el, parseComplexSelector(part)));
}

function collectElements(root, includeRoot) {
  const out = [];
  const walk = (node, isRoot) => {
    if (!node) return;
    if (node.nodeType === 1 && (!isRoot || includeRoot)) out.push(node);
    for (const child of node._children || []) walk(child, false);
  };
  walk(root, true);
  return out;
}

function queryAll(root, selector) {
  const list = splitSelectorList(selector);
  const all = collectElements(root, root.nodeType === 9);
  const seen = new Set();
  const out = [];
  for (const el of all) {
    if (seen.has(el)) continue;
    if (list.some((part) => matchesComplex(el, parseComplexSelector(part)))) {
      seen.add(el);
      out.push(el);
    }
  }
  return out;
}

function serializeNode(node) {
  if (!node) return '';
  if (node.nodeType === 3) {
    if (node.parentNode && node.parentNode.nodeType === 1 && ['SCRIPT', 'STYLE'].includes(node.parentNode.tagName)) return node._text || '';
    return escapeHtml(node._text || '');
  }
  if (node.nodeType !== 1) return '';
  const tag = node.tagName.toLowerCase();
  let attrs = '';
  for (const [name, value] of node._attrs.entries()) attrs += ` ${name}="${String(value).replace(/"/g, '&quot;')}"`;
  if (VOID_TAGS.has(tag)) return `<${tag}${attrs}>`;
  return `<${tag}${attrs}>${node._children.map(serializeNode).join('')}</${tag}>`;
}

function parseFragmentInto(parent, html, doc) {
  const stack = [parent];
  let i = 0;
  const text = String(html || '');
  const appendText = (value) => {
    if (!value) return;
    stack[stack.length - 1].appendChild(doc.createTextNode(decodeEntities(value)));
  };
  while (i < text.length) {
    const lt = text.indexOf('<', i);
    if (lt < 0) { appendText(text.slice(i)); break; }
    if (lt > i) appendText(text.slice(i, lt));
    if (text.startsWith('<!--', lt)) {
      const end = text.indexOf('-->', lt + 4);
      i = end < 0 ? text.length : end + 3;
      continue;
    }
    if (text.startsWith('<!', lt) || text.startsWith('<?', lt)) {
      const end = text.indexOf('>', lt);
      i = end < 0 ? text.length : end + 1;
      continue;
    }
    if (text[lt + 1] === '/') {
      const end = text.indexOf('>', lt);
      const tag = text.slice(lt + 2, end < 0 ? text.length : end).trim().toLowerCase();
      for (let k = stack.length - 1; k > 0; k--) {
        if (stack[k].nodeType === 1 && stack[k].tagName.toLowerCase() === tag) { stack.length = k; break; }
      }
      i = end < 0 ? text.length : end + 1;
      continue;
    }
    let j = lt + 1;
    let quote = '';
    while (j < text.length) {
      const ch = text[j];
      if (quote) { if (ch === quote) quote = ''; }
      else if (ch === '"' || ch === "'") quote = ch;
      else if (ch === '>') break;
      j += 1;
    }
    const raw = text.slice(lt + 1, j);
    const selfClose = /\/\s*$/.test(raw);
    const inner = raw.replace(/\/\s*$/, '');
    const m = inner.match(/^([^\s/>]+)([\s\S]*)$/);
    i = j + 1;
    if (!m) continue;
    const tag = m[1].toLowerCase();
    if (tag.startsWith('!')) continue;
    const el = doc.createElement(tag);
    el._attrs = parseAttributes(m[2] || '');
    stack[stack.length - 1].appendChild(el);
    if (RAW_TAGS.has(tag)) {
      const closeRe = new RegExp('</' + tag + '\\s*>', 'i');
      const rest = text.slice(i);
      const cm = closeRe.exec(rest);
      const rawText = cm ? rest.slice(0, cm.index) : rest;
      if (rawText) {
        const content = (tag === 'textarea' || tag === 'title') ? decodeEntities(rawText) : rawText;
        el.appendChild(doc.createTextNode(content));
      }
      i = cm ? i + cm.index + cm[0].length : text.length;
      continue;
    }
    if (!VOID_TAGS.has(tag) && !selfClose) stack.push(el);
  }
}

function makeClassList(el) {
  const list = () => (el.getAttribute('class') || '').split(/\s+/).filter(Boolean);
  const save = (arr) => el.setAttribute('class', arr.join(' '));
  return {
    get length() { return list().length; },
    get value() { return el.getAttribute('class') || ''; },
    contains(cls) { return list().includes(String(cls)); },
    add(...classes) { const a = list(); for (const c of classes) { const s = String(c); if (s && !a.includes(s)) a.push(s); } save(a); },
    remove(...classes) { const rm = classes.map(String); save(list().filter((c) => !rm.includes(c))); },
    toggle(cls, force) {
      const s = String(cls);
      const a = list();
      const has = a.includes(s);
      const want = force === undefined ? !has : !!force;
      if (want && !has) a.push(s);
      if (!want && has) a.splice(a.indexOf(s), 1);
      save(a);
      return want;
    },
    replace(a1, a2) { const a = list(); const i = a.indexOf(String(a1)); if (i < 0) return false; a[i] = String(a2); save(a); return true; },
    item(i) { return list()[i] || null; },
    forEach(fn) { list().forEach(fn); },
    toString() { return el.getAttribute('class') || ''; },
    [Symbol.iterator]() { return list()[Symbol.iterator](); },
  };
}

function makeStyle(el) {
  if (el._styleObj) return el._styleObj;
  const declared = parseStyleText(el.getAttribute('style') || '');
  const obj = {
    _declared: declared,
    setProperty(name, value) { declared[String(name).toLowerCase()] = String(value); },
    removeProperty(name) { delete declared[String(name).toLowerCase()]; },
    getPropertyValue(name) { return declared[String(name).toLowerCase()] || ''; },
    get cssText() { return Object.entries(declared).map(([k, v]) => `${k}: ${v}`).join('; '); },
    set cssText(value) {
      for (const k of Object.keys(declared)) delete declared[k];
      Object.assign(declared, parseStyleText(value));
    },
  };
  return new Proxy(obj, {
    get(target, prop) {
      if (prop in target) return target[prop];
      if (typeof prop !== 'string') return undefined;
      const key = camelToKebab(prop);
      return declared[key] !== undefined ? declared[key] : '';
    },
    set(target, prop, value) {
      if (prop === 'cssText') { target.cssText = value; return true; }
      if (typeof prop === 'string') declared[camelToKebab(prop)] = String(value);
      return true;
    },
  });
}

function makeDataset(el) {
  if (el._datasetObj) return el._datasetObj;
  return new Proxy({}, {
    get(_, prop) {
      if (typeof prop !== 'string') return undefined;
      const attr = 'data-' + camelToKebab(prop);
      const value = el.getAttribute(attr);
      return value === null ? undefined : value;
    },
    set(_, prop, value) { if (typeof prop === 'string') el.setAttribute('data-' + camelToKebab(prop), String(value)); return true; },
    deleteProperty(_, prop) { if (typeof prop === 'string') el.removeAttribute('data-' + camelToKebab(prop)); return true; },
    has(_, prop) { return typeof prop === 'string' && el.hasAttribute('data-' + camelToKebab(prop)); },
  });
}

function isVisibleFallback(el) {
  let cur = el;
  while (cur && cur.nodeType === 1) {
    if (cur.hasAttribute('hidden')) return false;
    if (cur.hasAttribute('aria-hidden') && cur.getAttribute('aria-hidden') === 'true') return false;
    const style = cur.style;
    if (style && (style.display === 'none' || style.visibility === 'hidden')) return false;
    if (cur.tagName === 'TEMPLATE') return false;
    cur = cur.parentNode;
  }
  return true;
}

class Element extends NodeBase {
  constructor(tag, doc) {
    super(1, doc);
    this.tagName = String(tag).toUpperCase();
    this.nodeName = this.tagName;
    this._attrs = new Map();
    this._value = undefined;
    this._checked = undefined;
    this._selectedIndex = undefined;
  }
  get id() { return this.getAttribute('id') || ''; }
  set id(v) { this.setAttribute('id', v); }
  get className() { return this.getAttribute('class') || ''; }
  set className(v) { this.setAttribute('class', v); }
  get classList() { if (!this._classList) this._classList = makeClassList(this); return this._classList; }
  get style() { if (!this._styleObj) this._styleObj = makeStyle(this); return this._styleObj; }
  set style(v) { this._styleObj = makeStyle(this); this._styleObj.cssText = String(v || ''); }
  get dataset() { if (!this._datasetObj) this._datasetObj = makeDataset(this); return this._datasetObj; }
  getAttribute(name) { const k = String(name).toLowerCase(); return this._attrs.has(k) ? this._attrs.get(k) : null; }
  setAttribute(name, value) { this._attrs.set(String(name).toLowerCase(), String(value)); }
  removeAttribute(name) { this._attrs.delete(String(name).toLowerCase()); }
  hasAttribute(name) { return this._attrs.has(String(name).toLowerCase()); }
  toggleAttribute(name, force) {
    const has = this.hasAttribute(name);
    const want = force === undefined ? !has : !!force;
    if (want) this.setAttribute(name, '');
    else this.removeAttribute(name);
    return want;
  }
  get attributes() { return Array.from(this._attrs.entries()).map(([name, value]) => ({ name, value })); }
  get value() {
    if (this.tagName === 'SELECT') {
      const opts = this.options;
      const idx = this._selectedIndex !== undefined ? this._selectedIndex : 0;
      const opt = opts[idx];
      return opt ? (opt.getAttribute('value') !== null ? opt.getAttribute('value') : opt.textContent) : '';
    }
    if (this.tagName === 'TEXTAREA') return this._value !== undefined ? this._value : this.textContent;
    if (this._value !== undefined) return this._value;
    const v = this.getAttribute('value');
    return v === null ? '' : v;
  }
  set value(v) {
    if (this.tagName === 'SELECT') {
      const opts = this.options;
      const wanted = String(v);
      const idx = opts.findIndex((o) => (o.getAttribute('value') !== null ? o.getAttribute('value') : o.textContent) === wanted);
      if (idx >= 0) this._selectedIndex = idx;
      return;
    }
    this._value = String(v ?? '');
    if (this.tagName === 'INPUT') this._attrs.set('value', String(v ?? ''));
  }
  get checked() { return this._checked !== undefined ? this._checked : this.hasAttribute('checked'); }
  set checked(v) { this._checked = !!v; }
  get disabled() { return this.hasAttribute('disabled'); }
  set disabled(v) { if (v) this.setAttribute('disabled', ''); else this.removeAttribute('disabled'); }
  get readOnly() { return this.hasAttribute('readonly'); }
  set readOnly(v) { if (v) this.setAttribute('readonly', ''); else this.removeAttribute('readonly'); }
  get type() {
    const t = this.getAttribute('type');
    if (t !== null) return t.toLowerCase();
    if (this.tagName === 'BUTTON') return 'submit';
    if (this.tagName === 'INPUT') return 'text';
    return '';
  }
  set type(v) { this.setAttribute('type', v); }
  get href() { return this.getAttribute('href') || ''; }
  set href(v) { this.setAttribute('href', v); }
  get src() { return this.getAttribute('src') || ''; }
  set src(v) { this.setAttribute('src', v); }
  get name() { return this.getAttribute('name') || ''; }
  set name(v) { this.setAttribute('name', v); }
  get placeholder() { return this.getAttribute('placeholder') || ''; }
  set placeholder(v) { this.setAttribute('placeholder', v); }
  get title() { return this.getAttribute('title') || ''; }
  set title(v) { this.setAttribute('title', v); }
  get alt() { return this.getAttribute('alt') || ''; }
  set alt(v) { this.setAttribute('alt', v); }
  get action() { return this.getAttribute('action') || ''; }
  set action(v) { this.setAttribute('action', v); }
  get method() { return (this.getAttribute('method') || 'get').toLowerCase(); }
  set method(v) { this.setAttribute('method', v); }
  get options() { return this.tagName === 'SELECT' ? this.querySelectorAll('option') : []; }
  get selectedIndex() { return this._selectedIndex !== undefined ? this._selectedIndex : 0; }
  set selectedIndex(v) { this._selectedIndex = Math.max(0, parseInt(v, 10) || 0); }
  get text() { return this.textContent; }
  set text(v) { this.textContent = v; }
  get innerHTML() { return this._children.map(serializeNode).join(''); }
  set innerHTML(html) {
    for (const c of this._children) c.parentNode = null;
    this._children = [];
    parseFragmentInto(this, String(html ?? ''), this.ownerDocument);
  }
  get outerHTML() { return serializeNode(this); }
  querySelector(selector) { return queryAll(this, selector)[0] || null; }
  querySelectorAll(selector) { return queryAll(this, selector); }
  getElementsByTagName(tag) { return queryAll(this, String(tag)); }
  getElementsByClassName(cls) { return queryAll(this, '.' + String(cls).trim().split(/\s+/).join('.')); }
  matches(selector) { return matchesSelector(this, selector); }
  closest(selector) {
    let cur = this;
    while (cur && cur.nodeType === 1) {
      if (matchesSelector(cur, selector)) return cur;
      cur = cur.parentNode;
    }
    return null;
  }
  focus() { this.dispatchEvent(makeEvent('focus', { bubbles: false })); }
  blur() { this.dispatchEvent(makeEvent('blur', { bubbles: false })); }
  scrollIntoView() {}
  getBoundingClientRect() { return { width: 0, height: 0, top: 0, left: 0, right: 0, bottom: 0, x: 0, y: 0 }; }
  getClientRects() { return []; }
  get offsetWidth() { return 0; }
  get offsetHeight() { return 0; }
  get clientWidth() { return 0; }
  get clientHeight() { return 0; }
  get scrollWidth() { return 0; }
  get scrollHeight() { return 0; }
  click() {
    if (this.disabled) return;
    const ev = makeEvent('click', { bubbles: true, cancelable: true });
    this.dispatchEvent(ev);
    if (this.tagName === 'INPUT' && this.type === 'checkbox') this.checked = !this.checked;
    if (this.tagName === 'INPUT' && this.type === 'radio') this.checked = true;
    if (!ev.defaultPrevented) {
      if ((this.tagName === 'BUTTON' && this.type === 'submit') || (this.tagName === 'INPUT' && this.type === 'submit')) {
        const form = this.closest('form');
        if (form) form._submitFrom(this);
      }
      if (this.tagName === 'A' && this.href && !this.href.startsWith('#')) runtime.navigations.push(this.href);
    }
  }
  _submitFrom() {
    const ev = makeEvent('submit', { bubbles: true, cancelable: true });
    this.dispatchEvent(ev);
    if (!ev.defaultPrevented) runtime.formSubmits.push(this.getAttribute('action') || '');
  }
  requestSubmit(submitter) { this._submitFrom(submitter || this); }
  submit() { this._submitFrom(this); }
  reset() {
    for (const el of this.querySelectorAll('input, textarea, select')) {
      if (el.tagName === 'SELECT') el.selectedIndex = 0;
      else if (el.tagName === 'INPUT' && ['checkbox', 'radio'].includes(el.type)) el.checked = el.hasAttribute('checked');
      else el.value = el.getAttribute('value') || '';
    }
  }
  getContext() { return null; }
  play() { return Promise.resolve(); }
  pause() {}
  load() {}
}

class Document extends NodeBase {
  constructor() {
    super(9, null);
    this.ownerDocument = this;
    this.nodeName = '#document';
    this.readyState = 'complete';
    this.cookie = '';
    this._documentElement = null;
    this._head = null;
    this._body = null;
    this._title = '';
    this._window = null;
  }
  get documentElement() { return this._documentElement; }
  set documentElement(v) { this._documentElement = v; }
  get head() { return this._head; }
  set head(v) { this._head = v; }
  get body() { return this._body; }
  set body(v) { this._body = v; }
  get defaultView() { return this._window; }
  set defaultView(v) { this._window = v; }
  get location() { return this._window ? this._window.location : { href: '/' }; }
  set location(v) { if (this._window) this._window.location.href = String(v); }
  get URL() { return this.location.href; }
  createElement(tag) { return new Element(String(tag), this); }
  createElementNS(ns, tag) { return new Element(String(tag), this); }
  createTextNode(text) { return new TextNode(text, this); }
  createDocumentFragment() { return new DocumentFragment(this); }
  createComment(text) { const n = new TextNode(text, this); n.nodeType = 8; return n; }
  getElementById(id) {
    const target = String(id);
    return collectElements(this, true).find((el) => el.getAttribute('id') === target) || null;
  }
  querySelector(selector) { return queryAll(this, selector)[0] || null; }
  querySelectorAll(selector) { return queryAll(this, selector); }
  getElementsByTagName(tag) { return queryAll(this, String(tag)); }
  getElementsByClassName(cls) { return queryAll(this, '.' + String(cls).trim().split(/\s+/).join('.')); }
  getElementsByName(name) { return queryAll(this, `[name="${String(name).replace(/"/g, '\\"')}"]`); }
  write(html) { if (this.body) parseFragmentInto(this.body, String(html), this); }
  writeln(html) { this.write(String(html) + '\n'); }
  get title() {
    const t = collectElements(this, true).find((el) => el.tagName === 'TITLE');
    return t ? t.textContent : (this._title || '');
  }
  set title(v) {
    this._title = String(v);
    let t = collectElements(this, true).find((el) => el.tagName === 'TITLE');
    if (!t && this.head) { t = this.createElement('title'); this.head.appendChild(t); }
    if (t) t.textContent = String(v);
  }
  hasFocus() { return true; }
  execCommand() { return false; }
}

function parseDocument(html) {
  const doc = new Document();
  parseFragmentInto(doc, html, doc);
  let htmlEl = doc._children.find((c) => c.nodeType === 1 && c.tagName === 'HTML');
  if (!htmlEl) {
    htmlEl = doc.createElement('html');
    const old = doc._children.slice();
    doc._children = [];
    doc.appendChild(htmlEl);
    const head = doc.createElement('head');
    const body = doc.createElement('body');
    htmlEl.appendChild(head);
    htmlEl.appendChild(body);
    for (const node of old) {
      node.parentNode = null;
      if (node.nodeType === 1 && node.tagName === 'HEAD') {
        for (const c of node._children.slice()) head.appendChild(c);
      } else if (node.nodeType === 1 && node.tagName === 'BODY') {
        for (const c of node._children.slice()) body.appendChild(c);
      } else if (node.nodeType === 1 && ['TITLE', 'META', 'LINK', 'STYLE', 'BASE'].includes(node.tagName)) {
        head.appendChild(node);
      } else {
        body.appendChild(node);
      }
    }
  } else {
    for (const node of doc._children) if (node !== htmlEl) node.parentNode = null;
    doc._children = [htmlEl];
    htmlEl.parentNode = doc;
  }
  doc._documentElement = htmlEl;
  let head = htmlEl._children.find((c) => c.nodeType === 1 && c.tagName === 'HEAD');
  let body = htmlEl._children.find((c) => c.nodeType === 1 && c.tagName === 'BODY');
  if (!head) { head = doc.createElement('head'); htmlEl.insertBefore(head, htmlEl.firstChild); }
  if (!body) { body = doc.createElement('body'); htmlEl.appendChild(body); }
  doc._head = head;
  doc._body = body;
  return doc;
}

function resolveRel(pageRel, ref) {
  let clean = String(ref || '').split('#')[0].split('?')[0].trim();
  if (!clean) return pageRel;
  if (/^https?:/i.test(clean) || clean.startsWith('//')) return clean;
  try { clean = decodeURIComponent(clean); } catch (e) {}
  const base = pageRel.includes('/') ? pageRel.slice(0, pageRel.lastIndexOf('/') + 1) : '';
  let resolved = clean.startsWith('/') ? clean.slice(1) : path.posix.normalize(base + clean);
  if (resolved.endsWith('/')) resolved += 'index.html';
  return resolved.replace(/^\.\//, '');
}

function createStorage() {
  const map = new Map();
  return {
    getItem(k) { const key = String(k); return map.has(key) ? map.get(key) : null; },
    setItem(k, v) { map.set(String(k), String(v)); },
    removeItem(k) { map.delete(String(k)); },
    clear() { map.clear(); },
    key(i) { const keys = Array.from(map.keys()); return i >= 0 && i < keys.length ? keys[i] : null; },
    get length() { return map.size; },
  };
}

function createEnvironment(pageRel, html) {
  const doc = parseDocument(html);
  const winListeners = new Map();
  let currentHref = pageRel === ENTRY ? '/' : '/' + pageRel;
  const navigateTo = (u) => {
    const raw = String(u ?? '');
    currentHref = raw;
    if (!runtime.active) return;
    if (!raw || raw.startsWith('#') || /^(?:https?:)?\/\//i.test(raw) || /^(?:mailto:|tel:|javascript:|data:)/i.test(raw)) return;
    const rel = resolveRel(pageRel, raw);
    if (PAGE_DATA.pages[rel] === undefined) {
      runtime.errors.push({
        code: 'browser_http_error',
        path: rel,
        message: `استجابة HTTP 404 من الموقع عند الانتقال إلى ${rel}.`,
        phase: runtime.phase,
      });
    }
  };
  const location = {
    get href() { return currentHref; },
    set href(v) { navigateTo(v); },
    get pathname() { return String(currentHref).split(/[?#]/)[0]; },
    search: '', hash: '', origin: 'http://localhost', protocol: 'http:', host: 'localhost',
    assign(u) { navigateTo(u); },
    replace(u) { navigateTo(u); },
    reload() {},
    toString() { return currentHref; },
  };
  const pageDir = pageRel.includes('/') ? pageRel.slice(0, pageRel.lastIndexOf('/') + 1) : '';
  const sandbox = {
    console: {
      log() {}, info() {}, warn() {}, debug() {}, trace() {}, dir() {}, table() {}, group() {}, groupEnd() {},
      error(...args) {
        const message = args.map((a) => {
          if (typeof a === 'string') return a;
          if (a instanceof Error) return errMessage(a);
          try { return JSON.stringify(a); } catch (e) { return String(a); }
        }).join(' ');
        recordConsoleError(message);
      },
    },
    document: doc,
    location,
    navigator: { userAgent: 'EthosDOMProbe/1.0', language: 'ar', languages: ['ar', 'en'], platform: 'linux', onLine: true, cookieEnabled: true },
    localStorage: createStorage(),
    sessionStorage: createStorage(),
    innerWidth: VIEWPORT_WIDTH, innerHeight: 844, outerWidth: VIEWPORT_WIDTH, outerHeight: 844,
    devicePixelRatio: 1, scrollX: 0, scrollY: 0, pageXOffset: 0, pageYOffset: 0,
    screen: { width: VIEWPORT_WIDTH, height: 844, availWidth: VIEWPORT_WIDTH, availHeight: 844 },
    setTimeout(fn, ms) {
      if (typeof fn !== 'function') return 0;
      const id = runtime.nextTimer++;
      runtime.timers.push({ id, fn, ms: Number(ms) || 0, raf: false });
      return id;
    },
    clearTimeout(id) { runtime.timers = runtime.timers.filter((t) => t.id !== id); },
    setInterval() { return 0; },
    clearInterval() {},
    requestAnimationFrame(fn) {
      if (typeof fn !== 'function') return 0;
      const id = runtime.nextTimer++;
      runtime.timers.push({ id, fn, ms: 0, raf: true });
      return id;
    },
    cancelAnimationFrame(id) { runtime.timers = runtime.timers.filter((t) => t.id !== id); },
    queueMicrotask(fn) { if (typeof fn === 'function') Promise.resolve().then(fn).catch((err) => recordError(err, runtime.phase)); },
    fetch(url) {
      const raw = String(url || '');
      const target = raw.split('#')[0].split('?')[0];
      let rel = target.startsWith('/') ? target.slice(1) : path.posix.normalize(pageDir + target);
      rel = rel.replace(/^\.\//, '');
      let bodyText;
      if (PAGE_DATA.data[rel] !== undefined) bodyText = PAGE_DATA.data[rel];
      else if (PAGE_DATA.pages[rel] !== undefined) bodyText = PAGE_DATA.pages[rel];
      else if (PAGE_DATA.scripts[rel] !== undefined) bodyText = PAGE_DATA.scripts[rel];
      else if (PAGE_DATA.styles[rel] !== undefined) bodyText = PAGE_DATA.styles[rel];
      if (bodyText !== undefined) {
        const resp = {
          ok: true, status: 200, statusText: 'OK', url: raw,
          headers: { get: () => null },
          json: () => Promise.resolve().then(() => JSON.parse(bodyText)),
          text: () => Promise.resolve(bodyText),
          clone() { return resp; },
        };
        return Promise.resolve(resp);
      }
      const missing = {
        ok: false, status: 404, statusText: 'Not Found', url: raw,
        headers: { get: () => null },
        json: () => Promise.reject(new Error('HTTP 404: ' + rel)),
        text: () => Promise.resolve(''),
        clone() { return missing; },
      };
      return Promise.resolve(missing);
    },
    alert() {}, confirm() { return true; }, prompt() { return ''; },
    getComputedStyle(el) {
      const declared = (el && el.style && el.style._declared) || {};
      const base = {
        display: el && el.tagName === 'SCRIPT' ? 'none' : 'block',
        visibility: 'visible',
        position: 'static',
        overflowX: declared['overflow-x'] || 'visible',
        ...declared,
      };
      return {
        ...base,
        getPropertyValue(name) { return base[String(name).toLowerCase()] || ''; },
      };
    },
    matchMedia(query) {
      return { matches: false, media: String(query), addEventListener() {}, removeEventListener() {}, addListener() {}, removeListener() {} };
    },
    addEventListener(type, fn, opts) { addToMap(winListeners, type, fn, opts); },
    removeEventListener(type, fn) { removeFromMap(winListeners, type, fn); },
    dispatchEvent(ev) {
      const list = winListeners.get(ev.type);
      if (list) {
        for (const entry of list.slice()) {
          if (entry.once) removeFromMap(winListeners, ev.type, entry.fn);
          try { entry.fn.call(sandbox, ev); } catch (err) { recordError(err, runtime.phase); }
        }
      }
      return true;
    },
    scrollTo() {}, scrollBy() {}, open() { return null; }, close() {}, focus() {}, blur() {}, print() {},
    performance: { now: () => Date.now() },
    URL, URLSearchParams,
    Event: class Event { constructor(type, opts = {}) { Object.assign(this, makeEvent(type, opts)); } },
    CustomEvent: class CustomEvent { constructor(type, opts = {}) { Object.assign(this, makeEvent(type, opts)); this.detail = opts.detail; } },
    HTMLElement: Element, Element, Node: NodeBase, Document,
    Image: class Image { constructor() { return doc.createElement('img'); } },
    Audio: class Audio { constructor(src) { this.src = src || ''; } play() { return Promise.resolve(); } pause() {} },
    IntersectionObserver: class IntersectionObserver { constructor(cb) { this.cb = cb; } observe() {} unobserve() {} disconnect() {} },
    MutationObserver: class MutationObserver { constructor(cb) { this.cb = cb; } observe() {} disconnect() {} takeRecords() { return []; } },
    ResizeObserver: class ResizeObserver { constructor(cb) { this.cb = cb; } observe() {} unobserve() {} disconnect() {} },
    FormData: class FormData {
      constructor(form) {
        this._m = new Map();
        if (form && typeof form.querySelectorAll === 'function') {
          for (const el of form.querySelectorAll('input, select, textarea')) {
            if (el.name && !el.disabled) this._m.set(el.name, el.value);
          }
        }
      }
      append(k, v) { const key = String(k); if (!this._m.has(key)) this._m.set(key, []); this._m.get(key).push(String(v)); }
      set(k, v) { this._m.set(String(k), [String(v)]); }
      get(k) { const a = this._m.get(String(k)); return a && a.length ? a[0] : null; }
      getAll(k) { return (this._m.get(String(k)) || []).slice(); }
      has(k) { return this._m.has(String(k)); }
      delete(k) { this._m.delete(String(k)); }
      entries() { return this._m.entries(); }
      [Symbol.iterator]() { return this._m.entries(); }
    },
    atob: (s) => Buffer.from(String(s), 'base64').toString('binary'),
    btoa: (s) => Buffer.from(String(s), 'binary').toString('base64'),
    crypto: {
      getRandomValues(arr) { for (let i = 0; i < arr.length; i++) arr[i] = Math.floor(Math.random() * 256); return arr; },
      randomUUID: () => '00000000-0000-4000-8000-000000000000',
    },
  };
  sandbox.window = sandbox;
  sandbox.self = sandbox;
  sandbox.top = sandbox;
  sandbox.parent = sandbox;
  sandbox.frames = [sandbox];
  sandbox._winListeners = winListeners;
  const ctx = vm.createContext(sandbox);
  doc._window = sandbox;
  doc._ctx = ctx;
  doc.defaultView = sandbox;
  return { doc, sandbox, ctx, winListeners, location };
}

async function flushAsync() {
  for (let i = 0; i < 6; i++) await Promise.resolve();
  await new Promise((resolve) => setImmediate(resolve));
  for (let i = 0; i < 3; i++) await Promise.resolve();
}

async function runTimers() {
  let count = 0;
  while (runtime.timers.length && count < 30) {
    const timer = runtime.timers.shift();
    count += 1;
    try {
      if (timer.raf) timer.fn(Date.now());
      else timer.fn();
    } catch (err) {
      recordError(err, runtime.phase);
    }
    await flushAsync();
  }
}

async function loadPage(pageRel) {
  const html = PAGE_DATA.pages[pageRel] || '';
  const env = createEnvironment(pageRel, html);
  runtime.page = pageRel;
  runtime.phase = 'load';
  runtime.ctx = env.ctx;
  runtime.timers = [];
  runtime.navigations = [];
  runtime.formSubmits = [];
  runtime.active = true;
  const scripts = collectElements(env.doc, true).filter((el) => el.tagName === 'SCRIPT');
  for (const script of scripts) {
    const type = (script.getAttribute('type') || '').trim().toLowerCase();
    if (type === 'module') continue;
    if (type && !['text/javascript', 'application/javascript', 'application/ecmascript', 'text/ecmascript', ''].includes(type)) continue;
    const src = script.getAttribute('src');
    let code = '';
    let name = pageRel;
    if (src) {
      const target = resolveRel(pageRel, src);
      if (PAGE_DATA.scripts[target] === undefined) continue;
      code = PAGE_DATA.scripts[target];
      name = target;
    } else {
      code = script.textContent || '';
    }
    if (!code.trim()) continue;
    try {
      vm.runInContext(code, env.ctx, { filename: name });
    } catch (err) {
      recordError(err, 'load');
    }
    await flushAsync();
  }
  // DOMContentLoaded + load
  try { env.doc.dispatchEvent(makeEvent('DOMContentLoaded', { bubbles: true })); } catch (err) { recordError(err, 'load'); }
  try {
    const ev = makeEvent('load', { bubbles: false });
    const list = env.winListeners.get('load');
    if (list) {
      for (const entry of list.slice()) {
        if (entry.once) removeFromMap(env.winListeners, 'load', entry.fn);
        try { entry.fn.call(env.sandbox, ev); } catch (err) { recordError(err, 'load'); }
      }
    }
    if (typeof env.sandbox.onload === 'function') env.sandbox.onload(ev);
  } catch (err) {
    recordError(err, 'load');
  }
  await flushAsync();
  await runTimers();
  await flushAsync();
  runtime.active = false;
  return env;
}

function uniqueSelector(el) {
  if (el.id && /^[A-Za-z_][\w-]*$/.test(el.id) && el.ownerDocument && el.ownerDocument.getElementById(el.id) === el) return '#' + el.id;
  const tag = el.tagName.toLowerCase();
  for (const attr of ['name', 'type', 'aria-label', 'role', 'data-toggle']) {
    const v = el.getAttribute(attr);
    if (v !== null) {
      const sel = `${tag}[${attr}="${String(v).replace(/"/g, '\\"')}"]`;
      const all = queryAll(el.ownerDocument, sel);
      if (all.length === 1) return sel;
    }
  }
  const parts = [];
  let cur = el;
  while (cur && cur.nodeType === 1 && cur !== el.ownerDocument.body) {
    if (cur.id && /^[A-Za-z_][\w-]*$/.test(cur.id)) { parts.unshift('#' + cur.id); break; }
    let part = cur.tagName.toLowerCase();
    const parent = cur.parentNode;
    if (parent && parent.nodeType === 1) {
      const same = parent.children.filter((c) => c.tagName === cur.tagName);
      if (same.length > 1) part += `:nth-of-type(${same.indexOf(cur) + 1})`;
    }
    parts.unshift(part);
    cur = cur.parentNode;
  }
  return parts.join(' > ');
}

function collectRuntimeIssues() {
  const issues = [];
  const seen = new Set();
  for (const item of [...runtime.errors, ...runtime.consoleErrors]) {
    const key = `${item.code}|${item.path}|${item.message}`;
    if (seen.has(key)) continue;
    seen.add(key);
    issues.push(item);
  }
  return issues;
}

function computeA11y(doc) {
  const all = collectElements(doc, true);
  const images = all.filter((el) => el.tagName === 'IMG');
  const imagesMissingAlt = images.filter((el) => !el.hasAttribute('alt')).map((el) => el.getAttribute('src') || '').slice(0, 8);
  const controlsWithoutName = [];
  for (const el of queryAll(doc, 'button, a[href], [role="button"], input[type="button"], input[type="submit"]')) {
    if (!isVisibleFallback(el)) continue;
    const name = (el.getAttribute('aria-label') || el.getAttribute('title') || el.textContent.trim() || el.getAttribute('value') || el.getAttribute('alt') || '').trim();
    if (!name) controlsWithoutName.push(el.tagName.toLowerCase() + (el.id ? '#' + el.id : ''));
    if (controlsWithoutName.length >= 8) break;
  }
  const inputsWithoutLabel = [];
  const labels = all.filter((el) => el.tagName === 'LABEL');
  for (const el of queryAll(doc, 'input:not([type="hidden"]):not([type="submit"]):not([type="button"]):not([type="reset"]), textarea, select')) {
    if (!isVisibleFallback(el)) continue;
    let hasLabel = el.getAttribute('aria-label') || el.getAttribute('aria-labelledby') || el.getAttribute('placeholder') || el.getAttribute('title') || el.closest('label');
    if (!hasLabel && el.id) hasLabel = labels.find((l) => l.getAttribute('for') === el.id);
    if (!hasLabel) inputsWithoutLabel.push(el.tagName.toLowerCase() + (el.id ? '#' + el.id : ''));
    if (inputsWithoutLabel.length >= 8) break;
  }
  const root = doc.documentElement;
  return {
    lang: (root && root.getAttribute('lang')) || '',
    title: doc.title || '',
    images: images.length,
    images_missing_alt: imagesMissingAlt,
    controls_without_name: controlsWithoutName,
    inputs_without_label: inputsWithoutLabel,
    headings: all.filter((el) => /^H[1-6]$/.test(el.tagName)).length,
  };
}

function stripAtMedia(css) {
  let out = '';
  let i = 0;
  const text = String(css || '');
  while (i < text.length) {
    const idx = text.indexOf('@media', i);
    if (idx < 0) { out += text.slice(i); break; }
    out += text.slice(i, idx);
    const brace = text.indexOf('{', idx);
    if (brace < 0) break;
    let depth = 0;
    let j = brace;
    for (; j < text.length; j++) {
      if (text[j] === '{') depth += 1;
      else if (text[j] === '}') { depth -= 1; if (depth === 0) { j += 1; break; } }
    }
    i = j;
  }
  return out;
}

function cssPx(value) {
  const m = String(value || '').trim().match(/^(-?\d+(?:\.\d+)?)px$/i);
  return m ? parseFloat(m[1]) : null;
}

function parseDeclarations(body) {
  const decls = {};
  for (const part of String(body || '').split(';')) {
    const idx = part.indexOf(':');
    if (idx < 0) continue;
    decls[part.slice(0, idx).trim().toLowerCase()] = part.slice(idx + 1).trim();
  }
  return decls;
}

function maxWidthAllows(decls, threshold) {
  const mw = decls['max-width'];
  if (!mw) return false;
  const px = cssPx(mw);
  if (px !== null) return px <= threshold + 2;
  if (/%\s*$/.test(mw)) return parseFloat(mw) <= 100;
  return false;
}

function overflowFromCss(cssText, sourceRel) {
  const issues = [];
  const cleaned = stripAtMedia(String(cssText || '').replace(/\/\*[\s\S]*?\*\//g, ' '));
  const ruleRe = /([^{}]+)\{([^{}]*)\}/g;
  let m;
  while ((m = ruleRe.exec(cleaned))) {
    const selectors = m[1].trim();
    if (!selectors || selectors.startsWith('@')) continue;
    const decls = parseDeclarations(m[2]);
    const width = cssPx(decls['width']);
    const minWidth = cssPx(decls['min-width']);
    const widest = Math.max(width === null ? 0 : width, minWidth === null ? 0 : minWidth);
    if (!widest) continue;
    const targetsRoot = selectors.split(',').some((s) => /(^|[\s>+~])(html|body)([\s.:#[]|$)/i.test(s.trim()));
    const threshold = targetsRoot ? VIEWPORT_WIDTH + 2 : 600;
    if (widest <= threshold) continue;
    if (maxWidthAllows(decls, threshold)) continue;
    const ox = (decls['overflow-x'] || '').toLowerCase();
    if (!targetsRoot && ['auto', 'scroll', 'hidden', 'clip'].includes(ox)) continue;
    issues.push({
      code: 'layout_horizontal_overflow',
      path: sourceRel,
      message: `قاعدة CSS (${selectors.slice(0, 80)}) تفرض عرضاً ثابتاً ${Math.round(widest)}px أوسع من عرض الشاشة (${VIEWPORT_WIDTH}px) مما يسبب تمريراً أفقياً.`,
    });
    if (issues.length >= 5) break;
  }
  return issues;
}

function overflowFromDom(doc, pageRel) {
  const issues = [];
  for (const el of collectElements(doc, true)) {
    if (!['HTML', 'BODY'].includes(el.tagName) && !isVisibleFallback(el)) continue;
    if (el.tagName === 'HTML') continue;
    const style = el.style;
    const width = cssPx(style.width);
    const minWidth = cssPx(style.minWidth);
    const widest = Math.max(width === null ? 0 : width, minWidth === null ? 0 : minWidth);
    if (!widest) continue;
    const threshold = el.tagName === 'BODY' ? VIEWPORT_WIDTH + 2 : 600;
    if (widest <= threshold) continue;
    if (maxWidthAllows(style._declared || {}, threshold)) continue;
    let ancestorScrolls = false;
    let anc = el.parentElement;
    while (anc) {
      const ox = (anc.style && anc.style.overflowX) || '';
      if (['auto', 'scroll', 'hidden', 'clip'].includes(String(ox).toLowerCase())) { ancestorScrolls = true; break; }
      anc = anc.parentElement;
    }
    if (ancestorScrolls) continue;
    issues.push({
      code: 'layout_horizontal_overflow',
      path: pageRel,
      message: `العنصر <${el.tagName.toLowerCase()}${el.id ? '#' + el.id : ''}> يحمل عرضاً ثابتاً ${Math.round(widest)}px أوسع من شاشة الجوال (${VIEWPORT_WIDTH}px).`,
    });
    if (issues.length >= 5) break;
  }
  return issues;
}

function findInteractive(doc) {
  const visible = (el) => isVisibleFallback(el);
  const buttons = [];
  const seen = new Set();
  for (const el of queryAll(doc, 'button, [role="button"], input[type="button"], summary, [aria-expanded], [aria-haspopup], .menu-toggle, [data-toggle]')) {
    if (!visible(el) || el.disabled) continue;
    if (el.tagName === 'BUTTON' && el.type === 'submit' && el.closest('form')) continue;
    const sel = uniqueSelector(el);
    if (seen.has(sel)) continue;
    seen.add(sel);
    buttons.push({ selector: sel, aria_expanded: el.hasAttribute('aria-expanded'), text: (el.textContent || el.getAttribute('aria-label') || '').trim().slice(0, 60) });
    if (buttons.length >= 6) break;
  }
  const links = [];
  for (const el of queryAll(doc, 'a[href]')) {
    if (!visible(el)) continue;
    const href = el.getAttribute('href') || '';
    if (!href || href.startsWith('#') || /^(https?:|mailto:|tel:|javascript:)/i.test(href)) continue;
    const sel = uniqueSelector(el);
    if (links.some((l) => l.selector === sel)) continue;
    links.push({ selector: sel, href: href.slice(0, 160) });
    if (links.length >= 4) break;
  }
  const inputs = [];
  for (const el of queryAll(doc, 'input:not([type="hidden"]):not([type="submit"]):not([type="button"]):not([type="reset"]):not([type="file"]), textarea')) {
    if (!visible(el) || el.disabled || el.readOnly) continue;
    const sel = uniqueSelector(el);
    if (inputs.some((i) => i.selector === sel)) continue;
    inputs.push({ selector: sel, type: el.type || el.tagName.toLowerCase() });
    if (inputs.length >= 4) break;
  }
  const selects = [];
  for (const el of queryAll(doc, 'select')) {
    if (!visible(el) || el.disabled) continue;
    selects.push({ selector: uniqueSelector(el) });
    if (selects.length >= 2) break;
  }
  const forms = [];
  for (const form of queryAll(doc, 'form')) {
    if (!visible(form)) continue;
    const fields = [];
    for (const el of form.querySelectorAll('input:not([type="hidden"]):not([type="submit"]):not([type="button"]):not([type="reset"]):not([type="file"]), textarea')) {
      if (!visible(el) || el.disabled || el.readOnly) continue;
      const sel = uniqueSelector(el);
      if (fields.some((f) => f.selector === sel)) continue;
      fields.push({ selector: sel, type: el.type || el.tagName.toLowerCase() });
      if (fields.length >= 6) break;
    }
    let submit = '';
    const submitEl = form.querySelector('button[type="submit"], button:not([type]), input[type="submit"]');
    if (submitEl && visible(submitEl)) submit = uniqueSelector(submitEl);
    forms.push({ selector: uniqueSelector(form), fields, submit });
    if (forms.length >= 2) break;
  }
  return { buttons, links, inputs, selects, forms };
}

async function runInteraction(pageRel, phase, selector, action) {
  let env;
  try {
    env = await loadPage(pageRel);
  } catch (err) {
    return { ok: false, issues: [{ code: 'browser_page_error', path: pageRel, message: errMessage(err), phase }] };
  }
  const el = selector ? env.doc.querySelector(selector) : null;
  if (selector && !el) return { ok: false, skipped: true, issues: [] };
  runtime.active = true;
  runtime.phase = phase;
  runtime.page = pageRel;
  runtime.errors = [];
  runtime.consoleErrors = [];
  runtime.timers = [];
  let ok = true;
  try {
    action(env, el);
    await flushAsync();
    await runTimers();
    await flushAsync();
  } catch (err) {
    recordError(err, phase);
    ok = false;
  }
  const issues = collectRuntimeIssues();
  runtime.active = false;
  return { ok, issues, navigations: runtime.navigations.slice(), formSubmits: runtime.formSubmits.slice() };
}

async function main() {
  const pageRels = Object.keys(PAGE_DATA.pages);
  if (!pageRels.includes(ENTRY)) pageRels.unshift(ENTRY);
  const allIssues = [];
  const seenIssues = new Set();
  const addIssues = (items) => {
    for (const item of items || []) {
      const key = `${item.code}|${item.path}|${item.message}`;
      if (seenIssues.has(key)) continue;
      seenIssues.add(key);
      allIssues.push(item);
    }
  };
  const accessibility = {};
  const metrics = {};
  const warnings = [];
  const warningSeen = new Set();
  const addWarning = (w) => {
    const key = `${w.code}|${w.path}`;
    if (warningSeen.has(key)) return;
    warningSeen.add(key);
    warnings.push(w);
  };

  // 1) Load every page, capture runtime errors, a11y and overflow heuristics.
  for (const rel of pageRels) {
    let env;
    try {
      env = await loadPage(rel);
    } catch (err) {
      addIssues([{ code: 'browser_page_error', path: rel, message: errMessage(err), phase: 'load' }]);
      continue;
    }
    addIssues(collectRuntimeIssues());
    const a11y = computeA11y(env.doc);
    accessibility[rel] = a11y;
    if (!a11y.lang) addWarning({ code: 'a11y_missing_lang', path: rel, message: 'وسم <html> يفتقر إلى سمة lang لتحديد لغة الصفحة.' });
    if (!a11y.title) addWarning({ code: 'a11y_missing_title', path: rel, message: 'الصفحة تفتقر إلى عنوان <title> وصفي.' });
    if (a11y.images_missing_alt.length) addWarning({ code: 'a11y_image_missing_alt', path: rel, message: `صور بدون نص بديل alt: ${a11y.images_missing_alt.slice(0, 4).join(', ')}` });
    if (a11y.controls_without_name.length) addWarning({ code: 'a11y_control_without_name', path: rel, message: `أزرار أو روابط بدون اسم وصول: ${a11y.controls_without_name.slice(0, 4).join(', ')}` });
    if (a11y.inputs_without_label.length) addWarning({ code: 'a11y_input_without_label', path: rel, message: `حقول إدخال بدون تسمية أو aria-label: ${a11y.inputs_without_label.slice(0, 4).join(', ')}` });
    addIssues(overflowFromDom(env.doc, rel));
    for (const styleEl of collectElements(env.doc, true).filter((el) => el.tagName === 'STYLE')) {
      addIssues(overflowFromCss(styleEl.textContent, rel));
    }
    metrics[`node:${rel}`] = {
      title: env.doc.title || '',
      lang: a11y.lang,
      text_length: (env.doc.body ? env.doc.body.textContent : '').trim().length,
      links: queryAll(env.doc, 'a[href]').length,
      buttons: queryAll(env.doc, 'button').length,
      inputs: queryAll(env.doc, 'input, textarea, select').length,
      forms: queryAll(env.doc, 'form').length,
    };
  }
  for (const [rel, css] of Object.entries(PAGE_DATA.styles)) {
    addIssues(overflowFromCss(css, rel));
  }

  // 2) Exercise interactions on the entry page with a fresh page per action.
  const interactions = { clicks_tested: 0, forms_tested: 0, inputs_tested: 0, links_clicked: 0, menus_toggled: 0, skipped: 0 };
  let entryEnv;
  try {
    entryEnv = await loadPage(ENTRY);
  } catch (err) {
    entryEnv = null;
  }
  if (entryEnv) {
    const specs = findInteractive(entryEnv.doc);
    for (const btn of specs.buttons) {
      const res = await runInteraction(ENTRY, 'click', btn.selector, (env, el) => { el.click(); });
      if (res.skipped) { interactions.skipped += 1; continue; }
      interactions.clicks_tested += 1;
      if (btn.aria_expanded) interactions.menus_toggled += 1;
      addIssues(res.issues);
    }
    for (const link of specs.links.slice(0, 2)) {
      const res = await runInteraction(ENTRY, 'click', link.selector, (env, el) => { el.click(); });
      if (res.skipped) { interactions.skipped += 1; continue; }
      interactions.links_clicked += 1;
      addIssues(res.issues);
    }
    for (const inp of specs.inputs.slice(0, 2)) {
      const value = inp.type === 'email' ? 'test@example.com' : (inp.type === 'tel' ? '1234567890' : 'test');
      const res = await runInteraction(ENTRY, 'input', inp.selector, (env, el) => {
        el.value = value;
        el.dispatchEvent(makeEvent('input', { bubbles: true }));
        el.dispatchEvent(makeEvent('change', { bubbles: true }));
      });
      if (res.skipped) { interactions.skipped += 1; continue; }
      interactions.inputs_tested += 1;
      addIssues(res.issues);
    }
    for (const sel of specs.selects.slice(0, 1)) {
      const res = await runInteraction(ENTRY, 'input', sel.selector, (env, el) => {
        if (el.options.length > 1) el.selectedIndex = 1;
        el.dispatchEvent(makeEvent('change', { bubbles: true }));
      });
      if (res.skipped) { interactions.skipped += 1; continue; }
      interactions.inputs_tested += 1;
      addIssues(res.issues);
    }
    for (const form of specs.forms.slice(0, 2)) {
      const res = await runInteraction(ENTRY, 'form', form.selector, (env, formEl) => {
        for (const field of form.fields || []) {
          const el = env.doc.querySelector(field.selector);
          if (!el) continue;
          el.value = field.type === 'email' ? 'test@example.com' : (field.type === 'tel' ? '1234567890' : 'test');
          el.dispatchEvent(makeEvent('input', { bubbles: true }));
          el.dispatchEvent(makeEvent('change', { bubbles: true }));
        }
        const submitEl = form.submit ? env.doc.querySelector(form.submit) : null;
        if (submitEl) submitEl.click();
        else formEl.requestSubmit();
      });
      if (res.skipped) { interactions.skipped += 1; continue; }
      interactions.forms_tested += 1;
      addIssues(res.issues);
    }
  }

  process.stdout.write(JSON.stringify({
    available: true,
    checked: true,
    engine: 'node-dom-fallback',
    visual: false,
    errors: allIssues,
    warnings,
    screenshots: [],
    interactions,
    accessibility,
    metrics,
    pages_checked: pageRels,
  }));
}

try {
  await main();
} catch (err) {
  process.stdout.write(JSON.stringify({
    available: true,
    checked: true,
    engine: 'node-dom-fallback',
    visual: false,
    errors: [{ code: 'browser_probe_crashed', path: ENTRY, message: errMessage(err), phase: 'load' }],
    warnings: [],
    screenshots: [],
    interactions: {},
    accessibility: {},
    metrics: {},
    pages_checked: [],
  }));
}
