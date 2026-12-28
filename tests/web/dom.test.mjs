// Drawing over the page while a field in it has the focus: node --test tests/web

import test from "node:test";
import assert from "node:assert/strict";
import { morph } from "../../src/beachmark3d/web/static/dom.js";

/** As much of a page as a drawing needs. Its text is a list of keys: "a b c". */
class Node {
  nodeType = 1;
  nodeName = "P";
  attributes = [];
  childNodes = [];
  isConnected = true;
  constructor(doc, key) {
    this.ownerDocument = doc;
    this.dataset = { key };
  }
  hasAttribute = () => false;
  contains = (n) => this.childNodes.includes(n);
  focus() { this.ownerDocument.activeElement = this; }
  get firstChild() { return this.childNodes[0] ?? null; }
  get nextSibling() {
    const all = this.parent?.childNodes ?? [];
    return all[all.indexOf(this) + 1] ?? null;
  }
  remove() {
    if (!this.parent) return;
    this.parent.childNodes = this.parent.childNodes.filter((n) => n !== this);
    this.parent = null;
    if (this.ownerDocument.activeElement !== this) return;
    this.ownerDocument.activeElement = null;
    this.onblur?.(); // told at once, as a browser does
  }
  insertBefore(node, next) {
    node.remove();
    const at = next ? this.childNodes.indexOf(next) : this.childNodes.length;
    if (at < 0) throw new Error("NotFoundError");
    this.childNodes.splice(at, 0, node);
    node.parent = this;
  }
}

const page = () => {
  const doc = { activeElement: null };
  doc.createElement = () => ({
    set innerHTML(keys) {
      this.content = new Node(doc);
      for (const key of keys.split(" ")) this.content.insertBefore(new Node(doc, key), null);
    },
  });
  return new Node(doc);
};
const shown = (root) => root.childNodes.map((n) => n.dataset.key).join(" ");

test("a field that is moved may ask for a new drawing as it loses the focus", () => {
  const root = page();
  morph(root, "a b field c");
  const field = root.childNodes[2];
  field.focus();
  field.onblur = () => morph(root, "new field b a c d");
  morph(root, "field a b c");
  assert.equal(shown(root), "new field b a c d"); // the later drawing is the one that stands
  assert.equal(root.childNodes[1], field);
});

test("a drawing that fails does not stop the next one", () => {
  const root = page();
  assert.throws(() => morph(root, null));
  morph(root, "a b");
  assert.equal(shown(root), "a b");
});
