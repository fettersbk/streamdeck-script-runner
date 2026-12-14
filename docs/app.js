(function () {
  const keys = [
    {
      col: 0,
      row: 0,
      title: "Hello Deck",
      glyph: "PS>",
      color: "#2563EB",
      badge: "#22C55E",
      status: "Trusted (SHA-256 pinned)",
      cmd: "powershell.exe -NoProfile -NonInteractive -ExecutionPolicy Bypass -File C:\\Users\\owner\\Desktop\\StreamDeck\\examples\\safe_scripts\\hello_deck.ps1",
      output: "[2026-12-14 09:30:12] Hello from ScriptDeck! Triggered by: Stream Deck\n[AUDIT] EXECUTED | trigger=streamdeck-hardware | exit=0 | 84ms",
    },
    {
      col: 1,
      row: 0,
      title: "Sys Info",
      glyph: "PY",
      color: "#10B981",
      badge: "#22C55E",
      status: "Trusted (SHA-256 pinned)",
      cmd: "python -u C:\\Users\\owner\\Desktop\\StreamDeck\\examples\\safe_scripts\\system_info.py",
      output: "Python 3.12.7 on Windows-11\nWorking dir: C:\\Users\\owner\\Desktop\\StreamDeck\\examples\\safe_scripts\n[AUDIT] EXECUTED | trigger=streamdeck-hardware | exit=0 | 49ms",
    },
    {
      col: 2,
      row: 0,
      title: "Deploy App",
      glyph: "JS",
      color: "#7C3AED",
      badge: "#A855F7",
      confirm: true,
      status: "Double-Press Confirmation Gated",
      cmd: "node C:\\Scripts\\deploy_local.mjs --env staging",
      firstPress: "[CONFIRM REQUIRED] Press 'Deploy App' again within 4000ms to confirm execution.\n[AUDIT] CONFIRM_REQUIRED | armed=4000ms",
      output: "Staging deployment checks passed cleanly.\n[AUDIT] EXECUTED | trigger=streamdeck-hardware (confirmed) | exit=0 | 210ms",
    },
    {
      col: 3,
      row: 0,
      title: "Tampered!",
      glyph: "PS>",
      color: "#B45309",
      badge: "#F59E0B",
      blocked: true,
      status: "BLOCKED - SHA-256 Mismatch",
      cmd: "C:\\Scripts\\edited_externally.ps1",
      output: "[SECURITY ALERT] Execution BLOCKED! SHA-256 mismatch on edited_externally.ps1.\nExpected: 94f1c8a0e42b... | Actual: 3d77b91e02ac...\n[AUDIT] BLOCKED_HASH_MISMATCH | showAlert() sent to hardware key",
    },
    {
      col: 4,
      row: 0,
      title: "SDK Docs",
      glyph: "WEB",
      color: "#0EA5E9",
      badge: "#22C55E",
      status: "Safe HTTPS Link",
      cmd: "streamDeck.system.openUrl('https://docs.elgato.com/streamdeck/sdk/')",
      output: "Validated https:// URL and opened in default browser.\n[AUDIT] ALLOWED | scheme=https",
    },
  ];

  const gridEl = document.getElementById("demoGrid");
  const consoleEl = document.getElementById("demoConsole");
  const statusEl = document.getElementById("demoStatus");
  let selectedIdx = 0;
  let confirmArmedUntil = 0;

  function makeTile(col, row) {
    const dataIdx = keys.findIndex((k) => k.col === col && k.row === row);
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "sd-key";

    if (dataIdx === -1) {
      btn.classList.add("empty");
      btn.textContent = col + "," + row;
      btn.addEventListener("click", function () {
        selectKey(-1, col, row, btn);
      });
      return btn;
    }

    const item = keys[dataIdx];
    btn.style.background = `linear-gradient(180deg, ${item.color}44 0%, #111319 100%)`;

    const dot = document.createElement("span");
    dot.className = "sd-dot";
    dot.style.background = item.badge;
    btn.appendChild(dot);

    const glyph = document.createElement("span");
    glyph.className = "sd-glyph";
    glyph.style.color = item.color;
    glyph.textContent = item.glyph;
    btn.appendChild(glyph);

    const title = document.createElement("span");
    title.className = "sd-title";
    title.textContent = item.title;
    btn.appendChild(title);

    if (dataIdx === 0) {
      btn.classList.add("selected");
    }

    btn.addEventListener("click", function () {
      btn.classList.add("pressed");
      setTimeout(() => btn.classList.remove("pressed"), 140);
      selectKey(dataIdx, col, row, btn);
    });

    return btn;
  }

  function selectKey(idx, col, row, el) {
    for (const child of gridEl.children) {
      child.classList.remove("selected");
    }
    el.classList.add("selected");

    if (idx === -1) {
      statusEl.textContent = `Key (${col}, ${row}) • Empty slot`;
      consoleEl.textContent = "Empty slot selected. In ScriptDeck Studio, drag an action from the Actions sidebar onto this key.";
      return;
    }

    selectedIdx = idx;
    const item = keys[idx];
    statusEl.textContent = `Key (${col}, ${row}) • ${item.status}`;

    if (item.confirm) {
      const now = Date.now();
      if (now <= confirmArmedUntil) {
        confirmArmedUntil = 0;
        consoleEl.textContent = `$ ${item.cmd}\n\n${item.output}`;
      } else {
        confirmArmedUntil = now + 4000;
        consoleEl.textContent = `$ ${item.cmd}\n\n${item.firstPress}`;
      }
      return;
    }

    consoleEl.textContent = `$ ${item.cmd}\n\n${item.output}`;
  }

  for (let r = 0; r < 3; r++) {
    for (let c = 0; c < 5; c++) {
      gridEl.appendChild(makeTile(c, r));
    }
  }

  // Copy buttons
  document.querySelectorAll("[data-copy]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const text = btn.getAttribute("data-copy") || "";
      try {
        await navigator.clipboard.writeText(text);
        const orig = btn.textContent;
        btn.textContent = "Copied!";
        setTimeout(() => {
          btn.textContent = orig;
        }, 1500);
      } catch {
        // Clipboard permission unavailable; ignore gracefully.
      }
    });
  });
})();
