/* Veloce progressive enhancement helpers (vanilla JS, zero dependencies). */
(function () {
  "use strict";
  document.documentElement.classList.add("js-ready");

  function getCsrfToken() {
    const field = document.querySelector('input[name="csrfmiddlewaretoken"]');
    if (field && field.value) return field.value;
    const match = document.cookie.match(/(?:^|;\s*)(?:__Host-veloce-csrftoken|csrftoken)=([^;]+)/);
    if (!match) return "";
    try {
      return decodeURIComponent(match[1]);
    } catch (_e) {
      return "";
    }
  }

  function showToast(message, isError) {
    let stack = document.getElementById("toast-stack");
    if (!stack) {
      stack = document.createElement("div");
      stack.id = "toast-stack";
      stack.className = "toast-stack";
      document.body.appendChild(stack);
    }
    const toast = document.createElement("div");
    toast.className = "toast" + (isError ? " is-error" : "");
    toast.setAttribute("role", isError ? "alert" : "status");
    toast.textContent = message;
    stack.appendChild(toast);
    requestAnimationFrame(() => toast.classList.add("is-visible"));
    setTimeout(() => {
      toast.classList.remove("is-visible");
      setTimeout(() => toast.remove(), 240);
    }, 3200);
  }

  window.veloce = { getCsrfToken, showToast };

  // Register PWA service worker on the main host only
  if ("serviceWorker" in navigator && document.querySelector('link[rel="manifest"]')) {
    window.addEventListener("load", () => {
      navigator.serviceWorker.register("/sw.js", { scope: "/" }).catch(() => {});
    });
  }

  // Mobile nav drawer with Escape, outside click, link close, and resize reset
  const menuBtn = document.querySelector("[data-menu-toggle]");
  const drawer = document.getElementById("mobile-drawer");
  if (menuBtn && drawer) {
    const setMenu = (open) => {
      drawer.classList.toggle("is-open", open);
      menuBtn.setAttribute("aria-expanded", String(open));
    };
    menuBtn.addEventListener("click", () => setMenu(!drawer.classList.contains("is-open")));
    drawer.querySelectorAll("a").forEach((link) => link.addEventListener("click", () => setMenu(false)));
    document.addEventListener("click", (e) => {
      if (drawer.classList.contains("is-open") && !drawer.contains(e.target) && !menuBtn.contains(e.target)) {
        setMenu(false);
      }
    });
    document.addEventListener("keydown", (e) => {
      if (e.key === "Escape" && drawer.classList.contains("is-open")) {
        setMenu(false);
        menuBtn.focus();
      }
    });
    const mq = window.matchMedia && window.matchMedia("(min-width: 780px)");
    if (mq && mq.addEventListener) {
      mq.addEventListener("change", (ev) => { if (ev.matches) setMenu(false); });
    }
  }

  // Smooth scroll reveal (with print fallback)
  const reveals = document.querySelectorAll(".reveal");
  if ("IntersectionObserver" in window && reveals.length) {
    const obs = new IntersectionObserver(
      (entries) => {
        entries.forEach((entry) => {
          if (entry.isIntersecting) {
            entry.target.classList.add("is-visible");
            obs.unobserve(entry.target);
          }
        });
      },
      { threshold: 0.06, rootMargin: "0px 0px -20px 0px" }
    );
    reveals.forEach((el) => obs.observe(el));
    window.addEventListener("beforeprint", () => reveals.forEach((el) => el.classList.add("is-visible")));
  } else {
    reveals.forEach((el) => el.classList.add("is-visible"));
  }

  // Landing interactive hero showcase with WCAG dark-mode accent pairs
  const miniPortfolio = document.getElementById("hero-mini-portfolio");
  if (miniPortfolio) {
    const swatches = document.querySelectorAll("[data-hero-swatch]");
    const tabs = document.querySelectorAll("[data-hero-layout]");
    const darkToggle = document.getElementById("hero-dark-toggle");
    const applyHeroSwatch = (btn) => {
      if (!btn) return;
      const isDark = miniPortfolio.classList.contains("is-dark");
      const accent = isDark ? (btn.getAttribute("data-hero-dark-accent") || btn.getAttribute("data-hero-swatch")) : btn.getAttribute("data-hero-swatch");
      const soft = isDark ? (btn.getAttribute("data-hero-dark-soft") || btn.getAttribute("data-hero-soft")) : btn.getAttribute("data-hero-soft");
      miniPortfolio.style.setProperty("--mp-accent", accent);
      miniPortfolio.style.setProperty("--mp-soft", soft);
      miniPortfolio.style.setProperty("--mp-on-accent", isDark ? "#0b1220" : "#ffffff");
    };
    swatches.forEach((btn) => {
      btn.addEventListener("click", () => {
        swatches.forEach((b) => {
          const active = b === btn;
          b.classList.toggle("is-active", active);
          b.setAttribute("aria-pressed", String(active));
        });
        applyHeroSwatch(btn);
      });
    });
    tabs.forEach((btn) => {
      btn.addEventListener("click", () => {
        tabs.forEach((b) => {
          const active = b === btn;
          b.classList.toggle("is-active", active);
          b.setAttribute("aria-pressed", String(active));
        });
        const mode = btn.getAttribute("data-hero-layout");
        miniPortfolio.classList.toggle("is-bento", mode === "bento");
        miniPortfolio.classList.toggle("is-editorial", mode === "editorial");
      });
    });
    if (darkToggle) {
      darkToggle.addEventListener("click", () => {
        const isDark = miniPortfolio.classList.toggle("is-dark");
        darkToggle.textContent = isDark ? "Light" : "Dark";
        darkToggle.setAttribute("aria-pressed", String(isDark));
        applyHeroSwatch(document.querySelector("[data-hero-swatch].is-active"));
      });
    }
  }

  // Password toggles with ARIA state
  document.querySelectorAll("[data-password-toggle]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const input = document.getElementById(btn.getAttribute("data-password-toggle"));
      if (!input) return;
      const showing = input.type === "text";
      input.type = showing ? "password" : "text";
      btn.textContent = showing ? "Show" : "Hide";
      btn.setAttribute("aria-pressed", String(!showing));
      btn.setAttribute("aria-label", (showing ? "Show " : "Hide ") + (input.id === "id_password2" ? "confirm password" : "password"));
    });
  });

  // Accessible tabs (Builder PDF/Manual & Studio sidebar)
  document.querySelectorAll("[data-tab-group]").forEach((group) => {
    const buttons = Array.from(group.querySelectorAll("[data-tab-target]"));
    const activate = (btn, moveFocus) => {
      const target = btn.getAttribute("data-tab-target");
      const modeInput = group.querySelector("[data-mode-input]");
      if (modeInput) modeInput.value = target;
      buttons.forEach((b) => {
        const active = b === btn;
        b.classList.toggle("is-active", active);
        b.setAttribute("aria-selected", String(active));
        b.setAttribute("tabindex", active ? "0" : "-1");
      });
      group.querySelectorAll("[data-tab-pane]").forEach((pane) => {
        const active = pane.getAttribute("data-tab-pane") === target;
        pane.classList.toggle("is-active", active);
        pane.hidden = !active;
        // Hidden input-method fields can otherwise block native validation and
        // submit stale/irrelevant values, including unused sensitive form data.
        if (modeInput) {
          pane.querySelectorAll("input, select, textarea, button").forEach((field) => {
            field.disabled = !active;
            if (field.hasAttribute("data-tab-required")) field.required = active;
          });
        }
      });
      if (moveFocus) btn.focus();
    };
    buttons.forEach((btn, idx) => {
      btn.addEventListener("click", () => activate(btn, false));
      btn.addEventListener("keydown", (e) => {
        if (e.key === "ArrowRight") { e.preventDefault(); activate(buttons[(idx + 1) % buttons.length], true); }
        if (e.key === "ArrowLeft") { e.preventDefault(); activate(buttons[(idx - 1 + buttons.length) % buttons.length], true); }
        if (e.key === "Home") { e.preventDefault(); activate(buttons[0], true); }
        if (e.key === "End") { e.preventDefault(); activate(buttons[buttons.length - 1], true); }
      });
    });
    const initial = buttons.find((button) => button.getAttribute("aria-selected") === "true") || buttons[0];
    if (initial) activate(initial, false);
  });

  // Dashboard filters with empty-state support
  const filterBtns = document.querySelectorAll("[data-filter]");
  if (filterBtns.length) {
    const emptyMsg = document.getElementById("filter-empty-state");
    filterBtns.forEach((btn) => {
      btn.addEventListener("click", () => {
        const filter = btn.getAttribute("data-filter");
        filterBtns.forEach((b) => {
          const active = b === btn;
          b.classList.toggle("is-active", active);
          b.setAttribute("aria-pressed", String(active));
        });
        let visible = 0;
        document.querySelectorAll("[data-portfolio-card]").forEach((card) => {
          const match = filter === "all" || card.getAttribute("data-status") === filter;
          card.style.display = match ? "" : "none";
          if (match) visible += 1;
        });
        if (emptyMsg) emptyMsg.hidden = visible > 0;
      });
    });
  }

  // Vibe chips
  document.querySelectorAll("[data-vibe-chip]").forEach((chip) => {
    chip.addEventListener("click", () => {
      const target = document.getElementById(chip.getAttribute("data-target"));
      if (target) {
        target.value = chip.getAttribute("data-vibe-chip");
        target.focus();
      }
    });
  });

  // Create form swatch/surface/font hidden inputs scoped by target ID
  document.querySelectorAll("[data-input-target]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const targetId = btn.getAttribute("data-input-target");
      const val = btn.getAttribute("data-input-value");
      const input = document.getElementById(targetId);
      if (input) input.value = val;
      if (!btn.parentElement) return;
      btn.parentElement.querySelectorAll(`[data-input-target="${targetId}"]`).forEach((sib) => {
        const active = sib === btn;
        sib.classList.toggle("is-active", active);
        sib.setAttribute("aria-pressed", String(active));
      });
    });
  });

  // Copy buttons with safe clipboard fallback
  document.querySelectorAll("[data-copy-text]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const text = btn.getAttribute("data-copy-text") || "";
      const prevFocus = document.activeElement;
      try {
        if (navigator.clipboard && navigator.clipboard.writeText) {
          await navigator.clipboard.writeText(text);
          showToast("Link copied to clipboard.");
          return;
        }
        throw new Error("Clipboard unavailable");
      } catch (_err) {
        const area = document.createElement("textarea");
        area.value = text;
        area.setAttribute("readonly", "");
        area.style.position = "fixed";
        area.style.left = "-9999px";
        document.body.appendChild(area);
        let ok = false;
        try {
          area.select();
          ok = document.execCommand("copy");
        } catch (_copyError) {
          ok = false;
        } finally {
          area.remove();
          if (prevFocus && prevFocus.focus) prevFocus.focus();
        }
        showToast(ok ? "Link copied to clipboard." : "Could not copy automatically. Copy the URL from your bar.", !ok);
      }
    });
  });

  // Debounced slug check with AbortController and safe non-JSON handling
  const slugInput = document.querySelector("[data-slug-check]");
  const slugStatus = document.getElementById("slug-status");
  if (slugInput && slugStatus) {
    let timer = null;
    let controller = null;
    let checkVersion = 0;
    slugInput.addEventListener("input", () => {
      const version = ++checkVersion;
      clearTimeout(timer);
      if (controller) controller.abort();
      const value = slugInput.value.trim().toLowerCase();
      if (!value) {
        slugStatus.textContent = "3-30 lowercase letters, numbers, or hyphens.";
        slugStatus.style.color = "";
        return;
      }
      slugStatus.textContent = "Checking availability…";
      slugStatus.style.color = "";
      timer = setTimeout(async () => {
        controller = typeof AbortController === "function" ? new AbortController() : null;
        try {
          const res = await fetch("/api/check-slug/?slug=" + encodeURIComponent(value), controller ? { signal: controller.signal } : {});
          if (version !== checkVersion) return;
          const ct = res.headers.get("content-type") || "";
          if (!ct.includes("application/json")) {
            slugStatus.textContent = res.status === 429 ? "Slow down and try again shortly." : "Could not check availability right now.";
            slugStatus.style.color = "#be123c";
            return;
          }
          const data = await res.json();
          if (version !== checkVersion) return;
          slugStatus.textContent = (data && data.message) || "";
          slugStatus.style.color = data && data.available ? "#047857" : "#be123c";
        } catch (err) {
          if (version !== checkVersion || (err && err.name === "AbortError")) return;
          slugStatus.textContent = "Could not check availability right now.";
          slugStatus.style.color = "#be123c";
        }
      }, 260);
    });
  }

  // Accessible modals (backdrop click, Escape, focus restore, clear action)
  let lastModalTrigger = null;
  const focusableIn = (overlay) => Array.from(overlay.querySelectorAll('button:not([disabled]), input:not([disabled]):not([type="hidden"]), select:not([disabled]), textarea:not([disabled]), a[href], [tabindex="0"]')).filter((el) => el.getClientRects().length);
  const closeOverlay = (overlay) => {
    if (!overlay) return;
    overlay.classList.remove("is-open");
    overlay.setAttribute("aria-hidden", "true");
    document.body.style.overflow = "";
    const form = overlay.querySelector("form[data-reset-action]");
    if (form) form.action = "";
    if (lastModalTrigger && lastModalTrigger.focus) {
      lastModalTrigger.focus();
      lastModalTrigger = null;
    }
  };
  document.querySelectorAll("[data-open-overlay]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const el = document.getElementById(btn.getAttribute("data-open-overlay"));
      if (!el) return;
      lastModalTrigger = btn;
      const formUrl = btn.getAttribute("data-delete-url");
      if (formUrl) {
        const form = el.querySelector("form");
        if (form) { form.action = formUrl; form.setAttribute("data-reset-action", "1"); }
      }
      const labelEl = el.querySelector("[data-delete-slug-label]");
      if (labelEl) labelEl.textContent = btn.getAttribute("data-delete-slug") || "this portfolio";
      el.classList.add("is-open");
      el.setAttribute("aria-hidden", "false");
      document.body.style.overflow = "hidden";
      const focusTarget = focusableIn(el)[0];
      if (focusTarget) focusTarget.focus();
    });
  });
  document.querySelectorAll("[data-close-overlay]").forEach((btn) => {
    btn.addEventListener("click", () => closeOverlay(btn.closest(".overlay")));
  });
  document.querySelectorAll(".overlay").forEach((overlay) => {
    overlay.addEventListener("click", (e) => { if (e.target === overlay) closeOverlay(overlay); });
  });
  document.addEventListener("keydown", (e) => {
    const openOverlay = document.querySelector(".overlay.is-open");
    if (!openOverlay) return;
    if (e.key === "Escape") {
      closeOverlay(openOverlay);
    } else if (e.key === "Tab") {
      const fields = focusableIn(openOverlay);
      const first = fields[0];
      const last = fields[fields.length - 1];
      if (!first) { e.preventDefault(); return; }
      if (e.shiftKey && (document.activeElement === first || !openOverlay.contains(document.activeElement))) {
        e.preventDefault();
        last.focus();
      } else if (!e.shiftKey && (document.activeElement === last || !openOverlay.contains(document.activeElement))) {
        e.preventDefault();
        first.focus();
      }
    }
  });

  // Calm PDF generation overlay with interval cleanup, bfcache reset, and client-side check
  const createForm = document.querySelector("[data-gen-form]");
  const genOverlay = document.getElementById("gen-overlay");
  const genText = document.getElementById("gen-overlay-text");
  if (createForm && genOverlay && genText) {
    const steps = ["Reading your PDF...", "Structuring sections...", "Preparing your studio preview..."];
    let stepTimer = null;
    const stopOverlay = () => {
      if (stepTimer) { clearInterval(stepTimer); stepTimer = null; }
      genOverlay.classList.remove("is-open");
      const submitBtn = createForm.querySelector("[type=submit]");
      if (submitBtn) submitBtn.disabled = false;
    };
    window.addEventListener("pageshow", stopOverlay);
    createForm.addEventListener("invalid", (e) => {
      const details = e.target.closest("details");
      if (details) details.open = true;
    }, true);
    createForm.addEventListener("submit", (e) => {
      if (e.defaultPrevented) return;
      const modeInput = createForm.querySelector("[data-mode-input]");
      const mode = modeInput ? modeInput.value : "pdf";
      if (mode === "pdf") {
        const fileInp = document.getElementById("id_resume_pdf");
        const file = fileInp && fileInp.files && fileInp.files[0];
        if (!file || !file.name.toLowerCase().endsWith(".pdf") || file.size <= 0 || file.size > 5 * 1024 * 1024) {
          e.preventDefault();
          showToast("Please choose a valid PDF file under 5 MB.", true);
          if (fileInp) fileInp.focus();
          return;
        }
      }
      const submitBtn = createForm.querySelector("[type=submit]");
      if (submitBtn) submitBtn.disabled = true;
      if (mode === "manual") return;
      genOverlay.classList.add("is-open");
      let i = 0;
      genText.textContent = steps[0];
      stepTimer = setInterval(() => {
        i = (i + 1) % steps.length;
        genText.textContent = steps[i];
      }, 1900);
    });
  }
})();
