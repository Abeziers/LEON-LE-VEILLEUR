/* LEON le Veilleur — interface (JS vanilla, sans dépendance).
 * Sécurité : aucune chaîne non fiable n'est injectée via innerHTML ; le DOM est
 * construit avec createElement/textContent et seuls les liens http(s) sont autorisés.
 */
(function () {
  "use strict";

  // ---------------------------------------------------------------- constantes
  var CATEGORIES = [
    { value: "web", label: "Web" },
    { value: "news", label: "Actualités" },
    { value: "social", label: "Réseaux sociaux" },
    { value: "company", label: "Entreprises" },
    { value: "legal", label: "Annonces légales" },
    { value: "encyclopedia", label: "Encyclopédie" },
    { value: "code", label: "Code" }
  ];
  var CATEGORY_LABELS = {};
  CATEGORIES.forEach(function (c) { CATEGORY_LABELS[c.value] = c.label; });

  var DEFAULT_PURPOSES = [
    { value: "due_diligence", label: "Vérification d'un partenaire / fournisseur" },
    { value: "recruitment", label: "Vérification du parcours d'un candidat" },
    { value: "journalism", label: "Travail journalistique" },
    { value: "self_check", label: "Recherche sur soi-même (e-réputation)" },
    { value: "security", label: "Prévention de la fraude / sécurité" },
    { value: "other", label: "Autre" }
  ];

  var FIELD_LABELS = {
    first_name: "Prénom", last_name: "Nom", company: "Entreprise", city: "Ville",
    country: "Pays", keywords: "Mots-clés", basis: "Finalité", note: "Justification",
    purpose: "Finalité", query: "Personne recherchée", connectors: "Sources"
  };

  // ---------------------------------------------------------------- état
  var state = {
    legal: null,
    purposeLabels: {},
    connectors: [],
    connectorNames: {},
    report: null,
    activeCategory: "all",
    minRelevance: 0,
    textFilter: "",
    sort: "relevance"
  };

  // ---------------------------------------------------------------- utilitaires
  function $(id) { return document.getElementById(id); }

  /** Crée un élément ; attrs: propriétés simples ; children: noeuds ou chaînes (textContent). */
  function el(tag, attrs, children) {
    var node = document.createElement(tag);
    if (attrs) {
      Object.keys(attrs).forEach(function (k) {
        var v = attrs[k];
        if (v === null || v === undefined || v === false) return;
        if (k === "className") node.className = v;
        else if (k === "text") node.textContent = v;
        else if (k === "dataset") Object.keys(v).forEach(function (d) { node.dataset[d] = v[d]; });
        else node.setAttribute(k, v === true ? "" : String(v));
      });
    }
    if (children !== undefined && children !== null) {
      (Array.isArray(children) ? children : [children]).forEach(function (c) {
        if (c === null || c === undefined || c === false) return;
        node.appendChild(typeof c === "string" || typeof c === "number" ? document.createTextNode(String(c)) : c);
      });
    }
    return node;
  }

  function clear(node) { while (node.firstChild) node.removeChild(node.firstChild); }

  /** Retourne l'URL normalisée si elle est en http(s), sinon null. */
  function safeUrl(raw) {
    if (typeof raw !== "string" || !raw) return null;
    try {
      var u = new URL(raw, window.location.origin);
      if (u.protocol === "http:" || u.protocol === "https:") return u.href;
    } catch (e) { /* URL invalide */ }
    return null;
  }

  function externalLink(url, text) {
    var href = safeUrl(url);
    if (!href) return document.createTextNode(text);
    return el("a", { href: href, target: "_blank", rel: "noopener noreferrer nofollow" }, text);
  }

  var dateFmt = new Intl.DateTimeFormat("fr-FR", { dateStyle: "long" });
  var dateTimeFmt = new Intl.DateTimeFormat("fr-FR", { dateStyle: "medium", timeStyle: "short" });

  function parseDate(v) {
    if (!v) return null;
    var d = new Date(v);
    return isNaN(d.getTime()) ? null : d;
  }
  function fmtDate(v) { var d = parseDate(v); return d ? dateFmt.format(d) : "—"; }
  function fmtDateTime(v) { var d = parseDate(v); return d ? dateTimeFmt.format(d) : "—"; }

  function purposeLabel(value) { return state.purposeLabels[value] || value || "—"; }
  function connectorName(id) { return state.connectorNames[id] || id; }

  function humanizeKey(k) {
    var s = String(k).replace(/_/g, " ");
    return s.charAt(0).toUpperCase() + s.slice(1);
  }

  function attrValue(v) {
    if (v === null || v === undefined) return "—";
    if (Array.isArray(v)) return v.join(", ");
    if (typeof v === "boolean") return v ? "oui" : "non";
    return String(v);
  }

  // ---------------------------------------------------------------- API
  function ApiError(status, data, message) {
    this.status = status; this.data = data; this.message = message;
  }

  function api(method, path, body) {
    var opts = { method: method, headers: { "Accept": "application/json" } };
    if (body !== undefined) {
      opts.headers["Content-Type"] = "application/json";
      opts.body = JSON.stringify(body);
    }
    return fetch(path, opts).then(function (res) {
      if (res.status === 204) return null;
      return res.text().then(function (txt) {
        var data = null;
        if (txt) { try { data = JSON.parse(txt); } catch (e) { data = txt; } }
        if (!res.ok) throw new ApiError(res.status, data, errorMessages(res.status, data).join(" "));
        return data;
      });
    }, function () {
      throw new ApiError(0, null, "Impossible de joindre le serveur.");
    });
  }

  /** Transforme une réponse d'erreur (FastAPI : {detail: str | [{loc,msg}]}) en messages lisibles. */
  function errorMessages(status, data) {
    var msgs = [];
    var detail = data && typeof data === "object" ? data.detail : data;
    if (Array.isArray(detail)) {
      detail.forEach(function (d) {
        if (!d || typeof d !== "object") { msgs.push(String(d)); return; }
        var loc = Array.isArray(d.loc) ? d.loc.filter(function (p) { return p !== "body" && typeof p === "string"; }) : [];
        var field = loc.length ? (FIELD_LABELS[loc[loc.length - 1]] || loc[loc.length - 1]) : "";
        msgs.push((field ? field + " : " : "") + (d.msg || "valeur invalide"));
      });
    } else if (typeof detail === "string" && detail) {
      msgs.push(detail);
    } else if (detail && typeof detail === "object" && detail.message) {
      msgs.push(String(detail.message));
    }
    if (!msgs.length) {
      if (status === 404) msgs.push("Rapport introuvable (peut-être expiré ou supprimé).");
      else if (status === 422) msgs.push("Données invalides.");
      else if (status >= 500) msgs.push("Erreur interne du serveur (" + status + ").");
      else msgs.push("Erreur " + status + ".");
    }
    return msgs;
  }

  // ---------------------------------------------------------------- chargement initial
  function loadLegal() {
    return api("GET", "/api/legal").then(function (legal) {
      state.legal = legal || {};
      var purposes = Array.isArray(state.legal.purposes) && state.legal.purposes.length ? state.legal.purposes : DEFAULT_PURPOSES;
      fillPurposes(purposes);
      $("legal-notice").textContent = state.legal.notice || "";
      if (state.legal.retention_days !== undefined && state.legal.retention_days !== null) {
        $("legal-retention").textContent = "Durée de conservation des rapports : " + state.legal.retention_days +
          " jour(s), puis suppression automatique. Vous pouvez supprimer un rapport à tout moment.";
      }
    }).catch(function (err) {
      fillPurposes(DEFAULT_PURPOSES);
      $("legal-notice").textContent = "Mentions RGPD indisponibles : " + err.message;
    });
  }

  function fillPurposes(purposes) {
    var sel = $("purpose_basis");
    clear(sel);
    sel.appendChild(el("option", { value: "" }, "— Choisir une finalité —"));
    state.purposeLabels = {};
    purposes.forEach(function (p) {
      var value = typeof p === "string" ? p : p.value;
      var label = typeof p === "string" ? p : (p.label || p.value);
      state.purposeLabels[value] = label;
      sel.appendChild(el("option", { value: value }, label));
    });
  }

  function loadConnectors() {
    var box = $("connectors-list");
    return api("GET", "/api/connectors").then(function (list) {
      state.connectors = Array.isArray(list) ? list : [];
      state.connectorNames = {};
      clear(box);
      if (!state.connectors.length) {
        box.appendChild(el("p", { className: "muted" }, "Aucun connecteur disponible."));
        return;
      }
      state.connectors.forEach(function (c) {
        state.connectorNames[c.id] = c.name || c.id;
        var configured = c.configured !== false;
        var input = el("input", { type: "checkbox", name: "connector", value: c.id, disabled: !configured });
        input.checked = configured;
        var info = el("span", null, [
          el("strong", null, c.name || c.id),
          c.description ? el("small", null, c.description) : null,
          configured ? null : el("small", {
            className: "missing",
            title: Array.isArray(c.required_settings) && c.required_settings.length ? "Variables requises : " + c.required_settings.join(", ") : null
          }, "clé API manquante")
        ]);
        box.appendChild(el("label", { className: "connector-item" + (configured ? "" : " disabled") }, [input, info]));
      });
      var all = el("button", { type: "button", className: "btn btn-small btn-ghost" }, "Tout cocher");
      var none = el("button", { type: "button", className: "btn btn-small btn-ghost" }, "Tout décocher");
      all.addEventListener("click", function () { setAllConnectors(true); });
      none.addEventListener("click", function () { setAllConnectors(false); });
      box.appendChild(el("div", { className: "connectors-actions" }, [all, none]));
    }).catch(function (err) {
      clear(box);
      box.appendChild(el("p", { className: "muted" }, "Connecteurs indisponibles : " + err.message + " (toutes les sources configurées seront utilisées)."));
    });
  }

  function setAllConnectors(checked) {
    document.querySelectorAll('#connectors-list input[name="connector"]').forEach(function (i) {
      if (!i.disabled) i.checked = checked;
    });
  }

  // ---------------------------------------------------------------- formulaire
  function showFormErrors(msgs) {
    var box = $("form-errors");
    clear(box);
    if (!msgs || !msgs.length) { box.hidden = true; return; }
    box.appendChild(el("strong", null, "La recherche n'a pas pu être lancée :"));
    box.appendChild(el("ul", null, msgs.map(function (m) { return el("li", null, m); })));
    box.hidden = false;
    box.scrollIntoView({ block: "nearest" });
  }

  function markInvalid(id, invalid) {
    var node = $(id);
    if (!node) return;
    if (invalid) node.setAttribute("aria-invalid", "true"); else node.removeAttribute("aria-invalid");
  }

  function readForm() {
    var errors = [];
    var v = function (id) { return $(id).value.trim(); };
    var first = v("first_name"), last = v("last_name");
    var company = v("company"), city = v("city"), country = v("country").toUpperCase();
    var keywords = v("keywords").split(",").map(function (s) { return s.trim(); }).filter(Boolean);
    var basis = $("purpose_basis").value;
    var note = v("purpose_note");
    var certified = $("certify").checked;

    markInvalid("first_name", !first); if (!first) errors.push("Le prénom est obligatoire.");
    markInvalid("last_name", !last); if (!last) errors.push("Le nom est obligatoire.");
    var badCountry = country && !/^[A-Z]{2}$/.test(country);
    markInvalid("country", badCountry); if (badCountry) errors.push("Le pays doit être un code à 2 lettres (ex. FR).");
    var tooMany = keywords.length > 10;
    markInvalid("keywords", tooMany); if (tooMany) errors.push("10 mots-clés au maximum.");
    markInvalid("purpose_basis", !basis); if (!basis) errors.push("Veuillez choisir une finalité.");
    var shortNote = note.length < 10;
    markInvalid("purpose_note", shortNote); if (shortNote) errors.push("La justification doit comporter au moins 10 caractères.");
    markInvalid("certify", !certified); if (!certified) errors.push("Vous devez certifier disposer d'un intérêt légitime et respecter le RGPD.");

    var payload = {
      query: {
        first_name: first,
        last_name: last,
        company: company || null,
        city: city || null,
        country: country || null,
        keywords: keywords
      },
      purpose: { basis: basis, note: note }
    };

    var boxes = document.querySelectorAll('#connectors-list input[name="connector"]');
    if (boxes.length) {
      var selected = [];
      var enabledCount = 0;
      boxes.forEach(function (b) { if (!b.disabled) { enabledCount++; if (b.checked) selected.push(b.value); } });
      if (enabledCount && !selected.length) errors.push("Sélectionnez au moins une source (options avancées).");
      // N'envoie la liste que si l'utilisateur a restreint la sélection.
      if (selected.length && selected.length < enabledCount) payload.connectors = selected;
    }
    return { errors: errors, payload: payload };
  }

  function setBusy(busy) {
    $("submit-btn").disabled = busy;
    $("progress").hidden = !busy;
    document.querySelectorAll("#search-form fieldset, #search-form details").forEach(function (f) {
      if (f.tagName === "FIELDSET") f.disabled = busy;
    });
  }

  var progressTimer = null;
  function startProgress() {
    var t0 = Date.now();
    var txt = $("progress-text");
    txt.textContent = "Interrogation des sources en cours… (jusqu'à ~20 s)";
    progressTimer = window.setInterval(function () {
      var s = Math.round((Date.now() - t0) / 1000);
      txt.textContent = "Interrogation des sources en cours… " + s + " s écoulée(s)";
    }, 1000);
  }
  function stopProgress() { if (progressTimer) window.clearInterval(progressTimer); progressTimer = null; }

  function onSubmit(ev) {
    ev.preventDefault();
    var r = readForm();
    if (r.errors.length) { showFormErrors(r.errors); return; }
    showFormErrors(null);
    setBusy(true);
    startProgress();
    api("POST", "/api/searches", r.payload).then(function (report) {
      showReport(report);
      loadHistory();
    }).catch(function (err) {
      showFormErrors(err instanceof ApiError ? errorMessages(err.status, err.data) : [String(err)]);
    }).then(function () {
      stopProgress();
      setBusy(false);
    });
  }

  // ---------------------------------------------------------------- rapport
  function showReport(report) {
    state.report = report;
    state.activeCategory = "all";
    state.minRelevance = 0;
    state.textFilter = "";
    state.sort = "relevance";
    renderReport();
    highlightHistory();
    var section = $("report-section");
    section.hidden = false;
    section.scrollIntoView({ behavior: "smooth", block: "start" });
  }

  function renderReport() {
    var section = $("report-section");
    clear(section);
    var r = state.report;
    if (!r) { section.hidden = true; return; }
    var q = r.query || {};
    var p = r.purpose || {};
    var findings = Array.isArray(r.findings) ? r.findings : [];
    var fullName = q.full_name || ((q.first_name || "") + " " + (q.last_name || "")).trim();

    // En-tête
    var meta = el("dl", { className: "meta" });
    function addMeta(k, v) { if (v) { meta.appendChild(el("dt", null, k)); meta.appendChild(el("dd", null, v)); } }
    addMeta("Finalité", purposeLabel(p.basis));
    addMeta("Justification", p.note);
    var hints = [q.company, q.city, q.country].filter(Boolean).join(" · ");
    addMeta("Indices", hints + (q.keywords && q.keywords.length ? (hints ? " · " : "") + "mots-clés : " + q.keywords.join(", ") : ""));
    addMeta("Créé le", fmtDateTime(r.created_at));
    addMeta("Expire le", fmtDateTime(r.expires_at));
    addMeta("Résultats", String(findings.length));

    var exportJson = el("a", { className: "btn btn-small", href: exportUrl(r.id, "json"), download: "" }, "Exporter JSON");
    var exportMd = el("a", { className: "btn btn-small", href: exportUrl(r.id, "markdown"), download: "" }, "Exporter Markdown");
    var delBtn = el("button", { type: "button", className: "btn btn-small btn-danger" }, "Supprimer ce rapport");
    var confirmBox = el("div", { className: "confirm-box alert alert-error", role: "alertdialog", "aria-live": "assertive" });
    confirmBox.hidden = true;
    delBtn.addEventListener("click", function () { buildDeleteConfirm(confirmBox, r.id, delBtn); });

    var head = el("div", { className: "card" }, [
      el("div", { className: "report-head" }, [
        el("div", null, [
          el("h2", { id: "report-title" }, "Rapport : " + fullName),
          el("p", { className: "muted small" }, "Identifiant " + r.id)
        ]),
        el("div", { className: "report-actions" }, [exportJson, exportMd, delBtn])
      ]),
      meta,
      confirmBox,
      renderStatuses(r.statuses || [])
    ]);
    section.appendChild(head);

    // Barre de filtres
    var slider = el("input", { type: "range", min: "0", max: "100", step: "5", value: String(state.minRelevance), id: "f-min" });
    var sliderOut = el("output", { for: "f-min" }, state.minRelevance + " %");
    var text = el("input", { type: "search", id: "f-text", placeholder: "Filtrer le texte…", value: state.textFilter });
    var sort = el("select", { id: "f-sort" }, [
      el("option", { value: "relevance" }, "Pertinence"),
      el("option", { value: "date" }, "Date (plus récent)")
    ]);
    sort.value = state.sort;
    var toolbar = el("div", { className: "toolbar card" }, [
      el("label", { className: "field" }, [el("span", null, ["Pertinence minimale : ", sliderOut]), slider]),
      el("label", { className: "field" }, [el("span", null, "Recherche dans les résultats"), text]),
      el("label", { className: "field" }, [el("span", null, "Trier par"), sort])
    ]);
    section.appendChild(toolbar);

    var tabs = el("div", { className: "tabs", role: "tablist", "aria-label": "Catégories" });
    var list = el("div", { className: "findings", id: "findings-list", role: "tabpanel" });
    section.appendChild(tabs);
    section.appendChild(list);

    function refresh() { renderTabs(tabs, findings, refresh); renderFindings(list, findings); }
    slider.addEventListener("input", function () {
      state.minRelevance = Number(slider.value) || 0;
      sliderOut.textContent = state.minRelevance + " %";
      refresh();
    });
    text.addEventListener("input", function () { state.textFilter = text.value; refresh(); });
    sort.addEventListener("change", function () { state.sort = sort.value; refresh(); });
    refresh();
  }

  function exportUrl(id, format) {
    return "/api/searches/" + encodeURIComponent(id) + "/export?format=" + encodeURIComponent(format);
  }

  function buildDeleteConfirm(box, id, delBtn) {
    clear(box);
    var yes = el("button", { type: "button", className: "btn btn-small btn-danger" }, "Oui, supprimer définitivement");
    var no = el("button", { type: "button", className: "btn btn-small" }, "Annuler");
    var msg = el("span", null, "Supprimer ce rapport ? Cette action est irréversible (droit à l'effacement).");
    box.appendChild(msg); box.appendChild(yes); box.appendChild(no);
    box.hidden = false;
    delBtn.disabled = true;
    no.focus();
    no.addEventListener("click", function () { box.hidden = true; clear(box); delBtn.disabled = false; delBtn.focus(); });
    yes.addEventListener("click", function () {
      yes.disabled = true; no.disabled = true;
      api("DELETE", "/api/searches/" + encodeURIComponent(id)).then(function () {
        state.report = null;
        var section = $("report-section");
        clear(section);
        section.appendChild(el("div", { className: "alert alert-info", role: "status" }, "Le rapport a été supprimé."));
        loadHistory();
      }).catch(function (err) {
        msg.textContent = "Échec de la suppression : " + err.message;
        yes.disabled = false; no.disabled = false;
      });
    });
  }

  function renderStatuses(statuses) {
    var wrap = el("div", null, el("h3", { className: "small muted" }, "Sources interrogées"));
    if (!statuses.length) { wrap.appendChild(el("p", { className: "muted small" }, "Aucun statut disponible.")); return wrap; }
    var chips = el("div", { className: "chips" });
    statuses.forEach(function (s) {
      var cls, label;
      if (s.skipped) { cls = "skipped"; label = "ignoré (clé manquante)"; }
      else if (s.ok) { cls = "ok"; label = "ok"; }
      else { cls = "error"; label = "erreur"; }
      var details = connectorName(s.connector) + " — " + label +
        (s.message ? " : " + s.message : "") +
        " — " + (s.count || 0) + " résultat(s) en " + (s.duration_ms || 0) + " ms";
      chips.appendChild(el("span", { className: "chip " + cls, title: details, tabindex: "0", "aria-label": details }, [
        connectorName(s.connector) + " · " + label + (s.skipped ? "" : " · " + (s.count || 0) + " · " + formatDuration(s.duration_ms))
      ]));
    });
    wrap.appendChild(chips);
    return wrap;
  }

  function formatDuration(ms) {
    ms = Number(ms) || 0;
    return ms >= 1000 ? (ms / 1000).toFixed(1).replace(".", ",") + " s" : ms + " ms";
  }

  function findingText(f) {
    var parts = [f.title, f.summary, f.url, f.source && f.source.name];
    var a = f.attributes || {};
    Object.keys(a).forEach(function (k) { if (k !== "relevance_reasons") parts.push(attrValue(a[k])); });
    return parts.filter(Boolean).join(" ").toLowerCase();
  }

  function filtered(findings, ignoreCategory) {
    var min = state.minRelevance / 100;
    var needle = state.textFilter.trim().toLowerCase();
    return findings.filter(function (f) {
      if (!ignoreCategory && state.activeCategory !== "all" && f.category !== state.activeCategory) return false;
      var rel = typeof f.relevance === "number" ? f.relevance : 0;
      if (min > 0 && rel < min - 1e-9) return false;
      if (needle && findingText(f).indexOf(needle) === -1) return false;
      return true;
    });
  }

  function sortFindings(list) {
    var copy = list.slice();
    if (state.sort === "date") {
      copy.sort(function (a, b) {
        var da = parseDate(a.published_at), db = parseDate(b.published_at);
        if (!da && !db) return (b.relevance || 0) - (a.relevance || 0);
        if (!da) return 1;
        if (!db) return -1;
        return db - da;
      });
    } else {
      copy.sort(function (a, b) { return (b.relevance || 0) - (a.relevance || 0); });
    }
    return copy;
  }

  function renderTabs(tabs, findings, refresh) {
    clear(tabs);
    var visible = filtered(findings, true);
    var counts = { all: visible.length };
    visible.forEach(function (f) { counts[f.category] = (counts[f.category] || 0) + 1; });
    var cats = [{ value: "all", label: "Tout" }].concat(CATEGORIES);
    // Catégories inconnues éventuelles
    findings.forEach(function (f) {
      if (f.category && !CATEGORY_LABELS[f.category] && !cats.some(function (c) { return c.value === f.category; })) {
        cats.push({ value: f.category, label: humanizeKey(f.category) });
      }
    });
    cats.forEach(function (c) {
      var btn = el("button", {
        type: "button", className: "tab", role: "tab",
        "aria-selected": state.activeCategory === c.value ? "true" : "false"
      }, [c.label, el("span", { className: "count" }, "(" + (counts[c.value] || 0) + ")")]);
      btn.addEventListener("click", function () { state.activeCategory = c.value; refresh(); });
      tabs.appendChild(btn);
    });
  }

  function renderFindings(list, findings) {
    clear(list);
    var items = sortFindings(filtered(findings, false));
    if (!items.length) {
      list.appendChild(el("p", { className: "empty card" }, findings.length ? "Aucun résultat ne correspond aux filtres." : "Aucun résultat trouvé pour cette personne."));
      return;
    }
    items.forEach(function (f) { list.appendChild(renderFinding(f)); });
  }

  function relevanceBadge(f) {
    var a = f.attributes || {};
    var reasons = Array.isArray(a.relevance_reasons) ? a.relevance_reasons
      : (typeof a.relevance_reasons === "string" && a.relevance_reasons ? [a.relevance_reasons] : []);
    if (typeof f.relevance !== "number") {
      return el("span", { className: "badge r-none", title: "Pertinence non évaluée" }, "n/d");
    }
    var pct = Math.round(f.relevance * 100);
    var cls = f.relevance >= 0.7 ? "r-high" : f.relevance >= 0.4 ? "r-mid" : "r-low";
    var title = "Pertinence estimée : " + pct + " %" + (reasons.length ? "\n• " + reasons.join("\n• ") : "");
    return el("span", { className: "badge " + cls, title: title, tabindex: "0", "aria-label": title }, pct + " %");
  }

  function sourceLine(src, prefix) {
    if (!src) return el("p", { className: "source" }, prefix + "non renseignée");
    var name = src.name || src.connector || "source inconnue";
    var link = src.url ? externalLink(src.url, name) : document.createTextNode(name);
    var line = el("p", { className: "source" });
    line.appendChild(document.createTextNode(prefix));
    line.appendChild(link);
    if (src.retrieved_at) line.appendChild(document.createTextNode(" · récupéré le " + fmtDateTime(src.retrieved_at)));
    line.appendChild(document.createTextNode(" · licence " + (src.license || "non précisée")));
    return line;
  }

  function renderFinding(f) {
    var titleText = f.title || "(sans titre)";
    var href = safeUrl(f.url);
    var h = el("h3", null, href ? externalLink(href, titleText) : titleText);
    var head = el("div", { className: "finding-head" }, [
      el("div", null, [
        el("span", { className: "cat-tag" }, CATEGORY_LABELS[f.category] || f.category || ""),
        f.published_at ? el("span", { className: "date" }, fmtDate(f.published_at)) : null,
        h,
        href ? el("p", { className: "url" }, href) : null
      ]),
      relevanceBadge(f)
    ]);
    var card = el("article", { className: "finding" }, [head]);
    if (f.summary) card.appendChild(el("p", { className: "summary" }, f.summary));

    var a = f.attributes || {};
    var keys = Object.keys(a).filter(function (k) { return k !== "relevance_reasons" && a[k] !== null && a[k] !== "" && !(Array.isArray(a[k]) && !a[k].length); });
    if (keys.length) {
      var dl = el("dl", { className: "attrs" });
      keys.forEach(function (k) {
        dl.appendChild(el("dt", null, humanizeKey(k)));
        var v = a[k];
        var vs = attrValue(v);
        dl.appendChild(el("dd", null, typeof v === "string" && /^https?:\/\//i.test(v) ? externalLink(v, v) : vs));
      });
      card.appendChild(dl);
    }

    card.appendChild(sourceLine(f.source, "Source : "));
    var also = Array.isArray(f.also_seen_in) ? f.also_seen_in : [];
    if (also.length) {
      var p = el("p", { className: "source" }, "Confirmé aussi par : ");
      also.forEach(function (s, i) {
        if (i) p.appendChild(document.createTextNode(", "));
        var name = (s && (s.name || s.connector)) || "source";
        p.appendChild(s && s.url ? externalLink(s.url, name) : document.createTextNode(name));
        var extra = [];
        if (s && s.retrieved_at) extra.push("récupéré le " + fmtDate(s.retrieved_at));
        if (s && s.license) extra.push("licence " + s.license);
        if (extra.length) p.appendChild(document.createTextNode(" (" + extra.join(", ") + ")"));
      });
      card.appendChild(p);
    }
    return card;
  }

  // ---------------------------------------------------------------- historique
  function loadHistory() {
    var ul = $("history-list");
    return api("GET", "/api/searches").then(function (items) {
      clear(ul);
      items = Array.isArray(items) ? items : [];
      if (!items.length) {
        ul.appendChild(el("li", { className: "muted small" }, "Aucune recherche conservée."));
        return;
      }
      items.forEach(function (it) {
        var btn = el("button", { type: "button" }, [
          el("strong", null, it.full_name || it.id),
          el("small", null, purposeLabel(it.purpose_basis) + " · " + (it.findings_count || 0) + " résultat(s)"),
          el("small", null, "Créé le " + fmtDateTime(it.created_at)),
          el("small", null, "Expire le " + fmtDate(it.expires_at))
        ]);
        btn.addEventListener("click", function () { openReport(it.id); });
        ul.appendChild(el("li", { className: "history-item", dataset: { id: String(it.id) } }, btn));
      });
      highlightHistory();
    }).catch(function (err) {
      clear(ul);
      ul.appendChild(el("li", { className: "muted small" }, "Historique indisponible : " + err.message));
    });
  }

  function highlightHistory() {
    var current = state.report && String(state.report.id);
    document.querySelectorAll("#history-list .history-item").forEach(function (li) {
      li.classList.toggle("active", li.dataset.id === current);
    });
  }

  function openReport(id) {
    var section = $("report-section");
    clear(section);
    section.hidden = false;
    section.appendChild(el("p", { className: "progress card" }, [el("span", { className: "spinner", "aria-hidden": "true" }), "Chargement du rapport…"]));
    api("GET", "/api/searches/" + encodeURIComponent(id)).then(showReport).catch(function (err) {
      clear(section);
      section.appendChild(el("div", { className: "alert alert-error", role: "alert" }, "Impossible d'ouvrir le rapport : " + err.message));
      if (err.status === 404) loadHistory();
    });
    if (window.matchMedia("(max-width: 900px)").matches) toggleHistory(false);
  }

  function toggleHistory(force) {
    var panel = $("history-panel");
    var btn = $("history-toggle");
    var open = typeof force === "boolean" ? force : panel.classList.contains("collapsed");
    panel.classList.toggle("collapsed", !open);
    btn.setAttribute("aria-expanded", open ? "true" : "false");
  }

  // ---------------------------------------------------------------- init
  function init() {
    $("search-form").addEventListener("submit", onSubmit);
    var note = $("purpose_note");
    note.addEventListener("input", function () {
      $("note-counter").textContent = note.value.length + " / 1000";
      if (note.value.trim().length >= 10) markInvalid("purpose_note", false);
    });
    $("certify").addEventListener("change", function () { if ($("certify").checked) markInvalid("certify", false); });
    ["first_name", "last_name", "purpose_basis"].forEach(function (id) {
      $(id).addEventListener("input", function () { if ($(id).value.trim()) markInvalid(id, false); });
    });
    $("history-refresh").addEventListener("click", loadHistory);
    $("history-toggle").addEventListener("click", function () { toggleHistory(); });
    $("history-panel").classList.add("collapsed"); // replié par défaut sur mobile (CSS ne l'applique que < 900px)

    loadLegal();
    loadConnectors();
    loadHistory();
  }

  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", init);
  else init();

  // Exposé uniquement pour les tests hors navigateur.
  if (typeof window !== "undefined") window.__leon = { safeUrl: safeUrl, errorMessages: errorMessages };
})();
