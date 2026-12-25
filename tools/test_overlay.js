// A DOM shim just big enough to exercise the injected overlay script.
//
// The script is the same one the Android in-app browser injects (see
// GRAB_OVERLAY_JS in BrowserScreen.kt). This checks the parts that are
// easy to get wrong: finding the right element, ignoring the ones we
// should, positioning the button, and handing the URL back.

const fs = require('fs');
const path = require('path');
const vm = require('vm');

const OVERLAY = path.join(__dirname, 'overlay.js');

function makeEl(tag, props) {
  const el = {
    tagName: tag.toUpperCase(),
    nodeType: 1,
    style: { cssText: '', display: '', left: '', top: '' },
    children: [],
    listeners: {},
    isConnected: true,
    textContent: '',
    _rect: { left: 100, top: 200, width: 320, height: 180 },
    getBoundingClientRect() { return this._rect; },
    setAttribute(k, v) { this[k] = v; },
    getAttribute(k) { return this[k] === undefined ? null : this[k]; },
    addEventListener(ev, fn) { (this.listeners[ev] = this.listeners[ev] || []).push(fn); },
    appendChild(child) {
      this.children.push(child);
      if (this === doc.body) doc.bodyChild = child;
      return child;
    },
  };
  Object.assign(el, props || {});
  return el;
}

const listeners = {};
const doc = {
  body: null,
  documentElement: null,
  createElement: (tag) => makeEl(tag),
  addEventListener(ev, fn, capture) { (listeners[ev] = listeners[ev] || []).push({ fn, capture }); },
  querySelector: () => null,
};
doc.body = makeEl('body');
doc.documentElement = makeEl('html');

let grabbed = [];
const win = {
  innerWidth: 412,
  innerHeight: 915,
  document: doc,
  location: { href: '' },
  GrabBoxAndroid: { onGrab: (url) => grabbed.push(url) },
  addEventListener(ev, fn) { (listeners['win:' + ev] = listeners['win:' + ev] || []).push(fn); },
};

const sandbox = { window: win, document: doc, console, String, RegExp, Math };
sandbox.globalThis = sandbox;
vm.createContext(sandbox);

const src = fs.readFileSync(OVERLAY, 'utf8');
vm.runInContext(src, sandbox, { filename: 'overlay.js' });

function fire(ev, target) {
  for (const entry of listeners[ev] || []) {
    entry.fn({ target, preventDefault() {}, cancelable: true, stopPropagation() {} });
  }
}

let failures = 0;
function check(name, cond) {
  if (cond) { console.log('ok   ' + name); }
  else { console.log('FAIL ' + name); failures++; }
}

// ---------------------------------------------------------------- video
const video = makeEl('video', {
  currentSrc: 'https://cdn.example.com/clip.mp4',
  composedPath() { return [this]; },
});
fire('mouseover', video);
const btn = doc.bodyChild;
check('a video element gets the button', !!btn);
check('the button is visible', btn && btn.style.display === 'flex');
// The button sits at the element's top-right corner, kept inside
// the viewport: left = 100 + 320 - 30 = 390, clamped to 412 - 46.
check('the button sits on the element',
  btn && btn.style.left === '366px' && btn.style.top === '206px');

// ---------------------------------------------------------------- click
check('the click handler is registered', btn && (btn.listeners.click || []).length === 1);
if (btn) {
  for (const fn of btn.listeners.click || []) {
    fn({ preventDefault() {}, stopPropagation() {} });
  }
}
check('the URL is handed to the app', grabbed.length === 1 && grabbed[0] === 'https://cdn.example.com/clip.mp4');
check('the button hides after the grab', btn.style.display === 'none');

// ---------------------------------------------------------------- link
const link = makeEl('a', {
  href: 'https://example.com/file.zip?token=1',
  composedPath() { return [this]; },
});
fire('mouseover', link);
check('a file link gets the button', doc.bodyChild.style.display === 'flex');
if (doc.bodyChild) {
  for (const fn of doc.bodyChild.listeners.click || []) {
    fn({ preventDefault() {}, stopPropagation() {} });
  }
}
check('the link URL is handed to the app',
  grabbed.length === 2 && grabbed[1] === 'https://example.com/file.zip?token=1');

// ---------------------------------------------------------------- image
const small = makeEl('img', {
  currentSrc: 'https://example.com/icon.png',
  naturalWidth: 16, naturalHeight: 16,
  composedPath() { return [this]; },
});
fire('mouseover', small);
check('a tiny image is ignored', doc.bodyChild.style.display === 'none');

const big = makeEl('img', {
  currentSrc: 'https://example.com/photo.jpg',
  naturalWidth: 800, naturalHeight: 600,
  composedPath() { return [this]; },
});
fire('mouseover', big);
check('a large image gets the button', doc.bodyChild.style.display === 'flex');

// ---------------------------------------------------------------- plain
const plain = makeEl('div', { composedPath() { return [this]; } });
fire('mouseover', plain);
check('an ordinary element is ignored', doc.bodyChild.style.display === 'none');

// ---------------------------------------------------------------- blob
const blob = makeEl('video', {
  currentSrc: 'blob:https://example.com/1234',
  composedPath() { return [this]; },
});
fire('mouseover', blob);
check('a blob URL is ignored', doc.bodyChild.style.display === 'none');

// ---------------------------------------------------------------- touch
const touched = makeEl('video', {
  currentSrc: 'https://cdn.example.com/other.mp4',
  composedPath() { return [this]; },
});
fire('touchstart', touched);
check('a touch on a video shows the button', doc.bodyChild.style.display === 'flex');

// ---------------------------------------------------------------- re-run
const before = grabbed.length;
vm.runInContext(src, sandbox, { filename: 'overlay.js' });
check('re-injecting does not add a second button', doc.bodyChild.children.length === 0);
check('re-injecting does not grab anything', grabbed.length === before);

console.log(failures ? '\n' + failures + ' FAILURES' : '\nall overlay checks passed');
process.exit(failures ? 1 : 0);
