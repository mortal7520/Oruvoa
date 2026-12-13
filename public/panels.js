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

  function summarizeFact(data) {
    var d = data || {};
    var c = d.counts || {};
    var claims = Array.isArray(d.claims) ? d.claims : [];
    var hasCounts = Boolean(d.counts && Object.keys(d.counts).length);
    var supported = hasCounts ? (Number(c.SUPPORTED) || 0) : claims.filter(function (cl) { return cl && cl.verdict === "SUPPORTED"; }).length;
    var partial = hasCounts ? (Number(c.PARTIALLY_SUPPORTED) || 0) : claims.filter(function (cl) { return cl && cl.verdict === "PARTIALLY_SUPPORTED"; }).length;
    var contradicted = hasCounts ? (Number(c.CONTRADICTED) || 0) : claims.filter(function (cl) { return cl && cl.verdict === "CONTRADICTED"; }).length;
    var unverified = hasCounts ? (Number(c.UNVERIFIED) || 0) : claims.filter(function (cl) { return cl && cl.verdict === "UNVERIFIED"; }).length;
    var abstained = hasCounts ? (Number(c.ABSTAINED) || 0) : claims.filter(function (cl) { return cl && cl.verdict === "ABSTAINED"; }).length;
    var caveats = Array.isArray(d.caveat_warnings) ? d.caveat_warnings : [];
    var semanticCount = claims.filter(function (cl) { return Boolean(cl && cl.needs_semantic_review); }).length;
    var needsSemantic = Boolean(d.needs_semantic_review) || semanticCount > 0;
    var hasCaveats = caveats.length > 0;
    var detached = d.status === "detached" || d.status === "module_detached";

    var tone = "ok";
    var title = "Claims Matched Evidence";
    if (detached) {
      tone = "warn";
      title = "Fact Check Detached";
    } else if (d.passed === false || contradicted > 0 || unverified > 0) {
      tone = "err";
      title = contradicted > 0 ? "Fact Conflicts Found" : "Unverified Claims Found";
    } else if (partial > 0) {
      tone = "warn";
      title = "Partially Supported (Review Required)";
    } else if (supported === 0) {
      tone = "warn";
      title = abstained > 0 ? "All Claims Abstained (Not Checked)" : "No Supported Claims Found";
    } else if (needsSemantic && hasCaveats) {
      tone = "warn";
      title = "Needs Semantic Review & Caveat Gaps";
    } else if (hasCaveats) {
      tone = "warn";
      title = "Caveat Gaps Detected (Review Required)";
    } else if (needsSemantic) {
      tone = "warn";
      title = "Deterministic Match Only (Needs Semantic Review)";
    } else if (abstained > 0) {
      tone = "ok";
      title = "Supported Claims Matched (" + abstained + " Abstained)";
    }

    var lines = [];
    if (detached) {
      lines.push("stages.truth is detached. Supplied material remains pending verification.");
    } else {
      lines.push(
        "SUPPORTED: " + supported +
        " | PARTIAL: " + partial +
        " | CONTRADICTED: " + contradicted +
        " | UNVERIFIED: " + unverified +
        " | ABSTAINED: " + abstained
      );
      if (needsSemantic) {
        lines.push(
          semanticCount > 0
            ? ("Needs semantic review: " + semanticCount + " claim(s) matched deterministic checks only (wording differs from evidence).")
            : "Needs semantic review: deterministic match only (wording differs from evidence)."
        );
      }
      if (hasCaveats) {
        lines.push(
          "Caveat gaps (" + caveats.length + "): " + caveats.map(function (w) {
            return "L" + (w.line || 0) + " missing '" + (w.missing_caveat || "") + "'" + (w.card_id ? " (" + w.card_id + ")" : "");
          }).join(" | ")
        );
      }
    }

    return {
      tone: tone,
      title: title,
      summary: lines.join("\n"),
      needsSemantic: needsSemantic,
      semanticCount: semanticCount,
      caveats: caveats
    };
  }

  function renderFact(host, data, onJumpLine) {
    clear(host);
    var d = data || {};
    var info = summarizeFact(d);
    host.appendChild(makeCard(info.tone, info.title, info.summary));
    var caveats = info.caveats || [];
    var matchedCaveats = {};
    (d.claims || []).forEach(function (cl) {
      var rowCaveats = [];
      caveats.forEach(function (w, idx) {
        var lineMatch = Number(w.line) === Number(cl.line);
        var cardMatch = !w.card_id || !cl.evidence_card_id || w.card_id === cl.evidence_card_id;
        if (lineMatch && cardMatch) {
          rowCaveats.push(w);
          matchedCaveats[idx] = true;
        }
      });
      var rowNeedsSem = Boolean(cl.needs_semantic_review);
      var hasRowCav = rowCaveats.length > 0;
      var tone = "warn";
      var label = String(cl.verdict || "UNKNOWN");
      if (cl.verdict === "CONTRADICTED") {
        tone = "err";
        label = "CONTRADICTED";
      } else if (cl.verdict === "UNVERIFIED") {
        tone = "err";
        label = "UNVERIFIED - No Matching Evidence";
      } else if (cl.verdict === "PARTIALLY_SUPPORTED") {
        tone = "warn";
        label = "PARTIALLY SUPPORTED - Review Required";
      } else if (cl.verdict === "ABSTAINED") {
        tone = "warn";
        label = "ABSTAINED - Not Checked";
      } else if (cl.verdict === "SUPPORTED") {
        if (rowNeedsSem && hasRowCav) {
          tone = "warn";
          label = "SUPPORTED - Needs Semantic Review & Caveat Gap";
        } else if (hasRowCav) {
          tone = "warn";
          label = "SUPPORTED - Caveat Gap";
        } else if (rowNeedsSem) {
          tone = "warn";
          label = "SUPPORTED - Needs Semantic Review";
        } else {
          tone = "ok";
          label = "SUPPORTED";
        }
      }
      var parts = [cl.claim || ""];
      if (cl.reason) parts.push(cl.reason);
      if (rowNeedsSem) parts.push("Status: Deterministic match only (wording differs, needs semantic review).");
      if (hasRowCav) {
        parts.push("Caveat gap: missing " + rowCaveats.map(function (w) { return "'" + (w.missing_caveat || "") + "'"; }).join(", "));
      }
      if (cl.evidence_quote) {
        parts.push("Evidence (L" + (cl.evidence_line || 0) + "): " + cl.evidence_quote);
      }
      host.appendChild(makeCard(tone, label + " (L" + (cl.line || 0) + ")", parts.join("\n"), null, (cl.line && onJumpLine) ? function () { onJumpLine(cl.line); } : null));
    });
    caveats.forEach(function (w, idx) {
      if (!matchedCaveats[idx]) {
        host.appendChild(makeCard("warn", "Caveat Gap (L" + (w.line || 0) + ")", "Missing caveat '" + (w.missing_caveat || "") + "'" + (w.card_id ? " from " + w.card_id : "") + ".", null, (w.line && onJumpLine) ? function () { onJumpLine(w.line); } : null));
      }
    });
  }

  function renderReaderCheck(host, data, opts) {
    var o = opts || {};
    if (!o.append) clear(host);
    var d = data || {};
    var pid = d.profile_id || o.domainId || "everyday_bilingual";
    var loc = d.locale || "";
    var scope = Array.isArray(d.machine_checked_scope) ? d.machine_checked_scope : [];
    var isAuditAttached = d.mode === "audit_attached_prompts" || scope.length > 0;
    var strictEv = o.strictEvidenceProfile !== undefined ? Boolean(o.strictEvidenceProfile) : Boolean(d.strict_evidence_profile);

    if (strictEv && !o.hasEvidence && !o.append) {
      host.appendChild(makeCard(
        "warn",
        "Strict Evidence Hint (" + pid + ")",
        "This profile expects grounded source material. Paste source material in 2. Truth (pending verification) and run Full Audit or 5-State Fact Check."
      ));
    }

    if (scope.length) {
      host.appendChild(makeCard("", "Completed Automated Checks (" + scope.length + ")", scope.map(function (s) { return "- " + s; }).join("\n")));
    }

    var lines = [];
    if (!isAuditAttached && o.hasEvidence) {
      lines.push("Supplied material: pending verification (not checked by Reader Check).");
    }
    var qs = Array.isArray(d.questions_for_author) ? d.questions_for_author : [];
    if (qs.length) {
      if (lines.length) lines.push("");
      qs.forEach(function (q, i) { lines.push((i + 1) + ". " + q); });
    }
    if (d.boundary_note) {
      if (lines.length) lines.push("");
      lines.push(d.boundary_note);
    }

    var title = (isAuditAttached ? "Reader Prompts - Self-Check Only (" : "Reader Prompts - Static Self-Check Only (") +
      pid + (loc ? " | " + loc : "") + ")";
    host.appendChild(makeCard("", title, lines.join("\n")));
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
    host.appendChild(makeCard(data.ok ? "ok" : "warn", "WriteHub v" + (data.version || "9.1.0"), "OSS Ready: " + (oss.ready_count || 0) + "/" + (oss.total || 0) + ecoTxt));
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

  global.WHPanels = { clear: clear, makeCard: makeCard, renderLint: renderLint, summarizeFact: summarizeFact, renderFact: renderFact, renderReaderCheck: renderReaderCheck, renderCite: renderCite, renderDoctor: renderDoctor, renderKB: renderKB, renderPreview: renderPreview, renderCipherRules: renderCipherRules };
})(window);
