document.addEventListener("DOMContentLoaded", function () {
  const tabs = document.querySelectorAll(".advanced-tab");
  const panels = document.querySelectorAll(".advanced-panel");

  function activateTab(target) {
    tabs.forEach((item) => item.classList.toggle("active", item.dataset.tab === target));
    panels.forEach((panel) => panel.classList.toggle("active", panel.dataset.panel === target));
  }

  tabs.forEach((tab) => {
    tab.addEventListener("click", function () {
      const target = tab.dataset.tab;
      activateTab(target);
      if (target) window.history.replaceState(null, "", `#${target}`);
    });
  });

  if (window.location.hash) {
    const target = window.location.hash.slice(1);
    if (document.querySelector(`.advanced-tab[data-tab="${target}"]`)) {
      activateTab(target);
    }
  }

  async function refreshUsage() {
    const response = await fetch("/status/usage", {cache: "no-store"});
    if (!response.ok) return;
    const data = await response.json();
    const percent = (value) => `${Number(value || 0).toFixed(1).replace(/\.0$/, "")}%`;
    const values = {
      CPU: percent(data.cpu),
      RAM: percent(data.ram),
      Disk: percent(data.disk),
      Uptime: data.uptime,
    };
    document.querySelectorAll("#advanced-usage .metric-card").forEach((card) => {
      const label = card.querySelector("strong")?.textContent?.trim();
      if (values[label]) card.querySelector("span").textContent = values[label];
    });
  }

  // Historical Logs & Auto-refresh
  let lastLogLines = [];

  async function fetchHistoricalLogs() {
    const filterForm = document.getElementById("log-filter");
    if (!filterForm) return;
    const params = new URLSearchParams(new FormData(filterForm));
    try {
      const response = await fetch(`/status/logs?${params.toString()}`, {cache: "no-store"});
      if (!response.ok) return;
      const data = await response.json();
      const output = document.getElementById("log-output");
      if (!output) return;
      const rows = data.entries || [];
      lastLogLines = data.lines || rows.map((e) => `[${e.time || "-"}] ${e.level || "INFO"}: ${e.message || ""}`);

      const countsEl = document.getElementById("log-counts");
      if (countsEl && data.counts) {
        const c = data.counts;
        countsEl.innerHTML = `
          <span class="lc-total">Total: ${c.total ?? 0}</span>
          <span class="lc-error">Err: ${c.error ?? 0}</span>
          <span class="lc-warn">Warn: ${c.warn ?? 0}</span>
          <span class="lc-notice">Notice: ${c.notice ?? 0}</span>
        `;
      }

      output.innerHTML = rows.length
        ? rows.map((entry) => {
            const lvl = (entry.level || "INFO").toLowerCase();
            return `
              <tr class="log-row-${escapeText(lvl)}">
                <td class="mono log-time">${escapeText(entry.time || "-")}</td>
                <td><span class="severity-badge ${escapeText(lvl)}">${escapeText(entry.level || "INFO")}</span></td>
                <td class="mono log-msg">${escapeText(entry.message || "")}</td>
              </tr>
            `;
          }).join("")
        : '<tr><td colspan="3" class="muted">No matching log lines found.</td></tr>';
    } catch (e) {}
  }

  document.querySelectorAll("[data-log-level], [data-log-keyword], [data-log-reset]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const form = document.getElementById("log-filter");
      if (!form) return;
      if (btn.dataset.logReset) {
        form.querySelector('select[name="level"]').value = "ALL";
        form.querySelector('input[name="keyword"]').value = "";
      } else if (btn.dataset.logLevel) {
        form.querySelector('select[name="level"]').value = btn.dataset.logLevel;
      } else if (btn.dataset.logKeyword) {
        form.querySelector('input[name="keyword"]').value = btn.dataset.logKeyword;
      }
      fetchHistoricalLogs();
    });
  });

  document.getElementById("btn-copy-logs")?.addEventListener("click", function () {
    const text = lastLogLines.join("\n") || document.getElementById("log-output")?.innerText || "";
    if (!text) return;
    navigator.clipboard.writeText(text).then(() => {
      const old = this.textContent;
      this.textContent = "Copied!";
      setTimeout(() => { this.textContent = old; }, 1400);
    });
  });

  document.getElementById("btn-download-logs")?.addEventListener("click", () => {
    const form = document.getElementById("log-filter");
    if (!form) return;
    const params = new URLSearchParams(new FormData(form));
    window.location.href = `/status/logs/download?${params.toString()}`;
  });

  document.getElementById("log-filter")?.addEventListener("submit", function (event) {
    event.preventDefault();
    fetchHistoricalLogs();
  });

  document.querySelectorAll('#log-filter select[name="level"], #log-filter select[name="limit"]').forEach((el) => {
    el.addEventListener("change", fetchHistoricalLogs);
  });

  let logRefreshTimer = null;
  document.getElementById("chk-auto-refresh")?.addEventListener("change", function () {
    if (this.checked) {
      fetchHistoricalLogs();
      logRefreshTimer = setInterval(fetchHistoricalLogs, 3000);
    } else {
      if (logRefreshTimer) clearInterval(logRefreshTimer);
      logRefreshTimer = null;
    }
  });

  // Log View Switcher: Historical vs Live Asterisk Stream
  const btnViewHistorical = document.getElementById("btn-view-historical");
  const btnViewLive = document.getElementById("btn-view-live");
  const secHistorical = document.getElementById("historical-log-container");
  const secLive = document.getElementById("live-log-container");

  btnViewHistorical?.addEventListener("click", () => {
    btnViewHistorical.classList.add("active");
    btnViewLive.classList.remove("active");
    secHistorical.style.display = "block";
    secLive.style.display = "none";
  });

  btnViewLive?.addEventListener("click", () => {
    btnViewLive.classList.add("active");
    btnViewHistorical.classList.remove("active");
    secHistorical.style.display = "none";
    secLive.style.display = "block";
    setTimeout(initLiveLogTerminal, 50);
  });

  // When Logs tab is opened, automatically fetch historical logs once
  const logsTabBtn = document.querySelector('.advanced-tab[data-tab="logs"]');
  logsTabBtn?.addEventListener("click", () => {
    setTimeout(fetchHistoricalLogs, 50);
  });
  if (window.location.hash === "#logs") {
    setTimeout(fetchHistoricalLogs, 100);
  }

  // When switching log sources (Asterisk Messages, Full, Security, App), automatically reload
  document.querySelector('#log-filter select[name="source"]')?.addEventListener("change", () => {
    fetchHistoricalLogs();
  });

  // Live Asterisk Console Stream (asterisk -rvvv)
  let liveTerm = null;
  let liveFitAddon = null;
  let liveWs = null;
  const liveBox = document.getElementById("live-terminal-box");
  const liveStatus = document.getElementById("live-stream-status");

  function initLiveLogTerminal() {
    if (!liveBox || liveTerm) {
      if (liveFitAddon && liveBox && liveBox.offsetParent !== null) {
        liveFitAddon.fit();
        if (liveTerm && liveWs && liveWs.readyState === WebSocket.OPEN) {
          liveWs.send(JSON.stringify({ cols: liveTerm.cols, rows: liveTerm.rows }));
        }
      }
      return;
    }

    if (typeof window.Terminal === "undefined") {
      liveBox.innerHTML = '<div style="padding:16px;color:#ef4444;">Terminal library failed to load.</div>';
      return;
    }

    liveTerm = new window.Terminal({
      cursorBlink: true,
      cursorStyle: "bar",
      fontSize: 13,
      fontFamily: 'Consolas, Monaco, "Courier New", monospace',
      theme: {
        background: "#080c14",
        foreground: "#f3f4f6",
        cursor: "#10b981",
        selectionBackground: "rgba(16, 185, 129, 0.3)",
      },
      scrollback: 5000,
      rows: 25,
      cols: 80,
    });

    if (window.FitAddon && window.FitAddon.FitAddon) {
      liveFitAddon = new window.FitAddon.FitAddon();
      liveTerm.loadAddon(liveFitAddon);
    }

    liveTerm.open(liveBox);
    if (liveFitAddon) {
      setTimeout(() => liveFitAddon.fit(), 50);
    }

    connectLiveWs();

    liveTerm.onData((data) => {
      if (liveWs && liveWs.readyState === WebSocket.OPEN) {
        liveWs.send(data);
      }
    });

    window.addEventListener("resize", () => {
      if (liveFitAddon && liveBox.offsetParent !== null) {
        liveFitAddon.fit();
        if (liveTerm && liveWs && liveWs.readyState === WebSocket.OPEN) {
          liveWs.send(JSON.stringify({ cols: liveTerm.cols, rows: liveTerm.rows }));
        }
      }
    });
  }

  function connectLiveWs() {
    if (liveWs) {
      try { liveWs.close(); } catch (e) {}
      liveWs = null;
    }
    if (liveStatus) {
      liveStatus.textContent = "Connecting...";
      liveStatus.className = "status-pill warning";
    }

    const wsProto = window.location.protocol === "https:" ? "wss:" : "ws:";
    const selectedMode = document.getElementById("live-source-select")?.value || "asterisk";
    const wsUrl = `${wsProto}//${window.location.host}/status/terminal/ws?mode=${encodeURIComponent(selectedMode)}`;

    liveWs = new WebSocket(wsUrl);
    liveWs.binaryType = "arraybuffer";

    liveWs.onopen = () => {
      if (liveStatus) {
        liveStatus.textContent = "Live";
        liveStatus.className = "status-pill success";
      }
      if (liveTerm) {
        liveWs.send(JSON.stringify({ cols: liveTerm.cols, rows: liveTerm.rows }));
        liveTerm.focus();
      }
    };

    liveWs.onmessage = (event) => {
      if (event.data instanceof ArrayBuffer) {
        liveTerm.write(new Uint8Array(event.data));
      } else {
        liveTerm.write(event.data);
      }
    };

    liveWs.onclose = () => {
      if (liveStatus) {
        liveStatus.textContent = "Paused";
        liveStatus.className = "status-pill error";
      }
      liveTerm.write("\r\n\x1b[33m[Asterisk live stream closed. Click 'Reconnect' to re-attach.]\x1b[0m\r\n");
    };

    liveWs.onerror = () => {
      if (liveStatus) {
        liveStatus.textContent = "Error";
        liveStatus.className = "status-pill error";
      }
    };
  }

  document.getElementById("btn-live-clear")?.addEventListener("click", () => {
    if (liveTerm) liveTerm.clear();
  });

  document.getElementById("btn-live-reconnect")?.addEventListener("click", () => {
    if (!liveTerm) {
      initLiveLogTerminal();
    } else {
      liveTerm.reset();
      connectLiveWs();
    }
  });

  document.getElementById("live-source-select")?.addEventListener("change", () => {
    if (liveTerm) {
      liveTerm.reset();
      connectLiveWs();
    } else {
      initLiveLogTerminal();
    }
  });

  // Power Controls (Restart Asterisk, Restart App & Reboot System)
  const powerNotice = document.getElementById("power-control-notice");
  const powerMsg = document.getElementById("power-control-message");

  function showPowerNotice(msg, isSuccess = true) {
    if (!powerNotice || !powerMsg) return;
    powerNotice.className = `notice notice-${isSuccess ? "info" : "error"}`;
    powerMsg.textContent = msg;
    powerNotice.style.display = "flex";
  }

  document.getElementById("btn-restart-asterisk")?.addEventListener("click", async function () {
    if (!confirm("Are you sure you want to restart the Asterisk PBX engine?")) return;
    const btn = this;
    btn.disabled = true;
    showPowerNotice("Restarting Asterisk PBX...");
    try {
      const resp = await fetch("/status/restart-asterisk", { method: "POST" });
      const data = await resp.json();
      showPowerNotice(data.message || "Asterisk restarted successfully.", data.ok);
    } catch (err) {
      showPowerNotice("Failed to send Asterisk restart command.", false);
    } finally {
      setTimeout(() => { btn.disabled = false; }, 3000);
    }
  });

  document.getElementById("btn-restart-app")?.addEventListener("click", async function () {
    if (!confirm("Are you sure you want to restart the OmniPBX application and PBX services?")) return;
    this.disabled = true;
    showPowerNotice("Sending restart command to OmniPBX app...");
    try {
      const resp = await fetch("/status/restart-app", { method: "POST" });
      const data = await resp.json();
      showPowerNotice(data.message || "App is restarting. Reconnecting in 10 seconds...", data.ok);
      setTimeout(() => window.location.reload(), 12000);
    } catch (err) {
      showPowerNotice("Restart command sent. The page will reload shortly...", true);
      setTimeout(() => window.location.reload(), 12000);
    }
  });

  document.getElementById("btn-system-reboot")?.addEventListener("click", async function () {
    if (!confirm("WARNING: Are you sure you want to REBOOT the entire host server? All services will go offline.")) return;
    this.disabled = true;
    showPowerNotice("Sending reboot command to server...");
    try {
      const resp = await fetch("/status/system-reboot", { method: "POST" });
      const data = await resp.json();
      showPowerNotice(data.message || "Server is rebooting. Please wait 60 seconds...", data.ok);
      setTimeout(() => window.location.reload(), 45000);
    } catch (err) {
      showPowerNotice("Reboot command dispatched. The server is restarting...", true);
      setTimeout(() => window.location.reload(), 45000);
    }
  });

  // Direct Interactive Terminal
  let term = null;
  let fitAddon = null;
  let termWs = null;
  const termContainer = document.getElementById("terminal-container");
  const termStatus = document.getElementById("terminal-status");

  function initTerminal() {
    if (!termContainer || term) return;
    if (typeof window.Terminal === "undefined") {
      termContainer.innerHTML = '<div style="padding:16px;color:#ef4444;">Terminal library failed to load.</div>';
      return;
    }

    term = new window.Terminal({
      cursorBlink: true,
      cursorStyle: "block",
      fontSize: 14,
      fontFamily: 'Consolas, Monaco, "Courier New", monospace',
      theme: {
        background: "#0b0f19",
        foreground: "#f3f4f6",
        cursor: "#38bdf8",
        selectionBackground: "rgba(56, 189, 248, 0.3)",
      },
      scrollback: 2000,
      rows: 24,
      cols: 80,
    });

    if (window.FitAddon && window.FitAddon.FitAddon) {
      fitAddon = new window.FitAddon.FitAddon();
      term.loadAddon(fitAddon);
    }

    term.open(termContainer);
    if (fitAddon) {
      setTimeout(() => fitAddon.fit(), 50);
    }

    connectTerminalWs();

    term.onData((data) => {
      if (termWs && termWs.readyState === WebSocket.OPEN) {
        termWs.send(data);
      }
    });

    window.addEventListener("resize", () => {
      if (fitAddon && termContainer.offsetParent !== null) {
        fitAddon.fit();
        sendTermSize();
      }
    });
  }

  function sendTermSize() {
    if (term && termWs && termWs.readyState === WebSocket.OPEN) {
      termWs.send(JSON.stringify({ cols: term.cols, rows: term.rows }));
    }
  }

  function connectTerminalWs() {
    if (termWs) {
      try { termWs.close(); } catch (e) {}
      termWs = null;
    }

    if (termStatus) {
      termStatus.textContent = "Connecting...";
      termStatus.className = "status-pill warning";
    }

    const wsProto = window.location.protocol === "https:" ? "wss:" : "ws:";
    const wsUrl = `${wsProto}//${window.location.host}/status/terminal/ws`;

    termWs = new WebSocket(wsUrl);
    termWs.binaryType = "arraybuffer";

    termWs.onopen = () => {
      if (termStatus) {
        termStatus.textContent = "Connected";
        termStatus.className = "status-pill success";
      }
      sendTermSize();
      term.focus();
    };

    termWs.onmessage = (event) => {
      if (event.data instanceof ArrayBuffer) {
        term.write(new Uint8Array(event.data));
      } else {
        term.write(event.data);
      }
    };

    termWs.onclose = () => {
      if (termStatus) {
        termStatus.textContent = "Disconnected";
        termStatus.className = "status-pill error";
      }
      term.write("\r\n\x1b[33m[Session disconnected. Click 'Reconnect' to restart shell.]\x1b[0m\r\n");
    };

    termWs.onerror = () => {
      if (termStatus) {
        termStatus.textContent = "Error";
        termStatus.className = "status-pill error";
      }
    };
  }

  document.getElementById("btn-term-clear")?.addEventListener("click", () => {
    if (term) term.clear();
  });

  document.getElementById("btn-term-reconnect")?.addEventListener("click", () => {
    if (!term) {
      initTerminal();
    } else {
      term.reset();
      connectTerminalWs();
    }
  });

  document.getElementById("btn-term-asterisk")?.addEventListener("click", () => {
    if (termWs && termWs.readyState === WebSocket.OPEN) {
      termWs.send("asterisk -rvvv\n");
      term.focus();
    }
  });

  // Initialize terminal when CLI tab becomes active
  const cliTabBtn = document.querySelector('.advanced-tab[data-tab="asterisk"]');
  cliTabBtn?.addEventListener("click", () => {
    setTimeout(() => {
      if (!term) {
        initTerminal();
      } else if (fitAddon) {
        fitAddon.fit();
        sendTermSize();
        term.focus();
      }
    }, 100);
  });

  if (window.location.hash === "#asterisk") {
    setTimeout(initTerminal, 200);
  }

  document.getElementById("network-check-form")?.addEventListener("submit", async function (event) {
    event.preventDefault();
    const response = await fetch("/status/network-check", {method: "POST", body: new FormData(event.currentTarget)});
    const data = await response.json();
    document.getElementById("network-check-output").textContent = data.output || "No output.";
  });

  const accessMode = document.getElementById("advanced-access-mode");
  const sslMode = document.getElementById("advanced-ssl-mode");
  const customCertUpload = document.getElementById("advanced-custom-certificate-upload");
  function updateCustomCertUpload() {
    const show = sslMode?.value === "custom_certificate" || accessMode?.value === "private_self_hosted";
    if (customCertUpload) customCertUpload.style.display = show ? "block" : "none";
  }
  accessMode?.addEventListener("change", function () {
    const recommended = {
      local_network: "internal_local",
      public_domain: "public_domain",
      public_ip: "public_ip",
      private_self_hosted: "custom_certificate",
      http_only: "http",
    };
    if (sslMode && recommended[accessMode.value]) sslMode.value = recommended[accessMode.value];
    updateCustomCertUpload();
  });
  sslMode?.addEventListener("change", updateCustomCertUpload);
  updateCustomCertUpload();

  refreshUsage();
  const usageTimer = window.setInterval(refreshUsage, 4000);
  window.addEventListener("pagehide", () => window.clearInterval(usageTimer));

  function escapeText(value) {
    return String(value).replace(/[&<>"']/g, (char) => ({
      "&": "&amp;",
      "<": "&lt;",
      ">": "&gt;",
      '"': "&quot;",
      "'": "&#039;",
    }[char]));
  }
});
