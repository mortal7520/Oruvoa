/* Pure-DOM visual card & sandboxed live preview renderers (zero innerHTML, zero JSON walls). */
(function (global) {
  "use strict";

  function el(tag, cls, text) {
    var node = document.createElement(tag);
    if (cls) node.className = cls;
    if (text !== undefined && text !== null) node.textContent = String(text);
    return node;
  }

  function clear(node) {
    while (node.firstChild) node.removeChild(node.firstChild);
  }

  function makeCard(tone, title, body, actions, onClick) {
    var c = el("div", "card " + (tone || "") + (onClick ? " clickable" : ""));
    c.appendChild(el("div", "card-title", title));
    if (body) c.appendChild(el("div", "card-body", body));
    if (onClick) c.addEventListener("click", onClick);
    if (actions && actions.length) {
      var bar = el("div", "pub-btns");
      actions.forEach(function (act) {
        var b = el("button", "mini-btn", act.label);
        b.type = "button";
        b.addEventListener("click", function (ev) { ev.stopPropagation(); act.onClick(); });
        bar.appendChild(b);
      });
      c.appendChild(bar);
    }
    return c;
  }

  function renderLint(host, data, onJumpLine) {
    clear(host);
    var oss = data.oss_english || {};
    var ossDegraded = oss.status === "unavailable";
    var lkDegraded = data.link_check && data.link_check.status !== "ok";
    var tone = !data.passed ? (data.blocking_count > 0 ? "err" : "warn") : ((ossDegraded || lkDegraded) ? "warn" : "ok");
    var lk = data.link_check ? (lkDegraded ? " | Links: unavailable" : (" | Links: " + (data.link_check.errors_count || 0) + " broken")) : "";
    var summary = "Blocking: " + (data.blocking_count || 0) + " | Review: " + (data.review_count || 0) + " | OSS: " + (oss.status || "skipped") + lk;
    var title = !data.passed ? "Lint Findings (click to jump)" : (ossDegraded || lkDegraded ? "Lint Passed (Degraded OSS)" : "Lint Passed");
    host.appendChild(makeCard(tone, title, summary));
    (data.findings || []).forEach(function (f) {
      var sev = f.severity === "blocking" ? "err" : (f.severity === "review_required" ? "warn" : "");
      var head = "[" + (f.engine || "rule") + "] " + (f.rule || "") + (f.line ? " (L" + f.line + ")" : "");
      var msg = (f.message || "") + (f.match ? "\nMatch: " + f.match : "");
      host.appendChild(makeCard(sev, head, msg, null, (f.line && onJumpLine) ? function () { onJumpLine(f.line); } : null));
    });
  }

  function renderFact(host, data, onJumpLine) {
    clear(host);
    var c = data.counts || {};
    var sum = "SUPPORTED: " + (c.SUPPORTED || 0) + " | PARTIAL: " + (c.PARTIALLY_SUPPORTED || 0) + " | CONTRADICTED: " + (c.CONTRADICTED || 0) + " | UNVERIFIED: " + (c.UNVERIFIED || 0) + " | ABSTAINED: " + (c.ABSTAINED || 0);
    host.appendChild(makeCard(data.passed ? "ok" : "err", data.passed ? "Claims Verified" : "Fact Conflicts Found", sum));
    (data.claims || []).forEach(function (cl) {
      var tone = cl.verdict === "SUPPORTED" ? "ok" : (cl.verdict === "CONTRADICTED" ? "err" : "warn");
      var ev = cl.evidence_quote ? ("\nEvidence (L" + (cl.evidence_line || 0) + "): " + cl.evidence_quote) : "";
      host.appendChild(makeCard(tone, cl.verdict + " (L" + cl.line + ")", cl.claim + "\n" + cl.reason + ev, null, (cl.line && onJumpLine) ? function () { onJumpLine(cl.line); } : null));
    });
  }

  function renderCite(host, data) {
    clear(host);
    var st = data.verification_status || (data.all_verified ? "verified" : (data.passed ? "unverified_offline" : "failed"));
    var tone = st === "verified" ? "ok" : (st === "unverified_offline" ? "warn" : "err");
    var title = st === "verified" ? "Citations Verified" : (st === "unverified_offline" ? "Citations Unverified (Offline)" : "Citation / Retraction Alerts");
    var summary = "Checked: " + (data.entries_count || 0) + " | Verified: " + (data.verified_count || 0) + " | Unverified: " + (data.unverified_count || 0) + " | Live: " + (data.verify_live ? "OpenAlex+Crossref" : "offline");
    host.appendChild(makeCard(tone, title, summary));
    (data.entries || []).forEach(function (ent) {
      var etone = ent.verdict === "verified" ? "ok" : (ent.verdict === "retracted" || ent.verdict === "pulled" || ent.verdict === "hijacked_doi" ? "err" : "warn");
      host.appendChild(makeCard(etone, ent.verdict.toUpperCase() + " [" + (ent.source || "index") + "] " + (ent.doi || ent.cite_key), (ent.title ? ent.title + "\n" : "") + ent.reason));
    });
  }

  function renderDoctor(host, data) {
    clear(host);
    var oss = data.oss_engines || {};
    var eco = data.ecosystem || {};
    var ecoTxt = eco.total ? (" | Ecosystem: " + (eco.ready_count || 0) + "/" + eco.total) : "";
    host.appendChild(makeCard(data.ok ? "ok" : "warn", "WriteHub v" + (data.version || "9.0.0"), "OSS Ready: " + (oss.ready_count || 0) + "/" + (oss.total || 0) + ecoTxt));
    var engines = oss.engines || {};
    Object.keys(engines).forEach(function (k) {
      var e = engines[k];
      host.appendChild(makeCard(e.available ? "ok" : "warn", e.binary + " (" + e.license + ")", e.role + " | " + (e.available ? "READY" : "NOT INSTALLED")));
    });
  }

  function renderKB(host, hits, onInsert) {
    clear(host);
    if (!hits || !hits.length) {
      host.appendChild(makeCard("warn", "No KB hits", "Try another query or run `wh kb reindex`."));
      return;
    }
    hits.forEach(function (h) {
      host.appendChild(makeCard("ok", h.title || h.slug || h.rel_path, (h.rel_path || "") + "\n" + (h.excerpt || ""), [
        { label: "Insert Quote", onClick: function () { onInsert(h); } }
      ]));
    });
  }

  function renderPreview(host, title, kind, payload) {
    clear(host);
    host.classList.remove("hidden");
    var bar = el("div", "rail-head");
    bar.appendChild(el("h3", "", title));
    var closeBtn = el("button", "mini-btn", "Close");
    closeBtn.type = "button";
    closeBtn.addEventListener("click", function () { host.classList.add("hidden"); clear(host); });
    bar.appendChild(closeBtn);
    host.appendChild(bar);
    if (kind === "html") {
      var ifr = document.createElement("iframe");
      ifr.className = "preview-frame";
      ifr.setAttribute("sandbox", "");
      ifr.setAttribute("referrerpolicy", "no-referrer");
      ifr.srcdoc = String(payload || "").replace(/<script\b[^>]*>[\s\S]*?<\/script>/gi, "");
      host.appendChild(ifr);
    } else if (kind === "img_list") {
      (payload || []).forEach(function (src) {
        var img = document.createElement("img");
        img.className = "preview-img";
        img.alt = title;
        img.src = src;
        host.appendChild(img);
      });
    }
  }

  function renderCipherRules(host, rules, onToggle, onDelete) {
    clear(host);
    if (!rules || !rules.length) {
      host.appendChild(makeCard("", "No learned CIPHER rules yet", "Edit a suggestion and click 'Accept & Learn Rule'."));
      return;
    }
    rules.forEach(function (r) {
      var st = r.enabled ? "ACTIVE" : "PAUSED";
      host.appendChild(makeCard(r.enabled ? "ok" : "warn", st + " (" + r.hits + "x)", r.before_pat + " -> " + r.after_pat, [
        { label: r.enabled ? "Pause" : "Enable", onClick: function () { onToggle(r.rule_key, !r.enabled); } },
        { label: "Delete", onClick: function () { onDelete(r.rule_key); } }
      ]));
    });
  }

  global.WHPanels = { clear: clear, makeCard: makeCard, renderLint: renderLint, renderFact: renderFact, renderCite: renderCite, renderDoctor: renderDoctor, renderKB: renderKB, renderPreview: renderPreview, renderCipherRules: renderCipherRules };
})(window);
