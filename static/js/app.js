/* Veloce progressive enhancement helpers (vanilla JS, zero dependencies). */
(function () {
  "use strict";
  document.documentElement.classList.add("js-ready");

  function getCsrfToken() {
    const match = document.cookie.match(/(?:^|;\s*)csrftoken=([^;]+)/);
    return match ? decodeURIComponent(match[1]) : "";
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
    toast.textContent = message;
    stack.appendChild(toast);
    requestAnimationFrame(() => toast.classList.add("is-visible"));
    setTimeout(() => {
      toast.classList.remove("is-visible");
      setTimeout(() => toast.remove(), 220);
    }, 3000);
  }

  window.veloce = { getCsrfToken, showToast };

  // Mobile nav drawer
  const menuBtn = document.querySelector("[data-menu-toggle]");
  const drawer = document.getElementById("mobile-drawer");
  if (menuBtn && drawer) {
    menuBtn.addEventListener("click", () => {
      const open = drawer.classList.toggle("is-open");
      menuBtn.setAttribute("aria-expanded", String(open));
    });
  }

  // Scroll reveal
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
      { threshold: 0.08 }
    );
    reveals.forEach((el) => obs.observe(el));
  } else {
    reveals.forEach((el) => el.classList.add("is-visible"));
  }

  // Password show/hide toggles
  document.querySelectorAll("[data-password-toggle]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const input = document.getElementById(btn.getAttribute("data-password-toggle"));
      if (!input) return;
      const showing = input.type === "text";
      input.type = showing ? "password" : "text";
      btn.textContent = showing ? "Show" : "Hide";
    });
  });

  // Tabs
  document.querySelectorAll("[data-tab-group]").forEach((group) => {
    const buttons = group.querySelectorAll("[data-tab-target]");
    buttons.forEach((btn) => {
      btn.addEventListener("click", () => {
        const target = btn.getAttribute("data-tab-target");
        const modeInput = group.querySelector("[data-mode-input]");
        if (modeInput) modeInput.value = target;
        buttons.forEach((b) => b.classList.toggle("is-active", b === btn));
        group.querySelectorAll("[data-tab-pane]").forEach((pane) => {
          pane.classList.toggle("is-active", pane.getAttribute("data-tab-pane") === target);
        });
      });
    });
  });

  // Dashboard filters
  const filterBtns = document.querySelectorAll("[data-filter]");
  if (filterBtns.length) {
    filterBtns.forEach((btn) => {
      btn.addEventListener("click", () => {
        const filter = btn.getAttribute("data-filter");
        filterBtns.forEach((b) => b.classList.toggle("is-active", b === btn));
        document.querySelectorAll("[data-portfolio-card]").forEach((card) => {
          const status = card.getAttribute("data-status");
          const show = filter === "all" || status === filter;
          card.style.display = show ? "" : "none";
        });
      });
    });
  }

  // Vibe prompt starter chips
  document.querySelectorAll("[data-vibe-chip]").forEach((chip) => {
    chip.addEventListener("click", () => {
      const target = document.getElementById(chip.getAttribute("data-target"));
      if (target) {
        target.value = chip.getAttribute("data-vibe-chip");
        target.focus();
      }
    });
  });

  // Copy buttons with textarea fallback
  document.querySelectorAll("[data-copy-text]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const text = btn.getAttribute("data-copy-text") || "";
      try {
        await navigator.clipboard.writeText(text);
        showToast("Link copied.");
      } catch (_err) {
        const area = document.createElement("textarea");
        area.value = text;
        document.body.appendChild(area);
        area.select();
        document.execCommand("copy");
        area.remove();
        showToast("Link copied.");
      }
    });
  });

  // Debounced slug availability check
  const slugInput = document.querySelector("[data-slug-check]");
  const slugStatus = document.getElementById("slug-status");
  if (slugInput && slugStatus) {
    let timer = null;
    slugInput.addEventListener("input", () => {
      clearTimeout(timer);
      const value = slugInput.value.trim().toLowerCase();
      if (!value) {
        slugStatus.textContent = "3-30 lowercase letters, numbers, or hyphens.";
        slugStatus.style.color = "";
        return;
      }
      timer = setTimeout(async () => {
        try {
          const res = await fetch("/api/check-slug/?slug=" + encodeURIComponent(value));
          const data = await res.json();
          slugStatus.textContent = data.message || "";
          slugStatus.style.color = data.available ? "#0f766e" : "#be123c";
        } catch (_err) {
          slugStatus.textContent = "Could not check availability right now.";
        }
      }, 280);
    });
  }

  // Overlays (inline editor + delete confirmation)
  document.querySelectorAll("[data-open-overlay]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const el = document.getElementById(btn.getAttribute("data-open-overlay"));
      if (!el) return;
      const formUrl = btn.getAttribute("data-delete-url");
      if (formUrl) {
        const form = el.querySelector("form");
        if (form) form.action = formUrl;
      }
      el.classList.add("is-open");
    });
  });

  document.querySelectorAll("[data-close-overlay]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const overlay = btn.closest(".overlay");
      if (overlay) overlay.classList.remove("is-open");
    });
  });

  // PDF generation calm overlay
  const createForm = document.querySelector("[data-gen-form]");
  const genOverlay = document.getElementById("gen-overlay");
  const genText = document.getElementById("gen-overlay-text");
  if (createForm && genOverlay && genText) {
    const steps = ["Reading your PDF...", "Structuring sections...", "Preparing preview..."];
    createForm.addEventListener("submit", () => {
      const modeInput = createForm.querySelector("[data-mode-input]");
      if (modeInput && modeInput.value === "manual") return;
      const submitBtn = createForm.querySelector("[type=submit]");
      if (submitBtn) submitBtn.disabled = true;
      genOverlay.classList.add("is-open");
      let i = 0;
      genText.textContent = steps[0];
      setInterval(() => {
        i = (i + 1) % steps.length;
        genText.textContent = steps[i];
      }, 2000);
    });
  }
})();
