// Run the production IIFE in independent tab contexts against one origin.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import { runInNewContext } from "node:vm";
import { webcrypto } from "node:crypto";

const script = readFileSync(new URL("../public/app.js", import.meta.url), "utf8");
const legacy = "writehub_v9_scenes";
const snapshots = "writehub_v9_snapshots";
function origin() {
  const data = new Map([
    [legacy, JSON.stringify(["A", "B"].map(id => ({ id, title: id, text: id + "0" })))],
    [snapshots, JSON.stringify({ A: [{ text: "a", chars: 1, label: "initial" }] })]
  ]);
  return {
    data,
    get length() { return data.size; },
    key: i => Array.from(data.keys())[i],
    getItem: key => data.get(key) ?? null,
    setItem(key, value) { data.set(key, value); },
    removeItem(key) { data.delete(key); }
  };
}

function tab(storage) {
  const nodes = new Map(), events = {};
  const element = () => ({
    value: "", children: [], classList: { add() {}, remove() {} },
    prepend(child) { this.children.unshift(child); },
    appendChild(child) { this.children.push(child); },
    setAttribute() {},
    addEventListener(name, callback) { this[name] = callback; }
  });
  function get(id) {
    if (!nodes.has(id)) nodes.set(id, element());
    return nodes.get(id);
  }
  const window = {
    addEventListener(name, cb) { events[name] = cb; },
    WHPanels: {
      clear(el) { el.children = []; },
      makeCard(tone, label, text, actions) { return { tone, label, text, actions }; }
    }
  };
  runInNewContext(script, {
    crypto: webcrypto, localStorage: storage, window,
    document: { getElementById: get, createElement: element, querySelectorAll: () => [] },
    fetch: async () => ({ ok: false })
  }, { filename: "public/app.js" });
  return {
    get, events,
    notice: () => get("leftRail").children[0]?.textContent,
    edit(value) { get("editor").value = value; get("editor").input({ data: value }); },
    save() { get("saveSnapBtn").click(); },
    select(i) { get("sceneList").children[i].click(); return get("editor").value; },
    scenes() { return get("sceneList").children.map((_, i) => this.select(i)); }
  };
}

test("edits on distinct scenes and their snapshots survive reload; legacy keys are untouched", () => {
  const s = origin(), originals = [...s.data], left = tab(s), right = tab(s);
  left.edit("A1"); left.save();
  right.select(1); right.edit("B1"); right.save();
  assert.equal(s.data.size, 4, "one current record per edited scene, not per keystroke");
  for (const [key, value] of originals) assert.equal(s.data.get(key), value);
  const reload = tab(s);
  assert.deepEqual(reload.scenes(), ["A1", "B1"]);
  assert.equal(reload.get("snapList").children.length, 1);
  reload.select(0);
  assert.equal(reload.get("snapList").children.length, 2);
  assert.equal(reload.get("snapList").children[1].label, "initial");
  reload.get("snapList").children[0].actions[1].onClick();
  assert.equal(tab(s).get("snapList").children[0].label, "initial");
});

test("same-scene conflict preserves both drafts, even with overlapping commits", () => {
  const s = origin();
  tab(s).edit("base");
  const a = tab(s), b = tab(s), put = s.setItem;
  // Interrupt after the first tab inspected its predecessor, before publishing.
  s.setItem = (key, value) => {
    s.setItem = put;
    b.edit("B branch");
    put(key, value);
  };
  a.edit("A branch");
  const reload = tab(s);
  assert.match(reload.notice(), /Concurrent edits/);
  assert.deepEqual(reload.scenes().sort(), ["A branch", "B branch", "B0"]);
  const duplicate = reload.get("sceneList").children.findIndex(el => el.children[0].textContent.startsWith("Conflict:"));
  assert.ok(duplicate >= 0);
  const changed = reload.select(duplicate);
  reload.edit(changed + "!");
  assert.deepEqual(tab(s).scenes().sort(), ["A branch", "B branch", "B0"].map(t => t === changed ? t + "!" : t));
});

test("an old tab never clobbers an edited scene by merely switching away", () => {
  const s = origin(), left = tab(s), right = tab(s);
  left.edit("A1"); right.select(1);
  assert.deepEqual(tab(s).scenes(), ["A1", "B0"]);
  right.select(0); right.edit("A2");
  assert.match(right.notice(), /Concurrent edits/);
  assert.deepEqual(tab(s).scenes().sort(), ["A1", "A2", "B0"]);
});

test("switching away from the empty initial draft never publishes a blank sibling", () => {
  const s = origin();
  s.data.clear();
  const a = tab(s), b = tab(s);
  a.edit("start");
  b.get("addSceneBtn").click(); b.edit("next");
  assert.deepEqual(tab(s).scenes(), ["start", "next"]);
});

test("reverting an unsaved change clears the warning; failed cleanup preserves both revisions", () => {
  const s = origin(), a = tab(s), put = s.setItem;
  a.edit("saved");
  s.setItem = () => { throw Error("quota"); };
  a.edit("failed"); a.edit("saved");
  a.events.beforeunload({ preventDefault() { assert.fail("revert cleared unsaved state"); } });
  s.setItem = put;
  s.removeItem = () => { throw Error("denied"); };
  a.edit("new");
  assert.match(a.notice(), /earlier revision/);
  assert.deepEqual(tab(s).scenes().sort(), ["B0", "new", "saved"]);
});

test("quota failure keeps the last durable revision and warns until retry", () => {
  const s = origin(), a = tab(s), put = s.setItem;
  a.edit("A1");
  s.setItem = () => { throw Error("quota"); };
  a.edit("A2"); a.save();
  assert.match(a.notice(), /save failed/);
  assert.equal(a.get("editor").value, "A2");
  assert.equal(tab(s).get("editor").value, "A1");
  let protectedUnload = false;
  a.events.beforeunload({ preventDefault() { protectedUnload = true; } });
  assert.equal(protectedUnload, true);
  s.setItem = put;
  a.edit("A2");
  assert.equal(tab(s).get("editor").value, "A2");
  assert.equal(tab(s).get("snapList").children.length, 2);
  a.events.beforeunload({ preventDefault() { assert.fail("retry cleared unsaved state"); } });
});

test("v8 title changes, simultaneous additions and malformed siblings do not discard other scenes", () => {
  const s = origin();
  s.data.set("writehub_v8_scenes", s.data.get(legacy)); s.data.delete(legacy);
  const a = tab(s), b = tab(s);
  a.get("docTitle").value = "renamed"; a.get("docTitle").input();
  a.get("addSceneBtn").click(); a.edit("extra A");
  b.get("addSceneBtn").click(); b.edit("extra B");
  s.data.set("writehub_v10_scene:bad:broken", "{");
  const restored = tab(s);
  assert.match(restored.notice(), /could not be read/);
  assert.equal(restored.get("docTitle").value, "renamed");
  assert.deepEqual(restored.scenes().sort(), ["A0", "B0", "extra A", "extra B"]);
});
