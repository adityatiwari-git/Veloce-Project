(function () {
  "use strict";
  const frame = document.getElementById("preview-frame");
  const jsonBox = document.getElementById("inline-json");
  const desktopBtn = document.getElementById("frame-desktop");
  const mobileBtn = document.getElementById("frame-mobile");
  if (!frame || !jsonBox || !desktopBtn || !mobileBtn || !window.veloce) return;
  const previewUrl = frame.getAttribute("src");
  let siteState = {};
  let contentDirty = false;
  let jsonDirty = false;
  let inFlight = false;
  let savedScrollY = 0;
  let fadeTimeout;
  let fieldId = 0;

  try {
    const parsed = JSON.parse(jsonBox.value || "{}");
    siteState = parsed && typeof parsed === "object" && !Array.isArray(parsed) ? parsed : {};
  } catch (_e) { siteState = {}; }

  window.addEventListener("beforeunload", (e) => {
    if (contentDirty || jsonDirty) { e.preventDefault(); e.returnValue = ""; }
  });
  jsonBox.addEventListener("input", () => { jsonDirty = true; });
  document.querySelector('[data-tab-pane="content"]').addEventListener("input", () => { contentDirty = true; });

  const setViewport = (isMobile) => {
    frame.classList.toggle("is-mobile", isMobile);
    desktopBtn.setAttribute("aria-pressed", String(!isMobile));
    mobileBtn.setAttribute("aria-pressed", String(isMobile));
    desktopBtn.style.borderColor = isMobile ? "" : "var(--accent)";
    mobileBtn.style.borderColor = isMobile ? "var(--accent)" : "";
  };
  desktopBtn.addEventListener("click", () => setViewport(false));
  mobileBtn.addEventListener("click", () => setViewport(true));

  frame.addEventListener("load", () => {
    clearTimeout(fadeTimeout);
    frame.classList.remove("is-fading");
    try { frame.contentWindow.scrollTo(0, savedScrollY); } catch (_e) {}
  });

  function reloadFrame(msg) {
    try { savedScrollY = frame.contentWindow.scrollY || 0; } catch (_e) { savedScrollY = 0; }
    frame.classList.add("is-fading");
    clearTimeout(fadeTimeout);
    fadeTimeout = setTimeout(() => frame.classList.remove("is-fading"), 5000);
    // Always restore the known preview URL rather than reloading a location
    // the owner may have navigated to inside the iframe.
    frame.src = previewUrl;
    if (msg) window.veloce.showToast(msg);
  }

  async function postJsonForm(url, params) {
    const res = await fetch(url, {
      method: "POST",
      headers: { "X-CSRFToken": window.veloce.getCsrfToken(), "Content-Type": "application/x-www-form-urlencoded" },
      body: new URLSearchParams(params),
    });
    const ct = res.headers.get("content-type") || "";
    const data = ct.includes("application/json") ? await res.json() : { error: "Unexpected server response." };
    return { ok: res.ok && data && data.ok === true, data: data || {} };
  }

  async function saveDesign(params, activeBtn, groupSelector) {
    if (inFlight) { window.veloce.showToast("Please wait for your current save.", true); return; }
    if (jsonDirty && !window.confirm("Updating the design will discard unsaved JSON edits. Continue?")) return;
    inFlight = true;
    try {
      const { ok, data } = await postJsonForm(frame.dataset.designUrl, params);
      if (ok) {
        document.querySelectorAll(groupSelector).forEach((b) => {
          const active = b === activeBtn;
          b.classList.toggle("is-active", active);
          b.setAttribute("aria-pressed", String(active));
        });
        siteState.design = data.design;
        jsonDirty = false;
        jsonBox.value = JSON.stringify(siteState, null, 2);
        reloadFrame("Look updated.");
      } else {
        window.veloce.showToast(data.error || "Could not update design.", true);
      }
    } catch (_e) {
      window.veloce.showToast("Network error while saving design.", true);
    } finally {
      inFlight = false;
    }
  }

  document.querySelectorAll("[data-design-theme]").forEach((b) => b.addEventListener("click", () => saveDesign({ theme: b.dataset.designTheme }, b, "[data-design-theme]")));
  document.querySelectorAll("[data-design-accent]").forEach((b) => b.addEventListener("click", () => saveDesign({ accent: b.dataset.designAccent }, b, "[data-design-accent]")));
  document.querySelectorAll("[data-design-surface]").forEach((b) => b.addEventListener("click", () => saveDesign({ surface: b.dataset.designSurface }, b, "[data-design-surface]")));
  document.querySelectorAll("[data-design-font]").forEach((b) => b.addEventListener("click", () => saveDesign({ font_pair: b.dataset.designFont }, b, "[data-design-font]")));

  function mkField(label, val, cls, isArea) {
    const wrap = document.createElement("div");
    wrap.className = "field";
    wrap.style.marginBottom = "0.55rem";
    const lbl = document.createElement("label");
    lbl.textContent = label;
    const inp = document.createElement(isArea ? "textarea" : "input");
    inp.id = "studio-field-" + (++fieldId);
    lbl.htmlFor = inp.id;
    if (!isArea) {
      inp.type = cls === "f-url" ? "url" : "text";
      if (cls === "f-url") { inp.pattern = "https://.*"; inp.title = "Use an https:// URL"; }
    }
    else inp.style.minHeight = "62px";
    inp.className = cls;
    inp.value = val || "";
    wrap.appendChild(lbl);
    wrap.appendChild(inp);
    return wrap;
  }

  function addRepeatCard(containerId, title, fields, values) {
    const box = document.getElementById(containerId);
    const card = document.createElement("div");
    card.className = "repeat-item";
    const head = document.createElement("div");
    head.className = "repeat-head";
    const span = document.createElement("span");
    span.textContent = title;
    const rm = document.createElement("button");
    rm.type = "button";
    rm.className = "mini-remove";
    rm.textContent = "Remove";
    rm.addEventListener("click", () => { card.remove(); contentDirty = true; });
    head.appendChild(span);
    head.appendChild(rm);
    card.appendChild(head);
    const v = values && typeof values === "object" ? values : {};
    fields.forEach(([key, label, isArea]) => {
      const val = key === "title" && !v.title && v.name ? v.name : v[key];
      card.appendChild(mkField(label, val, "f-" + key, !!isArea));
    });
    box.appendChild(card);
  }

  const defs = {
    "ed-links": ["Link", [["label", "Label"], ["url", "URL (https://)"]], 10],
    "ed-projects": ["Project", [["title", "Title"], ["url", "URL (https://)"], ["description", "Description", true]], 15],
    "ed-experience": ["Experience", [["role", "Role"], ["company", "Company"], ["period", "Period"], ["summary", "Summary", true]], 15],
    "ed-education": ["Education", [["degree", "Degree"], ["institution", "Institution"], ["period", "Period"]], 10],
    "ed-publications": ["Publication", [["title", "Title"], ["venue", "Venue"], ["year", "Year"], ["url", "DOI / PDF URL"]], 20],
  };

  function hydrateVisual() {
    document.getElementById("ed_name").value = siteState.name || "";
    document.getElementById("ed_headline").value = siteState.headline || "";
    document.getElementById("ed_location").value = siteState.location || "";
    document.getElementById("ed_email").value = siteState.email || "";
    document.getElementById("ed_orcid").value = siteState.orcid_url || "";
    document.getElementById("ed_bio").value = siteState.bio || "";
    document.getElementById("ed_skills").value = Array.isArray(siteState.skills) ? siteState.skills.join(", ") : "";
    document.getElementById("ed_coursework").value = Array.isArray(siteState.coursework) ? siteState.coursework.join(", ") : "";
    const map = [["ed-links", "links"], ["ed-projects", "projects"], ["ed-experience", "experience"], ["ed-education", "education"], ["ed-publications", "publications"]];
    map.forEach(([cid, key]) => {
      document.getElementById(cid).replaceChildren();
      const items = Array.isArray(siteState[key]) ? siteState[key] : [];
      items.forEach((item) => {
        const normalized = key === "education" && typeof item === "string" ? { degree: item } : item;
        if (normalized && typeof normalized === "object") addRepeatCard(cid, defs[cid][0], defs[cid][1], normalized);
      });
    });
  }
  hydrateVisual();

  [["add-link-btn", "ed-links"], ["add-project-btn", "ed-projects"], ["add-exp-btn", "ed-experience"], ["add-edu-btn", "ed-education"], ["add-pub-btn", "ed-publications"]].forEach(([bid, cid]) => {
    document.getElementById(bid).addEventListener("click", () => {
      if (document.getElementById(cid).children.length >= defs[cid][2]) {
        window.veloce.showToast("This section has reached its item limit.", true);
        return;
      }
      addRepeatCard(cid, defs[cid][0], defs[cid][1]);
      contentDirty = true;
    });
  });

  function readRepeat(containerId) {
    const fields = defs[containerId][1];
    return Array.from(document.querySelectorAll("#" + containerId + " .repeat-item")).map((card) => {
      const obj = {};
      fields.forEach(([key]) => { obj[key] = (card.querySelector(".f-" + key) || {}).value || ""; });
      return obj;
    });
  }

  async function persistSiteJson(payloadText, errId, btnId) {
    if (inFlight) { window.veloce.showToast("Please wait for your current save.", true); return; }
    inFlight = true;
    const btn = document.getElementById(btnId);
    const errBox = document.getElementById(errId);
    errBox.style.display = "none";
    if (btn) btn.disabled = true;
    try {
      const { ok, data } = await postJsonForm(frame.dataset.editUrl, { site_json: payloadText });
      if (ok) {
        siteState = data.site_json;
        jsonBox.value = JSON.stringify(siteState, null, 2);
        contentDirty = false;
        jsonDirty = false;
        hydrateVisual();
        const design = siteState.design || {};
        [["accent", "[data-design-accent]", "designAccent"], ["surface", "[data-design-surface]", "designSurface"], ["font_pair", "[data-design-font]", "designFont"]].forEach(([key, selector, attr]) => {
          document.querySelectorAll(selector).forEach((b) => {
            const active = b.dataset[attr] === design[key];
            b.classList.toggle("is-active", active);
            b.setAttribute("aria-pressed", String(active));
          });
        });
        reloadFrame("Changes saved.");
      } else {
        errBox.textContent = data.error || "Could not save edits.";
        errBox.style.display = "block";
      }
    } catch (_e) {
      errBox.textContent = "Network error while saving changes.";
      errBox.style.display = "block";
    } finally {
      if (btn) btn.disabled = false;
      inFlight = false;
    }
  }

  document.getElementById("save-visual-btn").addEventListener("click", () => {
    if (jsonDirty && !window.confirm("Saving content will discard unsaved JSON edits. Continue?")) return;
    const invalid = document.querySelector('#studio-content input:invalid, #studio-content textarea:invalid');
    if (invalid) { invalid.reportValidity(); return; }
    const payload = {
      name: document.getElementById("ed_name").value,
      headline: document.getElementById("ed_headline").value,
      location: document.getElementById("ed_location").value,
      email: document.getElementById("ed_email").value,
      orcid_url: document.getElementById("ed_orcid").value,
      bio: document.getElementById("ed_bio").value,
      skills: document.getElementById("ed_skills").value.split(",").map((s) => s.trim()).filter(Boolean),
      coursework: document.getElementById("ed_coursework").value.split(",").map((s) => s.trim()).filter(Boolean),
      design: siteState.design || { accent: "cobalt", surface: "paper", font_pair: "modern" },
      links: readRepeat("ed-links"),
      projects: readRepeat("ed-projects"),
      experience: readRepeat("ed-experience"),
      education: readRepeat("ed-education"),
      publications: readRepeat("ed-publications"),
    };
    persistSiteJson(JSON.stringify(payload), "visual-error", "save-visual-btn");
  });

  document.getElementById("save-inline-btn").addEventListener("click", () => {
    if (contentDirty && !window.confirm("Saving JSON will discard unsaved visual content edits. Continue?")) return;
    persistSiteJson(jsonBox.value, "inline-error", "save-inline-btn");
  });

  const regenForm = document.getElementById("regen-form");
  const regenSubmit = document.getElementById("regen-submit");
  if (regenForm && regenSubmit) {
    const initiallyDisabled = regenSubmit.disabled;
    window.addEventListener("pageshow", () => { regenSubmit.disabled = initiallyDisabled; });
    regenForm.addEventListener("submit", (e) => {
      const input = document.getElementById("regen_pdf");
      const file = input.files && input.files[0];
      if (!file || !file.name.toLowerCase().endsWith(".pdf") || file.size <= 0 || file.size > 5 * 1024 * 1024) {
        e.preventDefault();
        window.veloce.showToast("Please choose a valid PDF file under 5 MB.", true);
        input.focus();
        return;
      }
      if ((contentDirty || jsonDirty) && !window.confirm("Regeneration replaces existing content and discards unsaved edits. Continue?")) { e.preventDefault(); return; }
      contentDirty = false;
      jsonDirty = false;
      regenSubmit.disabled = true;
    });
  }
})();
