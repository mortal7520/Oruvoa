/* WriteHub v9.1 Studio: 4-Stage Workflow, Offline Mode, Per-Scene Snapshots, Provenance Brief & Live Sandboxed Preview. */
(function () {
  "use strict";
  var STORAGE_KEY = "writehub_v9_scenes";
  var SNAP_KEY = "writehub_v9_snapshots";
  var DEFAULT_PROFILE = "everyday_bilingual";
  var SCENE_BRIEF_FIELDS = [
    { key: "profile", id: "profileSelect", fallback: DEFAULT_PROFILE },
    { key: "locale", id: "localeSelect", fallback: "" },
    { key: "audience", id: "audienceInput", fallback: "" },
    { key: "platform", id: "platformInput", fallback: "" },
    { key: "outline_mode", id: "outlineMode", fallback: "outline" },
    { key: "feedback_doc_id", id: "feedbackDocIdInput", fallback: "" },
    { key: "prompt", id: "promptInput", fallback: "" },
    { key: "evidence", id: "evidenceInput", fallback: "" },
    { key: "bib", id: "bibInput", fallback: "" }
  ];
  var state = { live: false, scenes: [], snapshots: {}, sceneBriefs: {}, activeId: "", humanChars: 0, pastedChars: 0, pendingDiff: null, docRev: 0, sceneRev: 0, briefRev: 0, resultsReqGen: 0, sideReqGen: {} };

  var $ = function (id) { return document.getElementById(id); };
  var editor = $("editor");
  var titleInput = $("docTitle");
  var resultsHost = $("resultsHost");
  var previewHost = $("previewHost");
  var cipherDrawer = $("cipherDrawer");
  var diffDrawer = $("diffDrawer");

  function loadScenes() {
    try {
      var saved = JSON.parse(localStorage.getItem(STORAGE_KEY) || localStorage.getItem("writehub_v8_scenes") || "[]");
      if (Array.isArray(saved) && saved.length) {
        state.scenes = saved;
        state.activeId = saved[0].id;
        if (window.navigator && !localStorage.getItem(revisionKey)) {
          notice("升级前请先备份并关闭旧版标签页。旧页仍可能覆盖新稿。Back up and close older Studio tabs before editing.");
        }
      }
      var snaps = JSON.parse(localStorage.getItem(SNAP_KEY) || "{}");
      if (snaps && typeof snaps === "object") state.snapshots = snaps;
    } catch (_e) { /* ignore storage errors */ }
    if (!state.scenes.length) {
      state.scenes = [{ id: "sc-1", title: "Chapter 1 / Draft", text: "" }];
      state.activeId = "sc-1";
    }
  }

  // Only save the edit made here. Other tabs may hold a different edition.
  var initialScenes, initialSnapshots, pending = 0, unsafe = false;
  var forks = new Map(), briefBase = new Map();
  function notice(message) {
    var node = $("saveNotice");
    if (!node) {
      node = document.createElement("p");
      node.id = "saveNotice";
      node.setAttribute("role", "alert");
      editor.parentNode.insertBefore(node, editor);
    }
    node.textContent = message;
  }

  // A Web Lock orders callbacks, but another renderer can still see a stale
  // localStorage cache. IndexedDB holds only a revision floor, never user data.
  // Reserve a revision before touching the draft. If the writer stops before
  // finalizing it, no other tab may write from an older localStorage view.
  var revisionKey = STORAGE_KEY + ":revision";
  var ledger;
  function revisions() {
    if (!ledger) ledger = new Promise(function (resolve, reject) {
      var open = indexedDB.open(revisionKey, 1);
      open.onupgradeneeded = function () { open.result.createObjectStore("head"); };
      open.onsuccess = function () {
        var db = open.result;
        db.onclose = function () { ledger = null; };
        resolve(db);
      };
      open.onerror = open.onblocked = function (event) { ledger = null; reject(event); };
    });
    return ledger;
  }

  function revision(db, seen, finish) {
    return new Promise(function (resolve, reject) {
      var tx = db.transaction("head", "readwrite");
      var store = tx.objectStore("head");
      var next = null;
      if (finish) {
        store.put(seen, 1);
        store.delete("pending");
      } else {
        var request = store.getAll();
        request.onsuccess = function () {
          if (request.result.some(function (floor) { return seen < floor; })) return;
          next = seen + 1;
          // Make room for the marker without publishing the new revision.
          // Quota failure must abort the reservation, not strand every tab.
          try { localStorage.setItem(revisionKey, String(seen).padStart(String(next).length, "0")); }
          catch (_e) { tx.abort(); return; }
          store.delete("pending");
          store.add(next, "pending");
        };
      }
      tx.oncomplete = function () { resolve(next); };
      tx.onabort = reject;
    });
  }

  async function commitEdit(apply) {
    var db = await revisions();
    for (var i = 0; ; i++) {
      var seen = Number(localStorage.getItem(revisionKey)) || 0;
      var next = await revision(db, seen, false);
      if (next !== null) break;
      if (i === 8) throw new Error("Storage revision not visible");
      await new Promise(function (resume) { setTimeout(resume, 16); });
    }
    try { apply(); }
    finally {
      // The draft may already be durable. Repair just the idempotent marker
      // under this lock, never replay the edit or advance past another writer.
      for (var attempt = 0; ; attempt++) {
        try { localStorage.setItem(revisionKey, String(next)); break; }
        catch (err) {
          var current = Number(localStorage.getItem(revisionKey));
          if (current === next) break;
          if (current !== seen || attempt === 8) throw err;
          await new Promise(function (resume) { setTimeout(resume, 16); });
        }
      }
    }
    await revision(db, next, true);
  }

  function storeEdit(apply) {
    function failed() {
      if (ledger) ledger.then(function (db) { db.close(); }, function () {});
      ledger = null;
      unsafe = true;
      notice("未能保存。请先导出正文、复制笔记与材料再关闭。Save failed. Export and copy notes before closing.");
    }
    if (window.navigator && navigator.locks && window.indexedDB) {
      pending++;
      navigator.locks.request(STORAGE_KEY, function () { return commitEdit(apply); })
        .catch(failed).finally(function () { pending--; });
    } else {
      if (window.navigator) notice("浏览器不支持跨页保护，请只开一页。Use one tab in this browser.");
      try { apply(); } catch (_e) { failed(); }
    }
  }

  if (window.addEventListener) window.addEventListener("beforeunload", function (e) {
    if (pending || unsafe) { e.preventDefault(); e.returnValue = ""; }
  });

  function localId() {
    return "sc-" + Date.now() + "-" + Math.random().toString(36).slice(2);
  }

  var CONFLICT_SUFFIX = " / 冲突副本";
  function sceneSlot(id, oldTitle, oldText, added) {
    var rows = JSON.parse(localStorage.getItem(STORAGE_KEY) || initialScenes);
    var target = forks.get(id) || id;
    var row = rows.find(function (s) { return s.id === target; });
    var suffix = target === id ? "" : CONFLICT_SUFFIX;
    var conflict = row ? (row.title !== oldTitle + suffix || row.text !== oldText) : !added;
    return { rows: rows, target: target, row: row, suffix: suffix, conflict: conflict };
  }

  function saveSceneRow(slot, id, title, text, source) {
    var target = slot.conflict ? localId() : slot.target;
    var row = (!slot.row || slot.conflict) ? { id: target } : slot.row;
    if (!slot.row || slot.conflict) slot.rows.push(row);
    row.title = title + (target === id ? "" : CONFLICT_SUFFIX);
    row.text = text;
    var copySource = slot.conflict && source;
    if (copySource) localStorage.setItem(briefKey(target), source);
    try {
      localStorage.setItem(STORAGE_KEY, JSON.stringify(slot.rows));
    } catch (err) {
      if (copySource) localStorage.removeItem(briefKey(target));
      throw err;
    }
    if (slot.conflict) {
      forks.set(id, target);
      // Undefined blocks queued stale brief writes until the author reloads.
      briefBase.set(target, source);
      if (source === undefined) {
        if (state.activeId === id) {
          $("rememberBrief").checked = false;
          $("briefStorage").textContent = "";
        }
        notice("另一页已更改或清除材料。正文已另存冲突副本，材料未存。请复制需要的内容再刷新。Draft copy saved without sources. Copy them before reloading.");
        return;
      }
      notice("两页修改了同一篇。已另存冲突副本，后续正文写入副本。刷新可看两份。Both drafts saved. Reload to compare.");
    }
  }

  function saveScenes(added) {
    var cur = state.scenes.find(function (s) { return s.id === state.activeId; });
    if (!cur || (!added && cur.title === titleInput.value && cur.text === editor.value)) return;
    var id = cur.id, oldTitle = cur.title, oldText = cur.text;
    var title = cur.title = titleInput.value;
    var text = cur.text = editor.value;
    var keep = $("rememberBrief").checked;
    storeEdit(function () {
      var slot = sceneSlot(id, oldTitle, oldText, added);
      var stored = localStorage.getItem(briefKey(slot.target)) || null;
      var changed = stored !== (briefBase.get(slot.target) || null);
      if (!changed && slot.row && slot.row.title === title + slot.suffix && slot.row.text === text) return;
      if (changed) slot.conflict = true;
      saveSceneRow(slot, id, title, text, changed ? undefined : (keep ? stored : null));
    });
  }

  var snapshotOwners = new Map();
  function saveSnapshot(previous, next, removing) {
    var id = state.activeId;
    var title = titleInput.value, text = editor.value;
    var value = next && JSON.parse(JSON.stringify(next));
    storeEdit(function () {
      var all = JSON.parse(localStorage.getItem(SNAP_KEY) || initialSnapshots);
      // A new snapshot follows the draft. An older note stays on its own version.
      var target = previous ? (snapshotOwners.get(JSON.parse(previous).id) || id) : (forks.get(id) || id);
      function matches(s) { return JSON.stringify(s) === previous; }
      var slot = sceneSlot(id, title, text, false);
      var ownerRow = target === slot.target ? slot.row : slot.rows.find(function (s) { return s.id === target; });
      // Late feedback belongs to the snapshot even if the manuscript advanced.
      // Adding or removing a version, however, can evict somebody else's work.
      if (!ownerRow || ((!previous || removing) && (target !== slot.target || slot.conflict)) ||
          (removing && JSON.stringify(removing) !== previous)) {
        unsafe = true;
        notice("稿件已改变。未写入或删除快照。请导出正文、复制笔记再刷新核对。Draft changed. Export and copy notes before reloading.");
        return;
      }
      var list = all[target] || [];
      if (!previous) list.unshift(value);
      else {
        var i = list.findIndex(matches);
        if (i < 0 || list.slice(i + 1).some(matches)) {
          unsafe = true;
          notice("这份快照在另一页已改变或删除。当前操作未保存，请先复制笔记再刷新。Snapshot changed. Copy notes before reloading.");
          return;
        }
        if (value) list[i] = value;
        else list.splice(i, 1);
      }
      all[target] = list.slice(0, 20);
      localStorage.setItem(SNAP_KEY, JSON.stringify(all));
      if (!previous) {
        snapshotOwners.set(value.id, target);
        state.snapshots[id] = [value].concat(state.snapshots[id] || []).slice(0, 20);
        if (state.activeId === id) renderSnapshots();
      }
      if (removing) {
        var shown = state.snapshots[id] || [];
        var index = shown.indexOf(removing);
        if (index >= 0) shown.splice(index, 1);
        if (state.activeId === id) renderSnapshots();
      }
    });
  }

  function jumpToLine(lineNum) {
    var ln = Math.max(1, Number(lineNum) || 1);
    var lines = editor.value.split("\n");
    var start = 0;
    for (var i = 0; i < Math.min(ln - 1, lines.length); i++) start += lines[i].length + 1;
    var end = start + (lines[ln - 1] ? lines[ln - 1].length : 0);
    editor.focus();
    editor.setSelectionRange(start, end);
    editor.scrollTop = Math.max(0, (ln - 3) * 29.6);
  }

  function emptyBrief() {
    var out = {};
    SCENE_BRIEF_FIELDS.forEach(function (f) { out[f.key] = f.fallback; });
    return out;
  }

  function readBriefInputs() {
    var out = {};
    SCENE_BRIEF_FIELDS.forEach(function (f) {
      var el = $(f.id);
      out[f.key] = el ? el.value : f.fallback;
    });
    return out;
  }

  function writeBriefInputs(brief) {
    var b = brief || emptyBrief();
    SCENE_BRIEF_FIELDS.forEach(function (f) {
      var el = $(f.id);
      if (!el) return;
      var val = (b[f.key] !== undefined && b[f.key] !== null) ? b[f.key] : f.fallback;
      el.value = val;
      if (el.tagName === "SELECT" && (el.selectedIndex < 0 || el.value !== val)) el.value = f.fallback;
    });
  }

  function applySharedBrief(payload, brief) {
    var loc = (brief.locale || "").trim();
    var aud = (brief.audience || "").trim();
    var plat = (brief.platform || "").trim();
    if (loc) payload.locale = loc;
    if (aud) payload.audience = aud;
    if (plat) payload.platform = plat;
    return payload;
  }

  function briefSignature() {
    var parts = [];
    SCENE_BRIEF_FIELDS.forEach(function (f) {
      var el = $(f.id);
      parts.push(f.key + "=" + (el ? el.value : f.fallback));
    });
    return parts.join("\u001f");
  }

  function captureFreshness() {
    return {
      sceneId: state.activeId,
      sceneRev: state.sceneRev || 0,
      docRev: state.docRev || 0,
      briefRev: state.briefRev || 0,
      title: titleInput ? titleInput.value : "",
      text: editor ? editor.value : "",
      briefSig: briefSignature()
    };
  }

  function isFresh(token) {
    if (!token) return true;
    if (token.sceneId !== state.activeId) return false;
    if (token.sceneRev !== (state.sceneRev || 0)) return false;
    if (token.docRev !== (state.docRev || 0)) return false;
    if (token.briefRev !== (state.briefRev || 0)) return false;
    if (titleInput && token.title !== titleInput.value) return false;
    if (editor && token.text !== editor.value) return false;
    if (token.briefSig !== briefSignature()) return false;
    return true;
  }

  function nextRequestGen(channel) {
    if (channel === "results") {
      state.resultsReqGen = (state.resultsReqGen || 0) + 1;
      return state.resultsReqGen;
    }
    state.sideReqGen[channel] = (state.sideReqGen[channel] || 0) + 1;
    return state.sideReqGen[channel];
  }

  function isRequestCurrent(fresh, channel, reqGen) {
    if (!isFresh(fresh)) return false;
    if (channel === "results") return reqGen === (state.resultsReqGen || 0);
    if (channel === "background") return true;
    return reqGen === (state.sideReqGen[channel] || 0);
  }

  function isCurrentScene(expectedScene, expectedSceneRev) {
    if (expectedScene && expectedScene !== state.activeId) return false;
    if (expectedSceneRev !== undefined && expectedSceneRev !== (state.sceneRev || 0)) return false;
    return true;
  }

  function invalidateDoc() {
    state.docRev = (state.docRev || 0) + 1;
    clearPreview();
    closeDiff();
  }

  // A large source must not become part of every manuscript or snapshot save.
  function briefKey(id) { return STORAGE_KEY + ":brief:" + id; }
  function retainBrief() {
    var cur = state.scenes.find(function (s) { return s.id === state.activeId; });
    if (!cur) return;
    var scene = cur.id, title = cur.title, text = cur.text;
    var keep = $("rememberBrief").checked;
    var brief = readBriefInputs();
    delete brief.feedback_doc_id;
    var raw = keep ? JSON.stringify(brief) : null;
    storeEdit(function () {
      // A preceding queued keystroke may just have created a conflict copy.
      var slot = sceneSlot(scene, title, text, false);
      var id = slot.target, key = briefKey(id);
      var stored = localStorage.getItem(key) || null;
      if (stored !== briefBase.get(id)) {
        if (state.activeId === scene) {
          $("rememberBrief").checked = false;
          $("briefStorage").textContent = "";
        }
        notice("另一页已更改或清除材料。本页未覆盖，请复制所需内容后刷新。Brief changed. Copy your notes before reloading.");
        return;
      }
      if (!keep && stored === null) {
        if (state.activeId === scene) $("briefStorage").textContent = "";
        return;
      }
      if (slot.conflict && !keep) {
        if (state.activeId === scene) {
          $("rememberBrief").checked = false;
          $("briefStorage").textContent = "";
        }
        notice("另一页已更改稿件。原稿材料未清除，请刷新核对。Draft changed. Saved brief kept; reload to compare.");
        return;
      }
      if (slot.conflict) {
        saveSceneRow(slot, scene, title, text, raw);
      } else {
        if (keep) localStorage.setItem(key, raw);
        else localStorage.removeItem(key);
        briefBase.set(id, raw);
      }
      if (state.activeId === scene) $("briefStorage").textContent = keep ? "取消勾选可清除本机副本 / Uncheck to forget." : "";
    });
  }

  function bindBriefInvalidation() {
    $("rememberBrief").addEventListener("change", retainBrief);
    SCENE_BRIEF_FIELDS.forEach(function (f) {
      var el = $(f.id);
      if (!el) return;
      var bump = function () {
        state.briefRev = (state.briefRev || 0) + 1;
        if (f.key !== "feedback_doc_id" && $("rememberBrief").checked) retainBrief();
      };
      el.addEventListener("input", bump);
      el.addEventListener("change", bump);
    });
  }

  function clearPreview() {
    if (!previewHost) return;
    window.WHPanels.clear(previewHost);
    previewHost.classList.add("hidden");
  }

  function switchScene(nextId) {
    if (!nextId || nextId === state.activeId) return;
    saveScenes();
    if (state.activeId) state.sceneBriefs[state.activeId] = readBriefInputs();
    closeDiff();
    clearPreview();
    nextRequestGen("results");
    window.WHPanels.clear(resultsHost);
    state.activeId = nextId;
    state.docRev = (state.docRev || 0) + 1;
    state.sceneRev = (state.sceneRev || 0) + 1;
    state.briefRev = (state.briefRev || 0) + 1;
    syncEditor(!state.sceneBriefs[nextId]);
  }

  function renderScenes() {
    var ul = $("sceneList");
    window.WHPanels.clear(ul);
    state.scenes.forEach(function (s) {
      var li = document.createElement("li");
      li.className = "scene-item" + (s.id === state.activeId ? " active" : "");
      var sp = document.createElement("span");
      sp.textContent = s.title || "Untitled";
      var cnt = document.createElement("span");
      cnt.className = "muted";
      cnt.textContent = String((s.text || "").length);
      li.appendChild(sp);
      li.appendChild(cnt);
      li.addEventListener("click", function () { switchScene(s.id); });
      ul.appendChild(li);
    });
  }

  function renderSnapshots() {
    var host = $("snapList");
    if (!host) return;
    window.WHPanels.clear(host);
    var list = state.snapshots[state.activeId] || [];
    if (!list.length) {
      host.appendChild(window.WHPanels.makeCard("", "No snapshots yet", "Click Save to capture a local rollback point."));
      return;
    }
    list.forEach(function (sn) {
      var card = window.WHPanels.makeCard("ok", sn.label, sn.chars + " chars", [
        { label: "Diff / Restore", onClick: function () { showDiff(0, editor.value.length, editor.value, sn.text, null, false, editor.value); } },
        { label: "Delete", onClick: function () { saveSnapshot(JSON.stringify(sn), null, sn); } }
      ]);
      var note = document.createElement("details");
      note.className = "evidence-box brief-field";
      var heading = document.createElement("summary");
      note.appendChild(heading);
      var hint = document.createElement("p");
      hint.className = "field-hint";
      hint.textContent = "随快照仅存本机，保留最近 20 版。Local only, last 20 snapshots.";
      note.appendChild(hint);
      function field(caption, tag) {
        var label = document.createElement("label");
        label.textContent = caption;
        var el = document.createElement(tag);
        el.spellcheck = false;
        label.appendChild(el);
        note.appendChild(label);
        return el;
      }
      var source = field("谁读的 / Source", "select");
      [["", "未指定 / Unspecified"], ["self", "自读 / Self"], ["model", "模型 / Model"], ["human", "真人 / Human"]].forEach(function (pair) {
        var option = document.createElement("option");
        option.value = pair[0];
        option.textContent = pair[1];
        source.appendChild(option);
      });
      var reaction = field("读到哪句，有何反应？ / Reaction", "textarea");
      var choice = field("我想保留或改什么，为什么？ / My decision", "textarea");
      var saved = sn.reading || {};
      source.value = saved.source || "";
      reaction.value = saved.reaction || "";
      choice.value = saved.choice || "";
      function mark() { heading.textContent = (sn.reading ? "● " : "") + "试读笔记 / Reading note"; }
      mark();
      note.addEventListener("input", function () {
        if (!host.contains(note)) return;
        var previous = JSON.stringify(sn);
        if (reaction.value || choice.value || source.value) {
          sn.reading = { source: source.value, reaction: reaction.value, choice: choice.value };
        } else delete sn.reading;
        mark();
        saveSnapshot(previous, sn);
      });
      card.appendChild(note);
      host.appendChild(card);
    });
  }

  function syncEditor(firstVisit) {
    var cur = state.scenes.find(function (s) { return s.id === state.activeId; }) || state.scenes[0];
    if (!cur) return;
    closeDiff();
    var stored = null;
    $("briefStorage").textContent = "";
    try {
      var owner = forks.get(cur.id) || cur.id;
      // On first visit, read the draft and its notes alongside its source.
      // Later visits must preserve this tab's edits, including unsaved briefs.
      if (firstVisit) {
        var rows = JSON.parse(localStorage.getItem(STORAGE_KEY) || initialScenes);
        var current = rows.find(function (s) { return s.id === owner; });
        if (current) {
          cur.title = current.title;
          cur.text = current.text;
          var versions = JSON.parse(localStorage.getItem(SNAP_KEY) || initialSnapshots);
          state.snapshots[cur.id] = versions[owner] || [];
        }
      }
      var raw = localStorage.getItem(briefKey(owner)) || null;
      if (!briefBase.has(owner)) briefBase.set(owner, raw);
      if (briefBase.get(owner) === raw) stored = JSON.parse(raw);
    } catch (_e) {
      $("briefStorage").textContent = "无法读取本机材料 / Could not load saved brief.";
    }
    titleInput.value = cur.title;
    editor.value = cur.text;
    $("rememberBrief").checked = !!stored;
    writeBriefInputs(state.sceneBriefs[cur.id] || stored || emptyBrief());
    $("wordStats").textContent = cur.text.length + " chars";
    renderScenes();
    renderSnapshots();
  }

  function updateAuthorship() {
    var tot = Math.max(1, state.humanChars + state.pastedChars);
    var pct = Math.round((state.humanChars / tot) * 100);
    $("authorshipMeter").textContent = "Human " + (state.humanChars + state.pastedChars === 0 ? 100 : pct) + "%";
  }

  function offlineFallbackCard(act, host) {
    var targetHost = host || resultsHost;
    if (!targetHost) return;
    window.WHPanels.clear(targetHost);
    var txt = editor.value || "";
    var lines = txt ? txt.split("\n").length : 0;
    var msg = "Offline mode active (local :5292 not running).\n" +
      "Document stats: " + txt.length + " chars, " + lines + " lines.\n" +
      "Available offline: Scenes, Snapshots, Export .md, Selection Diff.\n" +
      "Run `wh serve` locally for 25 OSS engines + live audit (" + act + ").";
    targetHost.appendChild(window.WHPanels.makeCard("warn", "Offline Local Mode", msg));
  }

  async function api(path, payload, actLabel, opts) {
    var options = (opts && typeof opts === "object") ? opts : {};
    var channel = options.channel || "results";
    var errorHost = options.host !== undefined ? options.host : (channel === "results" ? resultsHost : null);
    var fresh = captureFreshness();
    var reqGen = channel === "background" ? 0 : nextRequestGen(channel);

    function canRender() {
      return isRequestCurrent(fresh, channel, reqGen);
    }

    function canWriteHost() {
      if (!errorHost) return false;
      if (errorHost === cipherDrawer && cipherDrawer.classList.contains("hidden")) return false;
      return true;
    }

    function renderApiError(tone, title, msg) {
      if (!canRender() || !canWriteHost()) return;
      window.WHPanels.clear(errorHost);
      errorHost.appendChild(window.WHPanels.makeCard(tone, title, msg));
    }

    if (!state.live) {
      if (canRender() && canWriteHost()) offlineFallbackCard(actLabel || path, errorHost);
      return null;
    }
    var ctrl = typeof AbortController !== "undefined" ? new AbortController() : null;
    var timeoutMs = (path === "/api/publish" || path === "/api/audit") ? 45000 : 25000;
    var timer = ctrl ? setTimeout(function () { ctrl.abort(); }, timeoutMs) : null;
    try {
      var fetchOpts = payload ? { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload) } : { method: "GET" };
      if (ctrl) fetchOpts.signal = ctrl.signal;
      var resp = await fetch(path, fetchOpts);
      if (!canRender()) return null;
      var data = await resp.json();
      if (!canRender()) return null;
      // A completed, blocked audit carries diagnostics the writer still needs.
      var blockedAudit = data && data.passed === false &&
        ((path === "/api/audit" && data.lint) || (path === "/api/fact" && data.counts));
      if (!resp.ok || (data && (data.error || (data.ok === false && !blockedAudit && path !== "/api/doctor" && path !== "/api/collab")))) {
        var hdr = "Error" + (resp.ok ? "" : " (" + resp.status + ")");
        renderApiError("err", hdr, (data && (data.error || data.status)) || resp.statusText);
        return null;
      }
      return data;
    } catch (err) {
      renderApiError("err", "Request Failed", err && err.name === "AbortError" ? ("Request timed out after " + Math.round(timeoutMs / 1000) + "s.") : String(err && err.message ? err.message : err));
      return null;
    } finally {
      if (timer) clearTimeout(timer);
    }
  }

  async function probeBackend() {
    var badge = $("connBadge");
    try {
      var r = await fetch("/api/health", { cache: "no-store" });
      if (r.ok) {
        var j = await r.json();
        if (j && j.ok && j.service === "writehub") {
          state.live = true;
          badge.textContent = "Local :5292 Live (v" + (j.version || "9.1.0") + ")";
          badge.className = "badge live";
          var pr = await fetch("/api/profiles", { cache: "no-store" });
          if (pr.ok) {
            var pd = await pr.json();
            var sel = $("profileSelect");
            if (pd && Array.isArray(pd.profiles) && pd.profiles.length) {
              var prevVal = sel.value || DEFAULT_PROFILE;
              window.WHPanels.clear(sel);
              pd.profiles.forEach(function (item) {
                var o = document.createElement("option");
                o.value = item.id;
                o.textContent = item.label;
                sel.appendChild(o);
              });
              sel.value = pd.profiles.some(function (p) { return p.id === prevVal; }) ? prevVal : DEFAULT_PROFILE;
            }
          }
          return;
        }
      }
    } catch (_e) { /* offline mode */ }
    state.live = false;
    badge.textContent = "Offline Local Mode";
    badge.className = "badge static";
  }

  function safeFileName(name) {
    return String(name || "draft").replace(/[\\/:*?"<>|\r\n]+/g, "_").trim() || "draft";
  }

  function activePolishMode() {
    var m = document.body.getAttribute("data-mode") || "spar";
    return m === "draft" ? "subtle" : (m === "polish" ? "full" : "balanced");
  }

  function isPendingDiffFresh(diff) {
    if (!diff) return false;
    if (diff.sceneId !== state.activeId) return false;
    if (diff.sceneRev !== (state.sceneRev || 0)) return false;
    if (diff.docRev !== (state.docRev || 0)) return false;
    if (editor.value !== diff.snapshot) return false;
    if (titleInput && titleInput.value !== diff.title) return false;
    return true;
  }

  function showDiff(start, end, before, after, drift, allowLearn, snapshot) {
    if (snapshot !== undefined && editor.value !== snapshot) return false;
    state.pendingDiff = {
      sceneId: state.activeId,
      sceneRev: state.sceneRev || 0,
      docRev: state.docRev || 0,
      title: titleInput ? titleInput.value : "",
      start: start,
      end: end,
      before: before,
      after: after,
      snapshot: snapshot !== undefined ? snapshot : editor.value
    };
    $("diffBefore").textContent = before;
    $("diffAfter").textContent = after;
    $("learnDiffBtn").disabled = allowLearn === false;
    var tel = "";
    if (drift && drift.delta) {
      tel = "  [Entropy " + drift.delta.entropy + ", Density " + drift.delta.density + (drift.flags && drift.flags.length ? " | " + drift.flags[0].code : "") + "]";
    }
    $("driftTelemetry").textContent = tel;
    diffDrawer.classList.remove("hidden");
    return true;
  }

  function closeDiff(expectedDiff) {
    if (expectedDiff !== undefined && state.pendingDiff !== expectedDiff) return;
    state.pendingDiff = null;
    diffDrawer.classList.add("hidden");
  }

  function downloadText(text, filename, mime) {
    var url = URL.createObjectURL(new Blob([text], { type: mime }));
    var a = document.createElement("a");
    a.href = url; a.download = safeFileName(filename); a.click();
    setTimeout(function () { URL.revokeObjectURL(url); }, 1000);
  }

  function downloadBase64(b64, filename, mime) {
    try {
      var bin = atob(b64);
      var bytes = new Uint8Array(bin.length);
      for (var i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
      var url = URL.createObjectURL(new Blob([bytes], { type: mime }));
      var a = document.createElement("a");
      a.href = url; a.download = safeFileName(filename); a.click();
      setTimeout(function () { URL.revokeObjectURL(url); }, 1000);
    } catch (_e) {
      window.WHPanels.clear(resultsHost);
      resultsHost.appendChild(window.WHPanels.makeCard("err", "Download Failed", "Invalid base64 payload."));
    }
  }

  async function refreshCipherRules() {
    var d = await api("/api/diff-rules", null, "cipher", { channel: "cipher", host: cipherDrawer });
    if (!d || cipherDrawer.classList.contains("hidden")) return;
    window.WHPanels.renderCipherRules(
      cipherDrawer,
      d.rules || [],
      async function (key, enabled) {
        var t = await api("/api/diff-rules/toggle", { rule_key: key, enabled: enabled }, "cipher_toggle", { channel: "cipher", host: cipherDrawer });
        if (t && !cipherDrawer.classList.contains("hidden")) refreshCipherRules();
      },
      async function (key) {
        var del = await api("/api/diff-rules/delete", { rule_key: key }, "cipher_delete", { channel: "cipher", host: cipherDrawer });
        if (del && !cipherDrawer.classList.contains("hidden")) refreshCipherRules();
      }
    );
  }

  async function handleAction(act) {
    var brief = readBriefInputs();
    var dom = brief.profile || DEFAULT_PROFILE;
    var text = editor.value;
    var promptTxt = brief.prompt;
    var evTxt = brief.evidence;
    var bibTxt = brief.bib;

    if (act === "first_read") {
      var start = editor.selectionStart, end = editor.selectionEnd;
      var passage = text.slice(start, end);
      var generation = nextRequestGen("results");
      window.WHPanels.clear(resultsHost);
      if (!passage.trim()) {
        resultsHost.appendChild(window.WHPanels.makeCard("warn", "Select a passage / 选中试读片段",
          "Stop where you want a first impression.\n请在正文里选到你想听听读者想法的地方。"));
        return;
      }
      var fresh = captureFreshness();
      var zh = brief.locale ? brief.locale === "zh-CN" : /[\u3400-\u9fff]/.test(passage);
      var question = zh ? "读到这里，你觉得接下来会发生什么？哪句话让你这么想？没猜到也可以直说。"
                        : "What do you expect to happen next, if anything? Which line gave you that impression?";
      if (dom === "business_memo" || dom === "launch_marketing" || dom === "ecommerce_ad") {
        question = zh ? "你读完会怎么做？动手之前，还需要问清什么？" : "What would you do next? What, if anything, would you need to ask first?";
      } else if (dom !== "fiction_novel" && dom !== "screenplay_av") {
        question = zh ? "你会怎样把这段话讲给朋友听？哪一句让你有了这个理解？" : "How would you explain this to a friend? Which line shaped your reading?";
      }
      var excerpt = passage + "\n\n" + question;
      resultsHost.appendChild(window.WHPanels.makeCard("", zh ? "试读预览" : "First read", excerpt, [{
        label: zh ? "下载试读稿" : "Download first-read.txt",
        onClick: function () {
          if (generation !== state.resultsReqGen) return;
          if (!isRequestCurrent(fresh, "results", generation) || editor.selectionStart !== start || editor.selectionEnd !== end) {
            window.WHPanels.clear(resultsHost);
            resultsHost.appendChild(window.WHPanels.makeCard("warn", zh ? "选区或文稿已变，请重新预览。" : "Selection or draft changed. Preview again."));
            return;
          }
          downloadText(excerpt, "first-read.txt", "text/plain;charset=utf-8");
        }
      }]));
      return;
    }

    if (act === "audit") {
      var auditPayload = applySharedBrief(
        { text: text, domain_id: dom, evidence_text: evTxt, bib_text: bibTxt, assignment_prompt: promptTxt, use_oss: true },
        brief
      );
      var ar = await api("/api/audit", auditPayload, act);
      if (ar) {
        window.WHPanels.renderLint(resultsHost, ar.lint || {}, jumpToLine);
        if (ar.review_summary) {
          var review = ar.review_summary;
          var coverage = review.scope === "lint_only" ? "Lint only" : (review.scope === "no_checks" ? "No checks ran" : "Automated checks");
          resultsHost.insertBefore(window.WHPanels.makeCard(
            review.facts === "matched_to_source" ? "" : "warn",
            coverage + " | " + String(review.facts || "unknown").replace(/_/g, " "),
            "Reader questions are for self-review. No reader feedback was collected. Publication requires separate approval."
          ), resultsHost.firstChild);
        }
        if (ar.passed === false) {
          resultsHost.insertBefore(
            window.WHPanels.makeCard("err", "Full Audit Blocked", "One or more truth, citation, provenance, or blocking lint gates failed."),
            resultsHost.firstChild
          );
        }
        if (ar.fact_verify) {
          var fs = window.WHPanels.summarizeFact(ar.fact_verify);
          resultsHost.appendChild(window.WHPanels.makeCard(fs.tone, "Fact Audit: " + fs.title, fs.summary));
        } else if (ar.evidence_status === "strict_profile_missing_evidence" || (ar.strict_evidence_profile && !evTxt.trim())) {
          resultsHost.appendChild(window.WHPanels.makeCard(
            "warn",
            "Strict Evidence Missing (" + (ar.profile_id || dom) + ")",
            "This profile expects grounded source material, and no evidence was supplied. Paste source material in 2. Truth (pending verification)."
          ));
        } else if (ar.evidence_status === "truth_detached") {
          resultsHost.appendChild(window.WHPanels.makeCard(
            "warn",
            "Fact Audit (Detached)",
            "stages.truth is detached. Supplied material remains pending verification."
          ));
        } else {
          resultsHost.appendChild(window.WHPanels.makeCard(
            "",
            "Fact Audit (Not Run)",
            "No evidence supplied in 2. Truth. Paste source material (pending verification) to check factual claims."
          ));
        }
        if (ar.cite_check && ar.cite_check.entries_count) {
          var cst = ar.cite_check.verification_status || (ar.cite_check.all_verified ? "verified" : (ar.cite_check.passed ? "unverified_offline" : "failed"));
          var cTone = cst === "verified" ? "ok" : (cst === "unverified_offline" ? "warn" : "err");
          var cTitle = cst === "verified" ? "Citation Audit (Verified)" : (cst === "unverified_offline" ? "Citation Audit (Offline Unverified)" : "Citation Audit (Issues Found)");
          resultsHost.appendChild(window.WHPanels.makeCard(cTone, cTitle, "Verified " + (ar.cite_check.verified_count || 0) + "/" + ar.cite_check.entries_count + " | Unverified: " + (ar.cite_check.unverified_count || 0)));
        } else {
          resultsHost.appendChild(window.WHPanels.makeCard("", "Citation Audit (Not Checked)", "No BibTeX/DOI references submitted in References box."));
        }
        if (ar.provenance_boundary && ar.provenance_boundary.findings && ar.provenance_boundary.findings.length) {
          ar.provenance_boundary.findings.forEach(function (f) {
            resultsHost.appendChild(window.WHPanels.makeCard("err", "PROVENANCE (L" + f.line + ")", f.message, null, function () { jumpToLine(f.line); }));
          });
        }
        if (ar.reader_check) {
          window.WHPanels.renderReaderCheck(resultsHost, ar.reader_check, {
            append: true,
            domainId: dom,
            strictEvidenceProfile: Boolean(ar.strict_evidence_profile),
            evidenceStatus: ar.evidence_status || "",
            hasEvidence: Boolean(evTxt.trim())
          });
        }
      }
    } else if (act === "prewrite") {
      var fbDocId = (brief.feedback_doc_id || "").trim();
      var fbPlat = (brief.platform || "").trim();
      if (fbDocId && !fbPlat) {
        nextRequestGen("results");
        window.WHPanels.clear(resultsHost);
        resultsHost.appendChild(window.WHPanels.makeCard(
          "warn",
          "Platform Required for Feedback Doc ID",
          "Optional Feedback Doc ID applies to both prewrite formats and requires an explicit non-blank Platform. Enter Platform in Brief or clear Feedback Doc ID."
        ));
        return;
      }
      var prePayload = applySharedBrief(
        { action: "prewrite", topic: titleInput.value || "Draft", domain_id: dom, assignment_prompt: promptTxt, evidence_snippets: evTxt.trim() ? [evTxt] : [] },
        brief
      );
      if (brief.outline_mode === "brief") prePayload.include_outline = false;
      if (fbDocId) prePayload.feedback_doc_id = fbDocId;
      var pr = await api("/api/intake", prePayload, act);
      if (pr) {
        var outlineScene = state.activeId;
        var outlineSceneRev = state.sceneRev || 0;
        window.WHPanels.clear(resultsHost);
        if (pr.status === "detached") {
          resultsHost.appendChild(window.WHPanels.makeCard("warn", "Prewrite Detached", "stages.intake is detached."));
          return;
        }
        var pid = pr.profile_id || dom;
        var loc = pr.locale || "";
        var evCount = Number(pr.grounded_evidence_count) || 0;
        if (Boolean(pr.strict_evidence_profile) && evCount === 0) {
          resultsHost.appendChild(window.WHPanels.makeCard(
            "warn",
            "Strict Evidence Hint (" + pid + ")",
            "This profile expects source material. Paste source material in 2. Truth (pending verification)."
          ));
        }
        if (pr.reader_feedback) {
          var fb = pr.reader_feedback;
          var prov = fb.provenance || {};
          var sc = fb.signal_counts || {};
          var fbLines = [
            "Scope: doc=" + (prov.doc_id || fbDocId) +
            " | platform=" + (prov.platform || fbPlat) +
            " | records=" + (prov.records_count || 0)
          ];
          var sigKeys = Object.keys(sc);
          if (sigKeys.length) {
            fbLines.push("Signals: " + sigKeys.map(function (k) { return k + "=" + sc[k]; }).join(", "));
          } else if (fb.boundary_note) {
            fbLines.push(fb.boundary_note);
          }
          resultsHost.appendChild(window.WHPanels.makeCard("warn", "Opt-In Reader Feedback (" + (fb.status || "unknown") + ")", fbLines.join("\n")));
        }
        var outlineMeta = pid + (loc ? " | " + loc : "") + (evCount > 0 ? " | " + evCount + " pending verification" : "");
        resultsHost.appendChild(window.WHPanels.makeCard("", (prePayload.include_outline === false ? "Prewrite Brief (" : "Prewrite Outline (") + outlineMeta + ")", pr.outline_markdown || "", [
          {
            label: "Insert into Editor",
            onClick: function () {
              if (!isCurrentScene(outlineScene, outlineSceneRev)) {
                nextRequestGen("results");
                window.WHPanels.clear(resultsHost);
                resultsHost.appendChild(window.WHPanels.makeCard("warn", "Outline Expired", "Active scene changed since this outline was generated. Re-run Grounded Outline for the current scene."));
                return;
              }
              var curText = editor.value;
              var md = pr.outline_markdown || "";
              editor.value = curText ? (md + "\n" + curText) : md;
              invalidateDoc();
              refreshStats();
            }
          }
        ]));
      }
    } else if (act === "recipes") {
      var rc = await api("/api/recipes", null, act);
      if (rc) {
        window.WHPanels.clear(resultsHost);
        (rc.recipes || []).forEach(function (r) {
          resultsHost.appendChild(window.WHPanels.makeCard("ok", r.id + " (" + r.domain + ")", r.summary));
        });
      }
    } else if (act === "sync_aw") {
      var aw = await api("/api/kb", { action: "sync_anchor_wheel", domain_id: dom }, act);
      if (aw) {
        window.WHPanels.clear(resultsHost);
        resultsHost.appendChild(window.WHPanels.makeCard("ok", "AnchorWheel Sync", "Files: " + (aw.files_scanned || 0) + " | Rules synced: " + (aw.rules_synced || 0)));
      }
    } else if (act === "lint") {
      var lr = await api("/api/lint", { text: text, domain_id: dom, use_oss: true }, act);
      if (lr) window.WHPanels.renderLint(resultsHost, lr, jumpToLine);
    } else if (act === "links") {
      var lk = await api("/api/lint", { text: text, domain_id: dom, use_oss: false, check_links: true }, act);
      if (lk) window.WHPanels.renderLint(resultsHost, lk, jumpToLine);
    } else if (act === "sarif") {
      var sr = await api("/api/lint", { text: text, domain_id: dom, use_oss: true, sarif: true }, act);
      if (sr && sr.sarif) {
        downloadText(JSON.stringify(sr.sarif, null, 2), (titleInput.value || "draft") + ".sarif.json", "application/json");
        window.WHPanels.clear(resultsHost);
        resultsHost.appendChild(window.WHPanels.makeCard("ok", "SARIF 2.1.0 Exported", "Rules: " + sr.sarif.runs[0].tool.driver.rules.length + " | Results: " + sr.sarif.runs[0].results.length));
      }
    } else if (act === "polish") {
      var s = editor.selectionStart, e = editor.selectionEnd;
      var hasSel = e > s;
      var slice = hasSel ? text.slice(s, e) : text;
      var pl = await api("/api/polish", { text: slice, domain_id: dom, mode: activePolishMode(), use_oss: true }, act);
      if (pl) {
        if (pl.changed) showDiff(hasSel ? s : 0, hasSel ? e : text.length, slice, pl.polished_text, pl.stylometric_drift, true, text);
        else {
          window.WHPanels.clear(resultsHost);
          resultsHost.appendChild(window.WHPanels.makeCard("ok", "Already Clean", "No changes needed in " + pl.mode + " mode."));
        }
      }
    } else if (act === "fact") {
      var fr = await api("/api/fact", { action: "verify", text: text, evidence_text: evTxt }, act);
      if (fr) window.WHPanels.renderFact(resultsHost, fr, jumpToLine);
    } else if (act === "cite") {
      var bib = bibTxt.trim() || evTxt.trim() || text;
      var cr = await api("/api/fact", { action: "cite", bib_text: bib }, act);
      if (cr) window.WHPanels.renderCite(resultsHost, cr);
    } else if (act === "eq_slop") {
      var eq = await api("/api/editorial", { action: "eq_slop", text: text }, act);
      if (eq) {
        window.WHPanels.clear(resultsHost);
        resultsHost.appendChild(window.WHPanels.makeCard(eq.passed ? "ok" : "warn", eq.passed ? "Zero EQ-Bench Slop" : "EQ-Bench Anti-Slop Alerts", "Findings: " + (eq.findings_count || 0)));
        (eq.findings || []).forEach(function (f) {
          resultsHost.appendChild(window.WHPanels.makeCard(f.severity === "review_required" ? "warn" : "", f.code, f.message));
        });
      }
    } else if (act === "playbook") {
      var pb = dom === "legal_patent" ? "legal_playbook" : (dom === "business_memo" ? "amazon_prfaq" : "pm_scope_lock");
      var pbr = await api("/api/editorial", { action: "playbook", playbook: pb, text: text }, act);
      if (pbr) {
        window.WHPanels.clear(resultsHost);
        resultsHost.appendChild(window.WHPanels.makeCard(pbr.passed ? "ok" : "warn", "Playbook: " + pb, pbr.passed ? "Passed all checks." : (pbr.findings || []).map(function (x) { return x.message; }).join("\n")));
      }
    } else if (act === "read_aloud") {
      var ra = await api("/api/gpu", { action: "read_aloud", text: text }, act);
      if (ra) {
        window.WHPanels.clear(resultsHost);
        resultsHost.appendChild(window.WHPanels.makeCard(ra.passed ? "ok" : "warn", "Read-Aloud Cadence", ra.passed ? "All sentences pass breath pacing." : "Long breathless sentences: " + ra.breath_flags_count));
        (ra.breath_flags || []).forEach(function (bf) {
          resultsHost.appendChild(window.WHPanels.makeCard("warn", "Line " + bf.line + " (" + bf.hanzi + "zh/" + bf.words + "en)", bf.message + "\n" + bf.excerpt, null, function () { jumpToLine(bf.line); }));
        });
      }
    } else if (act === "despin") {
      var ds = await api("/api/editorial", { action: "de_spin", text: text }, act);
      if (ds) {
        window.WHPanels.clear(resultsHost);
        resultsHost.appendChild(window.WHPanels.makeCard("ok", "Reverse De-Spin", "Commitments: " + (ds.commitments || []).length + "\nUnbacked Hype: " + (ds.unbacked_promises || []).length + "\nOmissions: " + (ds.omissions || []).length));
        (ds.pushback_questions || []).forEach(function (q) { resultsHost.appendChild(window.WHPanels.makeCard("warn", "Pushback Question", q)); });
      }
    } else if (act === "recon") {
      var topic = titleInput.value || promptTxt || text.slice(0, 120);
      var rc = await api("/api/intake", { action: "recon", topic: topic, domain_id: dom, exemplars: [] }, act);
      if (rc) {
        window.WHPanels.clear(resultsHost);
        var ws = rc.work_study || {};
        var moves = (ws.moves || []).map(function (m) {
          if (typeof m === "string") return "- " + m;
          var lbl = m.move || m.pattern || m.name || "move";
          var detail = m.excerpt || m.rationale || "";
          return "- [" + lbl + (m.line ? " L" + m.line : "") + "] " + detail;
        }).join("\n");
        var note = ws.evidence_isolation_note || "Exemplars calibrate craft/rhythm only. Never ground author claims.";
        resultsHost.appendChild(window.WHPanels.makeCard("ok", "Task Recon (" + (rc.profile_id || dom) + ")", "Role: " + (rc.source_role || "exemplar") + " | Live search: " + (rc.live_search_status || "offline") + "\n" + note + (moves ? "\n" + moves : "")));
      }
    } else if (act === "collab_status") {
      var cs = await api("/api/collab", null, act);
      if (cs) {
        window.WHPanels.clear(resultsHost);
        var ch = cs.health || {};
        resultsHost.appendChild(window.WHPanels.makeCard(cs.ok ? "ok" : "warn", "CollabHub Bridge (:5290)", "Status: " + (cs.status || "unknown") + (ch.version ? " | Version: " + ch.version : "") + (cs.endpoint ? "\nEndpoint: " + cs.endpoint : "") + (cs.error ? "\n" + cs.error : "")));
      }
    } else if (act === "dynamic_rubric") {
      var dr = await api("/api/editorial", { action: "dynamic_rubric", text: text, domain_id: dom }, act);
      if (dr) {
        window.WHPanels.clear(resultsHost);
        var facts = dr.draft_facts || {};
        var summary = (dr.philosophy || "Non-hardcoded calibration") +
          "\nHard thresholds: " + String(Boolean(dr.hard_thresholds_applied)) +
          " | Sent mean: " + (facts.sentence_mean !== undefined ? facts.sentence_mean : 0) +
          " | Sent CV: " + (facts.sentence_cv !== undefined ? facts.sentence_cv : 0) +
          " | Avg para: " + (facts.avg_para_chars !== undefined ? facts.avg_para_chars : 0) +
          " | Dialogue spans: " + (facts.dialogue_spans || 0);
        resultsHost.appendChild(window.WHPanels.makeCard("ok", "Dynamic Rubric (" + (dr.profile_id || dom) + ")", summary));
      }
    } else if (act === "reader_check") {
      var rchPayload = applySharedBrief(
        { action: "reader_check", domain_id: dom, evidence_text: evTxt, assignment_prompt: promptTxt },
        brief
      );
      var rch = await api("/api/editorial", rchPayload, act);
      if (rch) {
        window.WHPanels.renderReaderCheck(resultsHost, rch, {
          append: false,
          domainId: dom,
          strictEvidenceProfile: Boolean(rch.strict_evidence_profile),
          hasEvidence: Boolean(evTxt.trim())
        });
      }
    } else if (act === "doctor") {
      var doc = await api("/api/doctor", null, act);
      if (doc) window.WHPanels.renderDoctor(resultsHost, doc);
    }
  }

  async function handlePublish(fmt) {
    var title = titleInput.value || "Document";
    var text = editor.value;
    var payload = { format: fmt, title: title, text: text };
    if (fmt === "redline") {
      var snaps = state.snapshots[state.activeId] || [];
      if (!snaps.length || snaps[0].text === text) {
        nextRequestGen("results");
        window.WHPanels.clear(resultsHost);
        resultsHost.appendChild(window.WHPanels.makeCard("warn", "Snapshot Baseline Required", "Click 'Snapshot' before editing, then export Redline DOCX to track real changes against your saved baseline."));
        return;
      }
      payload.text = snaps[0].text;
      payload.revised_text = text;
    }
    var res = await api("/api/publish", payload, fmt);
    if (!res) return;
    window.WHPanels.clear(resultsHost);
    if (fmt === "svg" && (res.pages_base64 || res.svg_pages) && (res.pages_base64 || res.svg_pages).length) {
      var urls = res.pages_base64
        ? res.pages_base64.map(function (b) { return "data:image/svg+xml;base64," + b; })
        : res.svg_pages.map(function (s) { return "data:image/svg+xml;charset=utf-8," + encodeURIComponent(s); });
      window.WHPanels.renderPreview(previewHost, "Typst Live SVG Preview (" + urls.length + "p)", "img_list", urls);
      resultsHost.appendChild(window.WHPanels.makeCard("ok", "Typst SVG Preview", "Rendered " + urls.length + " page(s) in " + (res.engine || "typst")));
    } else if (fmt === "wechat" && res.html) {
      window.WHPanels.renderPreview(previewHost, "WeChat Live Preview (" + (res.engine || "wenyan") + ")", "html", res.html);
      resultsHost.appendChild(window.WHPanels.makeCard("ok", "WeChat Preview Ready", "Rendered via " + (res.engine || "wenyan")));
    } else if (fmt === "slides" && res.html) {
      window.WHPanels.renderPreview(previewHost, "Slides Preview (Marp)", "html", res.html);
      resultsHost.appendChild(window.WHPanels.makeCard("ok", "Slides HTML Ready", "Compiled via Marp CLI"));
    } else if (fmt === "svg_png" && res.png_base64) {
      window.WHPanels.renderPreview(previewHost, "Social Card PNG (resvg)", "img_list", ["data:image/png;base64," + res.png_base64]);
      downloadBase64(res.png_base64, title + ".png", "image/png");
      resultsHost.appendChild(window.WHPanels.makeCard("ok", "PNG Card Rendered", "Rasterized via resvg (" + (res.byte_length || res.png_bytes || 0) + " bytes)"));
    } else if (fmt === "zhconv" && res.text !== undefined) {
      showDiff(0, text.length, text, res.text, null, false, text);
      resultsHost.appendChild(window.WHPanels.makeCard("ok", "Simplified <-> Traditional (zhconv)", "Variant: " + (res.variant || "zh-TW")));
    } else if (res.pdf_base64 || (fmt === "pdf" && res.content_base64)) {
      downloadBase64(res.pdf_base64 || res.content_base64, title + ".pdf", "application/pdf");
      resultsHost.appendChild(window.WHPanels.makeCard("ok", "PDF Exported", "Compiled via " + (res.engine || fmt)));
    } else if (res.docx_base64) {
      downloadBase64(res.docx_base64, title + ".docx", "application/vnd.openxmlformats-officedocument.wordprocessingml.document");
      resultsHost.appendChild(window.WHPanels.makeCard("ok", "DOCX Exported", "Engine: " + (res.engine || fmt)));
    } else if (res.epub_base64) {
      downloadBase64(res.epub_base64, title + ".epub", "application/epub+zip");
      resultsHost.appendChild(window.WHPanels.makeCard("ok", "EPUB 3 Exported", "Engine: " + (res.engine || fmt)));
    } else if (res.content_base64 || res.output_base64) {
      downloadBase64(res.content_base64 || res.output_base64, title + "." + fmt, "application/octet-stream");
      resultsHost.appendChild(window.WHPanels.makeCard("ok", "Converted (" + fmt + ")", "Bytes: " + (res.byte_length || res.bytes || 0)));
    } else {
      resultsHost.appendChild(window.WHPanels.makeCard(res.ok ? "ok" : "warn", "Publish: " + fmt, res.error || res.status || "Completed."));
    }
  }

  document.querySelectorAll(".mode-btn").forEach(function (btn) {
    btn.addEventListener("click", function () {
      document.body.setAttribute("data-mode", btn.getAttribute("data-set-mode"));
      document.querySelectorAll(".mode-btn").forEach(function (b) { b.classList.toggle("active", b === btn); });
    });
  });
  document.querySelectorAll(".stage-tab").forEach(function (tab) {
    tab.addEventListener("click", function () {
      var st = tab.getAttribute("data-stage");
      document.querySelectorAll(".stage-tab").forEach(function (t) { t.classList.toggle("active", t === tab); });
      document.querySelectorAll(".stage-pane").forEach(function (p) { p.classList.toggle("hidden", p.getAttribute("data-stage-pane") !== st); });
    });
  });
  document.querySelectorAll("[data-action]").forEach(function (btn) {
    btn.addEventListener("click", function () { handleAction(btn.getAttribute("data-action")); });
  });
  document.querySelectorAll("[data-pub]").forEach(function (btn) {
    btn.addEventListener("click", function () { handlePublish(btn.getAttribute("data-pub")); });
  });
  $("addSceneBtn").addEventListener("click", function () {
    var id = localId();
    state.scenes.push({ id: id, title: "Scene " + (state.scenes.length + 1), text: "" });
    switchScene(id);
    saveScenes(true);
  });
  $("saveSnapBtn").addEventListener("click", function () {
    saveScenes();
    var now = new Date();
    var lbl = now.toTimeString().slice(0, 8);
    saveSnapshot(null, { id: localId(), label: lbl, chars: editor.value.length, text: editor.value });
  });
  $("exportMdBtn").addEventListener("click", function () {
    downloadText("# " + (titleInput.value || "Draft") + "\n\n" + (editor.value || ""), (titleInput.value || "draft") + ".md", "text/markdown;charset=utf-8");
  });
  function refreshStats() {
    $("wordStats").textContent = editor.value.length + " chars";
    saveScenes();
    renderScenes();
  }

  $("kbSearchBtn").addEventListener("click", async function () {
    var q = $("kbQueryInput").value.trim();
    var r = await api("/api/kb", { action: "query", query: q }, "kb_query", { channel: "kb", host: $("kbResults") });
    if (r) window.WHPanels.renderKB($("kbResults"), r.hits || [], function (h) {
      editor.value += "\n\n> [" + (h.rel_path || h.slug) + "] " + (h.excerpt || "").slice(0, 200) + "\n";
      invalidateDoc();
      refreshStats();
    });
  });
  $("kbGraphBtn").addEventListener("click", async function () {
    var g = await api("/api/kb", { action: "graph" }, "kb_graph");
    if (g) {
      window.WHPanels.clear(resultsHost);
      var edgeCnt = g.edges_count !== undefined ? g.edges_count : Object.values(g.backlinks || {}).reduce(function (acc, a) { return acc + (a ? a.length : 0); }, 0);
      resultsHost.appendChild(window.WHPanels.makeCard("ok", "KB Backlink Graph", "Notes: " + g.notes_count + " | Edges: " + edgeCnt + " | Orphans: " + (g.orphans || []).length + " | Stale: " + (g.stale_notes || []).length));
    }
  });
  $("toggleRulesBtn").addEventListener("click", function () {
    cipherDrawer.classList.toggle("hidden");
    if (!cipherDrawer.classList.contains("hidden")) refreshCipherRules();
  });
  $("acceptDiffBtn").addEventListener("click", function () {
    var d = state.pendingDiff;
    if (!d) return;
    if (!isPendingDiffFresh(d)) {
      nextRequestGen("results");
      window.WHPanels.clear(resultsHost);
      resultsHost.appendChild(window.WHPanels.makeCard("warn", "Diff Expired", "Active scene or editor text changed since diff was computed. Re-run action."));
      closeDiff(d);
      return;
    }
    editor.value = editor.value.slice(0, d.start) + d.after + editor.value.slice(d.end);
    invalidateDoc();
    refreshStats();
  });
  $("learnDiffBtn").addEventListener("click", async function () {
    var d = state.pendingDiff;
    if (!d) return;
    if (!isPendingDiffFresh(d)) {
      nextRequestGen("results");
      window.WHPanels.clear(resultsHost);
      resultsHost.appendChild(window.WHPanels.makeCard("warn", "Diff Expired", "Active scene or editor text changed since diff was computed. Re-run action."));
      closeDiff(d);
      return;
    }
    editor.value = editor.value.slice(0, d.start) + d.after + editor.value.slice(d.end);
    invalidateDoc();
    refreshStats();
    var learned = await api("/api/diff-rules/learn", { before: d.before, after: d.after, domain_id: $("profileSelect").value, rationale: "studio-accept" }, "learn_rule", { channel: "background", host: null });
    closeDiff(d);
    if (learned && !cipherDrawer.classList.contains("hidden")) refreshCipherRules();
  });
  $("criticDiffBtn").addEventListener("click", async function () {
    var diff = state.pendingDiff;
    if (!diff) return;
    if (!isPendingDiffFresh(diff)) {
      nextRequestGen("results");
      window.WHPanels.clear(resultsHost);
      resultsHost.appendChild(window.WHPanels.makeCard("warn", "Diff Expired", "Active scene or editor text changed since diff was computed. Re-run action."));
      closeDiff(diff);
      return;
    }
    var cm = await api("/api/publish", { format: "critic_diff", text: diff.before, revised_text: diff.after }, "critic_diff");
    if (cm && cm.criticmarkup && state.pendingDiff === diff) {
      window.WHPanels.clear(resultsHost);
      resultsHost.appendChild(window.WHPanels.makeCard("ok", "CriticMarkup Diff (" + cm.changes_count + " changes)", cm.criticmarkup));
    }
  });
  $("rejectDiffBtn").addEventListener("click", function () { closeDiff(); });

  editor.addEventListener("input", function (ev) {
    invalidateDoc();
    if (ev.inputType === "insertFromPaste") state.pastedChars += (ev.data || "").length || 20;
    else state.humanChars += Math.max(1, (ev.data || "").length);
    updateAuthorship();
    refreshStats();
  });
  titleInput.addEventListener("input", function () { invalidateDoc(); saveScenes(); renderScenes(); });

  bindBriefInvalidation();
  loadScenes();
  initialScenes = JSON.stringify(state.scenes);
  initialSnapshots = JSON.stringify(state.snapshots);
  syncEditor();
  probeBackend();
})();
