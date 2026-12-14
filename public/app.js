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

  // v8/v9 remain a read-only baseline. Each write publishes ONE new immutable
  // scene + snapshot revision, then retires ONLY the exact version we edited.
  // Racing tabs can therefore create siblings, but cannot overwrite each other.
  var REV_PREFIX = "writehub_v10_scene:";
  var bases = new Map();
  var unsaved = new Set();
  var conflicts = new Set();
  var storageNotice;

  function revisionId() {
    return Array.from(crypto.getRandomValues(new Uint32Array(4))).join("-");
  }

  function scenePrefix(id) {
    return REV_PREFIX + encodeURIComponent(id) + ":";
  }

  function notice(message) {
    if (!storageNotice) {
      storageNotice = document.createElement("div");
      storageNotice.className = "card warn";
      storageNotice.setAttribute("role", "alert");
      $("leftRail").prepend(storageNotice);
    }
    storageNotice.textContent = unsaved.size
      ? "Local save failed. Export unsaved drafts as Markdown before closing or reloading."
      : message;
  }

  function revisionKeys(prefix) {
    var keys = [];
    for (var i = 0; i < localStorage.length; i++) {
      var key = localStorage.key(i);
      if (key && key.startsWith(prefix)) keys.push(key);
    }
    return keys;
  }

  function validScene(s) {
    return s && typeof s.id === "string" && s.id && !(s.id in Object.prototype)
      && typeof s.title === "string" && typeof s.text === "string";
  }

  function validSnapshots(list) {
    return Array.isArray(list) && list.every(function (snap) { return snap && typeof snap.text === "string"; });
  }

  function loadScenes() {
    var rows = new Map();
    var heads = [];
    var unreadable = false;
    try {
      var legacy = JSON.parse(localStorage.getItem(STORAGE_KEY) || localStorage.getItem("writehub_v8_scenes") || "[]");
      if (!Array.isArray(legacy)) throw new Error("Invalid scenes");
      legacy.forEach(function (scene, order) {
        if (validScene(scene)) rows.set(scene.id, { scene: scene, order: order, snapshots: [] });
        else unreadable = true;
      });
      var snapshots = JSON.parse(localStorage.getItem(SNAP_KEY) || "{}");
      rows.forEach(function (row, id) {
        if (snapshots && validSnapshots(snapshots[id])) row.snapshots = snapshots[id];
        else if (!snapshots || snapshots[id] !== undefined) unreadable = true;
      });
    } catch (_e) { unreadable = true; }
    // Treat an untouched first draft like a loaded scene, not a pending edit.
    if (!rows.size) rows.set("sc-1", {
      scene: { id: "sc-1", title: "Chapter 1 / Draft", text: "" }, order: 0, snapshots: []
    });
    try {
      revisionKeys(REV_PREFIX).forEach(function (key) {
        try {
          var row = JSON.parse(localStorage.getItem(key));
          if (!row || !validScene(row.scene) || !key.startsWith(scenePrefix(row.scene.id))
              || !validSnapshots(row.snapshots) || !Number.isFinite(row.order)) throw new Error("Invalid revision");
          heads.push({ key: key, row: row });
        } catch (_e) { unreadable = true; }
      });
    } catch (_e) { unreadable = true; }
    heads.sort(function (a, b) { return a.row.order - b.row.order || a.key.localeCompare(b.key); });
    heads.forEach(function (head) {
      var row = head.row;
      var id = row.scene.id;
      if (bases.has(id)) {
        // A sibling gets a separate editor identity. On its first edit it
        // forks into an independent scene without touching the other branch.
        id = "copy-" + head.key.slice(head.key.lastIndexOf(":") + 1);
        row.scene.id = id;
        conflicts.add(id);
      }
      rows.set(id, row);
      bases.set(id, { key: head.key });
    });
    rows.forEach(function (row, id) {
      state.scenes.push(row.scene);
      state.snapshots[id] = row.snapshots;
      bases.set(id, { key: (bases.get(id) || {}).key, order: row.order, data: JSON.stringify(row) });
    });
    state.activeId = state.scenes[0].id;
    if (unreadable) notice("Some local records could not be read. Originals were left intact.");
    else if (conflicts.size) notice("Concurrent edits recovered. Compare the Conflict copies in Scenes.");
  }

  function saveScenes() {
    var id = state.activeId;
    var cur = state.scenes.find(function (s) { return s.id === id; });
    if (!cur) return;
    cur.title = titleInput.value;
    cur.text = editor.value;
    var base = bases.get(id) || { order: Date.now() };
    var data = JSON.stringify({ scene: cur, order: base.order, snapshots: state.snapshots[id] || [] });
    if (data === base.data) {
      if (unsaved.delete(id)) notice("Last saved version restored.");
      return;
    }
    try {
      var prefix = scenePrefix(id);
      var stale = base.key ? !localStorage.getItem(base.key) : revisionKeys(prefix).length > 0;
      var key = prefix + revisionId();
      localStorage.setItem(key, data);
      bases.set(id, { key: key, order: base.order, data: data });
      var recovered = unsaved.delete(id);
      if (stale) notice("Concurrent edits kept separately. Reload to compare both drafts.");
      else if (recovered) notice("Local save recovered.");
      if (base.key) {
        try { localStorage.removeItem(base.key); }
        catch (_e) { notice("Draft saved. An earlier revision may also appear after reload."); }
      }
    } catch (_e) {
      unsaved.add(id);
      notice("");
    }
  }

  window.addEventListener("storage", function (event) {
    if (event.key && event.newValue && event.key.startsWith(scenePrefix(state.activeId))) {
      notice("Another tab saved this scene. Your edits will stay separate. Reload to compare.");
    }
  });
  window.addEventListener("beforeunload", function (event) {
    if (unsaved.size) { event.preventDefault(); event.returnValue = true; }
  });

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

  function bindBriefInvalidation() {
    var bump = function () { state.briefRev = (state.briefRev || 0) + 1; };
    SCENE_BRIEF_FIELDS.forEach(function (f) {
      var el = $(f.id);
      if (!el) return;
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
    writeBriefInputs(state.sceneBriefs[nextId] || emptyBrief());
    syncEditor();
  }

  function renderScenes() {
    var ul = $("sceneList");
    window.WHPanels.clear(ul);
    state.scenes.forEach(function (s) {
      var li = document.createElement("li");
      li.className = "scene-item" + (s.id === state.activeId ? " active" : "");
      var sp = document.createElement("span");
      sp.textContent = (conflicts.has(s.id) ? "Conflict: " : "") + (s.title || "Untitled");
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
    list.slice(0, 8).forEach(function (sn, idx) {
      host.appendChild(window.WHPanels.makeCard("ok", sn.label, sn.chars + " chars", [
        { label: "Diff / Restore", onClick: function () { showDiff(0, editor.value.length, editor.value, sn.text, null, false, editor.value); } },
        { label: "Delete", onClick: function () { list.splice(idx, 1); saveScenes(); renderSnapshots(); } }
      ]));
    });
  }

  function syncEditor() {
    var cur = state.scenes.find(function (s) { return s.id === state.activeId; }) || state.scenes[0];
    if (!cur) return;
    closeDiff();
    titleInput.value = cur.title;
    editor.value = cur.text;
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
      if (!resp.ok || (data && (data.error || (data.ok === false && path !== "/api/doctor" && path !== "/api/collab")))) {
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

    if (act === "audit") {
      var auditPayload = applySharedBrief(
        { text: text, domain_id: dom, evidence_text: evTxt, bib_text: bibTxt, assignment_prompt: promptTxt, use_oss: true },
        brief
      );
      var ar = await api("/api/audit", auditPayload, act);
      if (ar) {
        window.WHPanels.renderLint(resultsHost, ar.lint || {}, jumpToLine);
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
          "Optional Feedback Doc ID applies to Grounded Outline only and requires an explicit non-blank Platform. Enter Platform in Brief or clear Feedback Doc ID."
        ));
        return;
      }
      var prePayload = applySharedBrief(
        { action: "prewrite", topic: titleInput.value || "Draft", domain_id: dom, assignment_prompt: promptTxt, evidence_snippets: evTxt.trim() ? [evTxt] : [] },
        brief
      );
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
        resultsHost.appendChild(window.WHPanels.makeCard("", "Prewrite Outline (" + outlineMeta + ")", pr.outline_markdown || "", [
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
    var id = "sc-" + revisionId();
    state.scenes.push({ id: id, title: "Scene " + (state.scenes.length + 1), text: "" });
    switchScene(id);
    saveScenes();
  });
  $("saveSnapBtn").addEventListener("click", function () {
    var list = state.snapshots[state.activeId] || [];
    var now = new Date();
    var lbl = now.toTimeString().slice(0, 8);
    list.unshift({ label: lbl, chars: editor.value.length, text: editor.value });
    state.snapshots[state.activeId] = list.slice(0, 20);
    saveScenes();
    renderSnapshots();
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
  writeBriefInputs(emptyBrief());
  syncEditor();
  probeBackend();
})();
