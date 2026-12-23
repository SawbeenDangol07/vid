(() => {
  "use strict";

  const FALLBACK_THUMB =
    "data:image/svg+xml;utf8," +
    encodeURIComponent(
      '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 640 400"><rect width="640" height="400" fill="#1d2336"/><circle cx="320" cy="200" r="46" fill="#6d5efc" opacity="0.25"/><polygon points="308,178 348,200 308,222" fill="#9aa3bc"/></svg>'
    );

  const HISTORY_KEY = "snapsave_history_v1";

  const els = {
    themeToggle: document.getElementById("themeToggle"),
    form: document.getElementById("extractForm"),
    urlInput: document.getElementById("urlInput"),
    detectedBadge: document.getElementById("detectedBadge"),
    clearBtn: document.getElementById("clearBtn"),
    pasteBtn: document.getElementById("pasteBtn"),
    fetchBtn: document.getElementById("fetchBtn"),
    fetchLabel: document.querySelector("#fetchBtn .btn-label"),
    fetchArrow: document.querySelector("#fetchBtn .btn-arrow"),
    fetchSpinner: document.querySelector("#fetchBtn .spinner"),
    errorAlert: document.getElementById("errorAlert"),
    resultSection: document.getElementById("resultSection"),
    mediaThumb: document.getElementById("mediaThumb"),
    mediaDuration: document.getElementById("mediaDuration"),
    mediaPlatform: document.getElementById("mediaPlatform"),
    mediaTitle: document.getElementById("mediaTitle"),
    mediaUploader: document.getElementById("mediaUploader"),
    tabVideo: document.getElementById("tabVideo"),
    tabAudio: document.getElementById("tabAudio"),
    optionsList: document.getElementById("optionsList"),
    conversionDrawer: document.getElementById("conversionDrawer"),
    conversionSpinner: document.getElementById("conversionSpinner"),
    conversionCheck: document.getElementById("conversionCheck"),
    conversionTitle: document.getElementById("conversionTitle"),
    conversionSub: document.getElementById("conversionSub"),
    manualDownloadLink: document.getElementById("manualDownloadLink"),
    progressFill: document.getElementById("progressFill"),
    historySection: document.getElementById("historySection"),
    historyList: document.getElementById("historyList"),
    clearHistoryBtn: document.getElementById("clearHistoryBtn"),
  };

  let currentUrl = "";
  let currentMedia = null;
  let activeMode = "video";
  let isDownloading = false;
  let adsConfig = { enabled: false, client_id: "", slots: {} };
  let adsScriptLoaded = false;

  // --- Theme Management ---
  els.themeToggle.addEventListener("click", () => {
    const html = document.documentElement;
    const next = html.getAttribute("data-theme") === "light" ? "dark" : "light";
    html.setAttribute("data-theme", next);
    try {
      localStorage.setItem("snapsave_theme", next);
    } catch (_) {}
  });

  // --- Instant URL Platform Badge Detection ---
  function detectUrlPlatform(raw) {
    const v = (raw || "").trim().toLowerCase();
    if (!v) return null;
    if (v.includes("instagram.com/reel") || v.includes("instagram.com/")) {
      return { id: "instagram", label: v.includes("/reel") ? "IG Reel" : "Instagram" };
    }
    if (v.includes("facebook.com/") || v.includes("fb.watch") || v.includes("fb.com")) {
      return { id: "facebook", label: v.includes("reel") ? "FB Reel" : "Facebook" };
    }
    if (v.includes("youtube.com/") || v.includes("youtu.be/")) {
      return { id: "youtube", label: v.includes("/shorts/") ? "YT Short" : "YouTube" };
    }
    if (v.includes("tiktok.com/")) {
      return { id: "tiktok", label: "TikTok" };
    }
    if (v.includes("soundcloud.com/")) {
      return { id: "soundcloud", label: "Song" };
    }
    if (v.includes("twitter.com/") || v.includes("x.com/")) {
      return { id: "x", label: "X Video" };
    }
    if (v.startsWith("http://") || v.startsWith("https://")) {
      return { id: "web", label: "Link" };
    }
    return null;
  }

  function syncInputState() {
    const val = els.urlInput.value.trim();
    els.clearBtn.hidden = val.length === 0;
    const plat = detectUrlPlatform(val);
    if (plat) {
      els.detectedBadge.textContent = plat.label;
      els.detectedBadge.dataset.plat = plat.id;
      els.detectedBadge.hidden = false;
    } else {
      els.detectedBadge.hidden = true;
    }
  }

  els.urlInput.addEventListener("input", syncInputState);

  els.clearBtn.addEventListener("click", () => {
    els.urlInput.value = "";
    syncInputState();
    hideError();
    els.urlInput.focus();
  });

  els.pasteBtn.addEventListener("click", async () => {
    hideError();
    if (!navigator.clipboard || !navigator.clipboard.readText) {
      els.urlInput.focus();
      showError("Clipboard permission unavailable—press Ctrl+V (or long-press Paste) inside the box.");
      return;
    }
    try {
      const text = (await navigator.clipboard.readText()).trim();
      if (text) {
        els.urlInput.value = text;
        syncInputState();
        if (text.startsWith("http://") || text.startsWith("https://")) {
          els.form.requestSubmit();
        }
      }
    } catch (_) {
      els.urlInput.focus();
      showError("Please allow clipboard access or paste directly with Ctrl+V.");
    }
  });

  // --- Error Handling ---
  function showError(msg) {
    els.errorAlert.textContent = msg;
    els.errorAlert.hidden = false;
  }

  function hideError() {
    els.errorAlert.hidden = true;
    els.errorAlert.textContent = "";
  }

  function setFetching(loading) {
    els.fetchBtn.disabled = loading;
    els.fetchLabel.textContent = loading ? "Fetching..." : "Get Link";
    els.fetchArrow.hidden = loading;
    els.fetchSpinner.hidden = !loading;
  }

  // --- Extract Media Info ---
  els.form.addEventListener("submit", async (e) => {
    e.preventDefault();
    hideError();

    const url = els.urlInput.value.trim();
    if (!url) {
      showError("Paste a video, reel, or song URL first.");
      els.urlInput.focus();
      return;
    }

    setFetching(true);
    els.conversionDrawer.hidden = true;

    try {
      const resp = await fetch("/api/info", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ url }),
      });
      const data = await resp.json().catch(() => ({}));
      if (!resp.ok) {
        throw new Error(data.detail || "Unable to fetch details for this link.");
      }

      currentUrl = url;
      currentMedia = data;
      renderMediaPreview(data);
      saveToHistory({
        url,
        title: data.title,
        platform: (data.platform && data.platform.label) || "Media",
      });
    } catch (err) {
      showError(err.message || "Network error while checking link.");
    } finally {
      setFetching(false);
    }
  });

  function renderMediaPreview(data) {
    els.mediaThumb.onerror = () => {
      els.mediaThumb.onerror = null;
      els.mediaThumb.src = FALLBACK_THUMB;
    };
    els.mediaThumb.src = data.thumbnail_proxy || data.thumbnail || FALLBACK_THUMB;

    if (data.duration_text) {
      els.mediaDuration.textContent = data.duration_text;
      els.mediaDuration.hidden = false;
    } else {
      els.mediaDuration.hidden = true;
    }

    els.mediaPlatform.textContent = (data.platform && data.platform.label) || "Media";
    els.mediaTitle.textContent = data.title || "Untitled Media";
    els.mediaUploader.textContent = data.uploader || "";

    const hasVideo = Array.isArray(data.video_options) && data.video_options.length > 0;
    els.tabVideo.disabled = !hasVideo;
    activeMode = hasVideo && !data.is_audio_only ? "video" : "audio";
    syncModeTabs();

    els.resultSection.hidden = false;
    els.resultSection.scrollIntoView({ behavior: "smooth", block: "nearest" });
  }

  function syncModeTabs() {
    const isVideo = activeMode === "video";
    els.tabVideo.classList.toggle("active", isVideo);
    els.tabVideo.setAttribute("aria-selected", String(isVideo));
    els.tabAudio.classList.toggle("active", !isVideo);
    els.tabAudio.setAttribute("aria-selected", String(!isVideo));
    renderQualityOptions();
  }

  els.tabVideo.addEventListener("click", () => {
    if (!currentMedia || els.tabVideo.disabled) return;
    activeMode = "video";
    syncModeTabs();
  });

  els.tabAudio.addEventListener("click", () => {
    if (!currentMedia) return;
    activeMode = "audio";
    syncModeTabs();
  });

  function renderQualityOptions() {
    if (!currentMedia) return;
    const list = activeMode === "video" ? currentMedia.video_options : currentMedia.audio_options;
    els.optionsList.innerHTML = "";

    (list || []).forEach((opt) => {
      const row = document.createElement("div");
      row.className = "option-row" + (opt.recommended ? " recommended" : "");

      const info = document.createElement("div");
      info.className = "option-info";

      const label = document.createElement("span");
      label.className = "option-label";
      label.textContent = opt.label;
      info.appendChild(label);

      if (opt.badge) {
        const badge = document.createElement("span");
        badge.className = "option-badge";
        badge.textContent = opt.badge;
        info.appendChild(badge);
      }

      if (opt.size_estimate) {
        const size = document.createElement("span");
        size.className = "option-size";
        size.textContent = `~${opt.size_estimate}`;
        info.appendChild(size);
      }

      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "dl-btn";
      btn.innerHTML =
        '<svg viewBox="0 0 24 24" width="15" height="15" fill="none" stroke="currentColor" stroke-width="2.3" stroke-linecap="round" stroke-linejoin="round"><path d="M12 4v11m0 0-4-4m4 4 4-4M5 19h14"/></svg>' +
        `<span>${opt.ext || "Save"}</span>`;
      btn.addEventListener("click", () => startDownload(activeMode, opt));

      row.appendChild(info);
      row.appendChild(btn);
      els.optionsList.appendChild(row);
    });
  }

  // --- Prepare & Stream Download ---
  async function startDownload(mode, opt) {
    if (isDownloading || !currentUrl) return;
    isDownloading = true;
    hideError();

    const allBtns = els.optionsList.querySelectorAll(".dl-btn");
    allBtns.forEach((b) => (b.disabled = true));

    els.conversionDrawer.hidden = false;
    els.conversionSpinner.hidden = false;
    els.conversionCheck.hidden = true;
    els.manualDownloadLink.hidden = true;
    els.conversionTitle.textContent =
      mode === "audio" ? `Extracting ${opt.label}...` : `Preparing ${opt.label} MP4...`;
    els.conversionSub.textContent =
      mode === "audio"
        ? "Converting audio stream and embedding song metadata"
        : "Merging high-definition video & AAC audio stream";
    els.progressFill.style.width = "45%";
    els.progressFill.classList.add("indeterminate");

    // Ensure conversion ad unit is rendered when drawer opens
    mountAdSlot(document.getElementById("ad-slot-conversion"));

    try {
      const resp = await fetch("/api/prepare", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          url: currentUrl,
          mode,
          quality: opt.id,
        }),
      });
      const data = await resp.json().catch(() => ({}));
      if (!resp.ok) {
        throw new Error(data.detail || "Failed to prepare download.");
      }

      els.progressFill.classList.remove("indeterminate");
      els.progressFill.style.width = "100%";
      els.conversionSpinner.hidden = true;
      els.conversionCheck.hidden = false;
      els.conversionTitle.textContent = "Ready! Starting your download...";
      els.conversionSub.textContent = `${data.filename}${data.size_human ? " • " + data.size_human : ""}`;

      els.manualDownloadLink.href = data.download_url;
      els.manualDownloadLink.setAttribute("download", data.filename || "");
      els.manualDownloadLink.hidden = false;

      // Trigger browser native file download cleanly
      const tempAnchor = document.createElement("a");
      tempAnchor.href = data.download_url;
      tempAnchor.setAttribute("download", data.filename || "");
      document.body.appendChild(tempAnchor);
      tempAnchor.click();
      tempAnchor.remove();
    } catch (err) {
      els.conversionDrawer.hidden = true;
      showError(err.message || "Download failed. Please try another quality option.");
    } finally {
      isDownloading = false;
      allBtns.forEach((b) => (b.disabled = false));
    }
  }

  // --- Local Privacy-First History ---
  function loadHistory() {
    try {
      return JSON.parse(localStorage.getItem(HISTORY_KEY) || "[]");
    } catch (_) {
      return [];
    }
  }

  function saveToHistory(entry) {
    const items = loadHistory().filter((x) => x.url !== entry.url);
    items.unshift(entry);
    try {
      localStorage.setItem(HISTORY_KEY, JSON.stringify(items.slice(0, 5)));
    } catch (_) {}
    renderHistory();
  }

  function renderHistory() {
    const items = loadHistory();
    if (!items.length) {
      els.historySection.hidden = true;
      return;
    }
    els.historySection.hidden = false;
    els.historyList.innerHTML = "";
    items.forEach((item) => {
      const row = document.createElement("div");
      row.className = "history-item";

      const title = document.createElement("span");
      title.className = "history-item-title";
      title.textContent = `[${item.platform}] ${item.title}`;

      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "chip-btn";
      btn.textContent = "Reload";
      btn.addEventListener("click", () => {
        els.urlInput.value = item.url;
        syncInputState();
        els.form.requestSubmit();
      });

      row.appendChild(title);
      row.appendChild(btn);
      els.historyList.appendChild(row);
    });
  }

  els.clearHistoryBtn.addEventListener("click", () => {
    try {
      localStorage.removeItem(HISTORY_KEY);
    } catch (_) {}
    renderHistory();
  });

  // --- Google AdSense Loader (Zero-CLS, Lazy & Dev-Placeholder Aware) ---
  function ensureAdSenseScript(clientId) {
    if (adsScriptLoaded || !clientId) return;
    adsScriptLoaded = true;
    const s = document.createElement("script");
    s.async = true;
    s.crossOrigin = "anonymous";
    s.src = `https://pagead2.googlesyndication.com/pagead/js/adsbygoogle.js?client=${encodeURIComponent(clientId)}`;
    document.head.appendChild(s);
  }

  function mountAdSlot(container) {
    if (!container || container.dataset.mounted === "1") return;
    container.dataset.mounted = "1";

    const slotKey = container.dataset.slotKey || "";
    const slotId = (adsConfig.slots && adsConfig.slots[slotKey]) || "";

    if (adsConfig.enabled && adsConfig.client_id && slotId) {
      ensureAdSenseScript(adsConfig.client_id);
      const ins = document.createElement("ins");
      ins.className = "adsbygoogle";
      ins.style.display = "block";
      ins.style.width = "100%";
      ins.setAttribute("data-ad-client", adsConfig.client_id);
      ins.setAttribute("data-ad-slot", slotId);
      ins.setAttribute("data-ad-format", container.dataset.adFormat || "auto");
      ins.setAttribute("data-full-width-responsive", "true");
      container.innerHTML = "";
      container.appendChild(ins);
      try {
        (window.adsbygoogle = window.adsbygoogle || []).push({});
      } catch (_) {}
    } else {
      const slotDescriptions = {
        top_banner: "Google AdSense • Responsive Top Banner (728×90 / 320×100)",
        conversion: "Google AdSense • High-Viewability Conversion Unit (Responsive)",
        in_content: "Google AdSense • In-Content Display / Multiplex Unit",
      };
      const box = document.createElement("div");
      box.className = "ad-placeholder-inner";
      const strong = document.createElement("strong");
      strong.textContent = slotDescriptions[slotKey] || "Google AdSense Unit";
      const hint = document.createElement("span");
      hint.innerHTML = "Add <code>ADSENSE_CLIENT_ID</code> &amp; slot IDs in <code>.env</code> to serve live Google ads.";
      box.appendChild(strong);
      box.appendChild(hint);
      container.innerHTML = "";
      container.appendChild(box);
    }
  }

  async function initAds() {
    try {
      const resp = await fetch("/api/config");
      if (resp.ok) {
        const cfg = await resp.json();
        if (cfg && cfg.adsense) {
          adsConfig = cfg.adsense;
        }
      }
    } catch (_) {}

    if (adsConfig.enabled && adsConfig.client_id) {
      ensureAdSenseScript(adsConfig.client_id);
    }

    // Mount above-the-fold banner immediately
    mountAdSlot(document.getElementById("ad-slot-top"));

    // Lazy-mount below-the-fold content slot when scrolled near viewport
    const contentSlot = document.getElementById("ad-slot-content");
    if (contentSlot && "IntersectionObserver" in window) {
      const io = new IntersectionObserver(
        (entries) => {
          entries.forEach((entry) => {
            if (entry.isIntersecting) {
              mountAdSlot(contentSlot);
              io.disconnect();
            }
          });
        },
        { rootMargin: "250px" }
      );
      io.observe(contentSlot);
    } else {
      mountAdSlot(contentSlot);
    }
  }

  renderHistory();
  initAds();
})();
