/* WriteHub v9.0 Studio: 4-Stage Workflow, Offline Mode, Per-Scene Snapshots, Provenance Brief & Live Sandboxed Preview. */
(function () {
  "use strict";
  var STORAGE_KEY = "writehub_v9_scenes";
  var SNAP_KEY = "writehub_v9_snapshots";
  var state = { live: false, scenes: [], snapshots: {}, activeId: "", humanChars: 0, pastedChars: 0, pendingDiff: null };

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
      }
      var snaps = JSON.parse(localStorage.getItem(SNAP_KEY) || "{}");
      if (snaps && typeof snaps === "object") state.snapshots = snaps;
    } catch (_e) { /* ignore storage errors */ }
    if (!state.scenes.length) {
      state.scenes = [{ id: "sc-1", title: "Chapter 1 / Draft", text: "" }];
      state.activeId = "sc-1";
    }
  }

  function saveScenes() {
    var cur = state.scenes.find(function (s) { return s.id === state.activeId; });
    if (cur) { cur.title = titleInput.value; cur.text = editor.value; }
    try {
      localStorage.setItem(STORAGE_KEY, JSON.stringify(state.scenes));
      localStorage.setItem(SNAP_KEY, JSON.stringify(state.snapshots));
    } catch (_e) {
      if (resultsHost && window.WHPanels && !state.quotaWarned) {
        state.quotaWarned = true;
        resultsHost.insertBefore(window.WHPanels.makeCard("warn", "Local Storage Quota Full", "Browser localStorage quota reached; export Markdown (.md) or trim old snapshots to avoid losing edits."), resultsHost.firstChild);
      }
    }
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
      li.addEventListener("click", function () { saveScenes(); closeDiff(); state.activeId = s.id; state.docRev = (state.docRev || 0) + 1; syncEditor(); });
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

  function offlineFallbackCard(act) {
    window.WHPanels.clear(resultsHost);
    var txt = editor.value || "";
    var lines = txt ? txt.split("\n").length : 0;
    var msg = "Offline mode active (local :5292 not running).\n" +
      "Document stats: " + txt.length + " chars, " + lines + " lines.\n" +
      "Available offline: Scenes, Snapshots, Export .md, Selection Diff.\n" +
      "Run `wh serve` locally for 25 OSS engines + live audit (" + act + ").";
    resultsHost.appendChild(window.WHPanels.makeCard("warn", "Offline Local Mode", msg));
  }

  async function api(path, payload, actLabel) {
    if (!state.live) {
      offlineFallbackCard(actLabel || path);
      return null;
    }
    var ctrl = typeof AbortController !== "undefined" ? new AbortController() : null;
    var timeoutMs = (path === "/api/publish" || path === "/api/audit") ? 45000 : 25000;
    var timer = ctrl ? setTimeout(function () { ctrl.abort(); }, timeoutMs) : null;
    try {
      var opts = payload ? { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload) } : { method: "GET" };
      if (ctrl) opts.signal = ctrl.signal;
      var resp = await fetch(path, opts);
      var data = await resp.json();
      if (!resp.ok || (data && (data.error || (data.ok === false && path !== "/api/doctor" && path !== "/api/collab")))) {
        window.WHPanels.clear(resultsHost);
        var hdr = "Error" + (resp.ok ? "" : " (" + resp.status + ")");
        resultsHost.appendChild(window.WHPanels.makeCard("err", hdr, (data && (data.error || data.status)) || resp.statusText));
        return null;
      }
      return data;
    } catch (err) {
      window.WHPanels.clear(resultsHost);
      resultsHost.appendChild(window.WHPanels.makeCard("err", "Request Failed", err && err.name === "AbortError" ? ("Request timed out after " + Math.round(timeoutMs / 1000) + "s.") : String(err && err.message ? err.message : err)));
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
          badge.textContent = "Local :5292 Live (v" + (j.version || "9.0.0") + ")";
          badge.className = "badge live";
          var pr = await fetch("/api/profiles", { cache: "no-store" });
          if (pr.ok) {
            var pd = await pr.json();
            var sel = $("profileSelect");
            if (pd && Array.isArray(pd.profiles) && pd.profiles.length) {
              var prevVal = sel.value || "everyday_bilingual";
              window.WHPanels.clear(sel);
              pd.profiles.forEach(function (item) {
                var o = document.createElement("option");
                o.value = item.id;
                o.textContent = item.label;
                sel.appendChild(o);
              });
              sel.value = pd.profiles.some(function (p) { return p.id === prevVal; }) ? prevVal : "everyday_bilingual";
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

  function showDiff(start, end, before, after, drift, allowLearn, snapshot, sceneId, docRev) {
    var targetScene = sceneId !== undefined ? sceneId : state.activeId;
    var targetRev = docRev !== undefined ? docRev : (state.docRev || 0);
    if (targetScene !== state.activeId || targetRev !== (state.docRev || 0)) {
      window.WHPanels.clear(resultsHost);
      resultsHost.appendChild(window.WHPanels.makeCard("warn", "Diff Expired", "Active scene or document changed before diff arrived. Re-run action."));
      return;
    }
    state.pendingDiff = {
      sceneId: targetScene,
      docRev: targetRev,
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
  }

  function closeDiff() { state.pendingDiff = null; diffDrawer.classList.add("hidden"); }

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
    var d = await api("/api/diff-rules", null, "cipher");
    if (!d) return;
    window.WHPanels.renderCipherRules(
      cipherDrawer,
      d.rules || [],
      async function (key, enabled) { await api("/api/diff-rules/toggle", { rule_key: key, enabled: enabled }); refreshCipherRules(); },
      async function (key) { await api("/api/diff-rules/delete", { rule_key: key }); refreshCipherRules(); }
    );
  }

  async function handleAction(act) {
    var dom = $("profileSelect").value;
    var text = editor.value;
    var promptTxt = ($("promptInput") && $("promptInput").value) || "";
    var evTxt = ($("evidenceInput") && $("evidenceInput").value) || "";
    var bibTxt = ($("bibInput") && $("bibInput").value) || "";

    if (act === "audit") {
      var ar = await api("/api/audit", { text: text, domain_id: dom, evidence_text: evTxt, bib_text: bibTxt, assignment_prompt: promptTxt, use_oss: true }, act);
      if (ar) {
        window.WHPanels.renderLint(resultsHost, ar.lint || {}, jumpToLine);
        if (ar.passed === false) {
          resultsHost.insertBefore(
            window.WHPanels.makeCard("err", "Full Audit Blocked", "One or more truth, citation, provenance, or blocking lint gates failed."),
            resultsHost.firstChild
          );
        }
        if (ar.fact_verify && ar.fact_verify.claims && ar.fact_verify.claims.length) {
          var fc = ar.fact_verify.counts || {};
          resultsHost.appendChild(window.WHPanels.makeCard(ar.fact_verify.passed ? "ok" : "err", "Fact Audit", "SUPPORTED: " + (fc.SUPPORTED || 0) + " | CONTRADICTED: " + (fc.CONTRADICTED || 0) + " | UNVERIFIED: " + (fc.UNVERIFIED || 0)));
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
          resultsHost.appendChild(window.WHPanels.makeCard("ok", "Reader Check (" + ar.reader_check.profile_id + ")", (ar.reader_check.questions_for_author || []).join("\n") + "\n\n" + (ar.reader_check.boundary_note || "")));
        }
      }
    } else if (act === "prewrite") {
      var pr = await api("/api/intake", { action: "prewrite", topic: titleInput.value || "Draft", domain_id: dom, assignment_prompt: promptTxt, evidence_snippets: evTxt ? [evTxt] : [] }, act);
      if (pr) {
        window.WHPanels.clear(resultsHost);
        resultsHost.appendChild(window.WHPanels.makeCard("ok", "Grounded Prewrite Outline", pr.outline_markdown || "", [
          { label: "Insert into Editor", onClick: function () { editor.value = (pr.outline_markdown || "") + "\n" + editor.value; saveScenes(); } }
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
      var reqScene = state.activeId;
      var reqRev = state.docRev || 0;
      var pl = await api("/api/polish", { text: slice, domain_id: dom, mode: activePolishMode(), use_oss: true }, act);
      if (pl) {
        if (pl.changed) showDiff(hasSel ? s : 0, hasSel ? e : text.length, slice, pl.polished_text, pl.stylometric_drift, true, text, reqScene, reqRev);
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
      var topic = titleInput.value || ($("promptInput") ? $("promptInput").value : "") || text.slice(0, 120);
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
        var note = ws.evidence_isolation_note || "Exemplars calibrate craft/rhythm only; NEVER ground author claims.";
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
      var rch = await api("/api/editorial", { action: "reader_check", domain_id: dom, evidence_text: $("evidenceInput") ? $("evidenceInput").value : "", assignment_prompt: $("promptInput") ? $("promptInput").value : "" }, act);
      if (rch) {
        window.WHPanels.clear(resultsHost);
        resultsHost.appendChild(window.WHPanels.makeCard("ok", "Reader Check (" + (rch.profile_id || dom) + ")", (rch.questions_for_author || []).map(function (q, i) { return (i + 1) + ". " + q; }).join("\n") + "\n\n" + (rch.boundary_note || "")));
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
    saveScenes();
    var id = "sc-" + Date.now();
    state.scenes.push({ id: id, title: "Scene " + (state.scenes.length + 1), text: "" });
    state.activeId = id;
    syncEditor();
    saveScenes();
  });
  $("saveSnapBtn").addEventListener("click", function () {
    saveScenes();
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
    var r = await api("/api/kb", { action: "query", query: q }, "kb_query");
    if (r) window.WHPanels.renderKB($("kbResults"), r.hits || [], function (h) {
      editor.value += "\n\n> [" + (h.rel_path || h.slug) + "] " + (h.excerpt || "").slice(0, 200) + "\n";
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
    if (!state.pendingDiff) return;
    if (state.pendingDiff.sceneId !== state.activeId || state.pendingDiff.docRev !== (state.docRev || 0) || editor.value !== state.pendingDiff.snapshot) {
      window.WHPanels.clear(resultsHost);
      resultsHost.appendChild(window.WHPanels.makeCard("warn", "Diff Expired", "Active scene or editor text changed since diff was computed. Re-run action."));
      closeDiff();
      return;
    }
    editor.value = editor.value.slice(0, state.pendingDiff.start) + state.pendingDiff.after + editor.value.slice(state.pendingDiff.end);
    state.docRev = (state.docRev || 0) + 1;
    refreshStats();
    closeDiff();
  });
  $("learnDiffBtn").addEventListener("click", async function () {
    if (!state.pendingDiff) return;
    if (state.pendingDiff.sceneId !== state.activeId || state.pendingDiff.docRev !== (state.docRev || 0) || editor.value !== state.pendingDiff.snapshot) {
      closeDiff();
      return;
    }
    var d = state.pendingDiff;
    editor.value = editor.value.slice(0, d.start) + d.after + editor.value.slice(d.end);
    state.docRev = (state.docRev || 0) + 1;
    refreshStats();
    await api("/api/diff-rules/learn", { before: d.before, after: d.after, domain_id: $("profileSelect").value, rationale: "studio-accept" });
    closeDiff();
    if (!cipherDrawer.classList.contains("hidden")) refreshCipherRules();
  });
  $("criticDiffBtn").addEventListener("click", async function () {
    if (!state.pendingDiff) return;
    var cm = await api("/api/publish", { format: "critic_diff", text: state.pendingDiff.before, revised_text: state.pendingDiff.after }, "critic_diff");
    if (cm && cm.criticmarkup) {
      window.WHPanels.clear(resultsHost);
      resultsHost.appendChild(window.WHPanels.makeCard("ok", "CriticMarkup Diff (" + cm.changes_count + " changes)", cm.criticmarkup));
    }
  });
  $("rejectDiffBtn").addEventListener("click", closeDiff);

  editor.addEventListener("input", function (ev) {
    state.docRev = (state.docRev || 0) + 1;
    if (ev.inputType === "insertFromPaste") state.pastedChars += (ev.data || "").length || 20;
    else state.humanChars += Math.max(1, (ev.data || "").length);
    updateAuthorship();
    refreshStats();
  });
  titleInput.addEventListener("input", function () { saveScenes(); renderScenes(); });

  loadScenes();
  syncEditor();
  probeBackend();
})();
