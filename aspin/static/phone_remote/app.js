(() => {
  const MAX_SECONDS = 12;
  const MIN_SECONDS = 0.4;
  const SILENCE_WARN_MS = 1500;
  const HOLD_MS = 220;
  const POLL_IDLE_MS = 3000;
  const POLL_BUSY_MS = 1000;

  const token = location.pathname.split("/").filter(Boolean)[1] || "";
  const statusEl = document.getElementById("status");
  const statusPill = document.getElementById("statusPill");
  const listenHint = document.getElementById("listenHint");
  const lastEl = document.getElementById("last");
  const heardLine = document.getElementById("heardLine");
  const willLine = document.getElementById("willLine");
  const resultLine = document.getElementById("resultLine");
  const cmdEl = document.getElementById("cmd");
  const form = document.getElementById("cmdForm");
  const sendBtn = document.getElementById("sendBtn");
  const dictateBtn = document.getElementById("dictateBtn");
  const cancelBtn = document.getElementById("cancelBtn");
  const stopBtn = document.getElementById("stopBtn");
  const helpBtn = document.getElementById("helpBtn");
  const helpSheet = document.getElementById("helpSheet");
  const helpList = document.getElementById("helpList");
  const helpTip = document.getElementById("helpTip");
  const helpClose = document.getElementById("helpClose");
  const meterBar = document.getElementById("meterBar");
  const secureBanner = document.getElementById("secureBanner");
  const reconnectBanner = document.getElementById("reconnectBanner");
  const reconnectText = document.getElementById("reconnectText");
  const retryBtn = document.getElementById("retryBtn");
  const repairHintBtn = document.getElementById("repairHintBtn");
  const degradedBanner = document.getElementById("degradedBanner");
  const rewarmBtn = document.getElementById("rewarmBtn");
  const recentSection = document.getElementById("recentSection");
  const recentChips = document.getElementById("recentChips");
  const promptCard = document.getElementById("promptCard");
  const promptMsg = document.getElementById("promptMsg");
  const promptChoices = document.getElementById("promptChoices");
  const answerCard = document.getElementById("answerCard");
  const answerText = document.getElementById("answerText");
  const ctaRow = document.getElementById("ctaRow");
  const presetsEl = document.getElementById("presets");
  const editPresetsBtn = document.getElementById("editPresetsBtn");
  const firstRun = document.getElementById("firstRun");
  const firstRunGo = document.getElementById("firstRunGo");
  const firstRunDismiss = document.getElementById("firstRunDismiss");

  const RECENT_KEY = "cast_phone_recent";
  const RECENT_MAX = 6;
  const PRESETS_KEY = "cast_phone_presets";
  const FIRST_RUN_KEY = "cast_phone_first_run_done";
  const DEFAULT_PRESETS = [
    { label: "Spotify", cmd: "open Spotify" },
    { label: "Close Spotify", cmd: "close Spotify" },
    { label: "Notepad", cmd: "open Notepad" },
    { label: "Terminal", cmd: "open Terminal" },
    { label: "Chrome", cmd: "open Chrome" },
    { label: "Close Chrome", cmd: "close Chrome" },
    { label: "Explorer", cmd: "open Explorer" },
    { label: "File Explorer", cmd: "open File Explorer" },
  ];

  let recording = false;
  let uploading = false;
  let cancelled = false;
  let mediaStream = null;
  let audioCtx = null;
  let analyser = null;
  let meterRaf = 0;
  let scriptFallback = null;
  let muteGain = null;
  let pcmChunks = [];
  let peakRms = 0;
  let silenceTimer = null;
  let countdownTimer = null;
  let countdownLeft = MAX_SECONDS;
  let pointerDownAt = 0;
  let holdActive = false;
  let toggleArmed = false;
  let pollTimer = null;
  let eventSource = null;
  let wakeLock = null;
  let lastBusy = false;
  let editingPresets = false;
  let lastResultErr = false;

  function isSecureEnough() {
    return location.protocol === "https:" || location.hostname === "localhost" || location.hostname === "127.0.0.1";
  }

  function micApiReady() {
    return !!(navigator.mediaDevices && typeof navigator.mediaDevices.getUserMedia === "function");
  }

  function vibrate(ms) {
    try {
      navigator.vibrate?.(ms || 20);
    } catch (_) {}
  }

  function setStatus(text, kind) {
    statusEl.textContent = text;
    statusEl.className = "status" + (kind ? " " + kind : "");
  }

  function setPill(label, kind) {
    statusPill.textContent = label || "…";
    statusPill.className = "pill" + (kind ? " " + kind : "");
  }

  function setLast(text) {
    lastEl.textContent = text || "";
  }

  function setHeardWill(heard, will) {
    heardLine.textContent = "Narinig: " + (heard || "—");
    willLine.textContent = "Gagawin: " + (will || "—");
  }

  function setResult(text, err) {
    if (!resultLine) return;
    resultLine.textContent = "Result: " + (text || "—");
    resultLine.className = "live-line result" + (err ? " err" : text ? " ok" : "");
    lastResultErr = !!err;
  }

  function loadRecent() {
    try {
      const raw = localStorage.getItem(RECENT_KEY);
      const list = raw ? JSON.parse(raw) : [];
      return Array.isArray(list) ? list.filter((x) => typeof x === "string" && x.trim()) : [];
    } catch (_) {
      return [];
    }
  }

  function saveRecent(list) {
    try {
      localStorage.setItem(RECENT_KEY, JSON.stringify(list.slice(0, RECENT_MAX)));
    } catch (_) {}
  }

  function loadPresets() {
    try {
      const raw = localStorage.getItem(PRESETS_KEY);
      const list = raw ? JSON.parse(raw) : null;
      if (Array.isArray(list) && list.length) {
        return list
          .filter((x) => x && typeof x.cmd === "string")
          .map((x) => ({ label: String(x.label || x.cmd).slice(0, 24), cmd: String(x.cmd).trim() }))
          .slice(0, 10);
      }
    } catch (_) {}
    return DEFAULT_PRESETS.slice();
  }

  function savePresets(list) {
    try {
      localStorage.setItem(PRESETS_KEY, JSON.stringify(list.slice(0, 10)));
    } catch (_) {}
  }

  function renderPresets() {
    if (!presetsEl) return;
    const list = loadPresets();
    presetsEl.innerHTML = "";
    list.forEach((item, idx) => {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.textContent = editingPresets ? "✕ " + item.label : item.label;
      btn.title = item.cmd;
      btn.addEventListener("click", () => {
        if (editingPresets) {
          const next = loadPresets().filter((_, i) => i !== idx);
          savePresets(next.length ? next : DEFAULT_PRESETS.slice());
          renderPresets();
          return;
        }
        sendText(item.cmd);
      });
      presetsEl.appendChild(btn);
    });
    if (editingPresets) {
      const add = document.createElement("button");
      add.type = "button";
      add.textContent = "+ Recent";
      add.addEventListener("click", () => {
        const recent = loadRecent()[0];
        if (!recent) {
          setStatus("Walang recent — Send muna ng command.", "err");
          return;
        }
        const next = loadPresets();
        if (!next.some((p) => p.cmd.toLowerCase() === recent.toLowerCase())) {
          next.unshift({ label: recent.length > 18 ? recent.slice(0, 16) + "…" : recent, cmd: recent });
          savePresets(next);
          renderPresets();
        }
      });
      presetsEl.appendChild(add);
      const reset = document.createElement("button");
      reset.type = "button";
      reset.textContent = "Reset";
      reset.addEventListener("click", () => {
        savePresets(DEFAULT_PRESETS.slice());
        renderPresets();
      });
      presetsEl.appendChild(reset);
    }
  }

  function renderRecent() {
    if (!recentSection || !recentChips) return;
    const list = loadRecent();
    recentChips.innerHTML = "";
    if (!list.length) {
      recentSection.hidden = true;
      return;
    }
    recentSection.hidden = false;
    list.forEach((cmd) => {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.textContent = cmd.length > 36 ? cmd.slice(0, 34) + "…" : cmd;
      btn.title = cmd;
      btn.addEventListener("click", () => sendText(cmd));
      recentChips.appendChild(btn);
    });
  }

  function rememberRecent(text) {
    const trimmed = (text || "").trim();
    if (!trimmed || trimmed.length < 2) return;
    const next = [trimmed, ...loadRecent().filter((x) => x.toLowerCase() !== trimmed.toLowerCase())];
    saveRecent(next);
    renderRecent();
  }

  function setMeter(rms) {
    meterBar.style.width = Math.min(100, Math.round(rms * 280)) + "%";
  }

  function showSecureBanner() {
    secureBanner.hidden = false;
    secureBanner.textContent =
      "Kailangan ng HTTPS ang mic. I-scan ulit ang CAST QR; Advanced → Proceed sa cert.";
  }

  function setReconnect(show, reason) {
    reconnectBanner.hidden = !show;
    if (!show) {
      if (repairHintBtn) repairHintBtn.hidden = true;
      return;
    }
    const invalid = reason === "invalid_token";
    if (reconnectText) {
      reconnectText.textContent = invalid
        ? "Expired na ang pairing — i-scan ulit ang QR. "
        : "Hindi maabot ang PC — same Wi‑Fi? ";
    }
    if (repairHintBtn) repairHintBtn.hidden = !invalid;
  }

  function setDegraded(show) {
    if (degradedBanner) degradedBanner.hidden = !show;
  }

  function showPrompt(kind, message, choices) {
    if (!promptCard) return;
    if (!kind || !message) {
      promptCard.hidden = true;
      return;
    }
    promptCard.hidden = false;
    promptMsg.textContent = message;
    promptChoices.innerHTML = "";
    (choices || []).forEach((c) => {
      const btn = document.createElement("button");
      btn.type = "button";
      const label = c.label || c.text || "";
      const text = c.text || label;
      btn.textContent = label;
      if (/^(hindi|no|cancel)$/i.test(text)) btn.classList.add("no");
      btn.addEventListener("click", () => {
        vibrate(25);
        sendText(text);
      });
      promptChoices.appendChild(btn);
    });
  }

  function showAnswer(text) {
    if (!answerCard) return;
    const t = (text || "").trim();
    if (!t) {
      answerCard.hidden = true;
      answerText.textContent = "";
      return;
    }
    answerCard.hidden = false;
    answerText.textContent = t;
  }

  function showCtas(list) {
    if (!ctaRow) return;
    ctaRow.innerHTML = "";
    if (!list || !list.length) {
      ctaRow.hidden = true;
      return;
    }
    ctaRow.hidden = false;
    list.forEach((c) => {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.textContent = c.label || c.id;
      btn.addEventListener("click", () => {
        if (c.id === "stop") stopPc();
        else if (c.id === "rewarm") rewarmVoice();
        else if (c.id === "help") showHelp();
        else setStatus("I-type o Dictate ulit ang utos.", "ok");
      });
      ctaRow.appendChild(btn);
    });
  }

  function maybeFirstRun() {
    if (!firstRun) return;
    try {
      if (localStorage.getItem(FIRST_RUN_KEY) === "1") {
        firstRun.hidden = true;
        return;
      }
    } catch (_) {}
    if (loadRecent().length) {
      firstRun.hidden = true;
      return;
    }
    firstRun.hidden = false;
  }

  function mapMicError(err) {
    const name = (err && err.name) || "";
    const msg = String((err && err.message) || err || "");
    if (!micApiReady() || !isSecureEnough()) {
      return "Blocked ang mic sa HTTP. Buksan via HTTPS QR (Advanced → Proceed).";
    }
    if (name === "NotAllowedError" || /permission|denied/i.test(msg)) {
      return "Denied ang mic — Allow sa site/app settings.";
    }
    if (name === "NotFoundError") {
      return "Walang mic — check phone settings.";
    }
    return msg || "Mic error";
  }

  async function api(path, options) {
    const url = path + (path.includes("?") ? "&" : "?") + "token=" + encodeURIComponent(token);
    const res = await fetch(url, options);
    let body = null;
    try {
      body = await res.json();
    } catch (_) {
      body = null;
    }
    if (!res.ok) {
      const msg = (body && (body.message || body.error)) || ("HTTP " + res.status);
      const err = new Error(msg);
      err.code = body && body.error;
      err.status = res.status;
      throw err;
    }
    return body;
  }

  function applyStatus(data) {
    setReconnect(false);
    lastBusy = !!data.busy;
    const agent = data.agent_status || (data.busy ? "ACTING" : "LISTENING");
    const phase = data.job_phase || "";
    const kind = agent === "STOPPED" || agent === "DEGRADED" ? "err" : data.busy ? "busy" : "ok";
    setPill(phase && data.busy ? phase.toUpperCase() : agent, kind);
    setStatus(data.hint || (data.busy ? "Busy — tapusin muna" : "Ready · LAN"), kind);
    setDegraded(agent === "DEGRADED");
    if (listenHint) {
      if (!data.busy && agent === "LISTENING" && data.hint) {
        listenHint.hidden = false;
        listenHint.textContent = data.follow_up
          ? "Follow-up mode — pwede nang walang CAST"
          : "Kailangan ng CAST + utos";
      } else {
        listenHint.hidden = true;
      }
    }
    if (data.last_heard || data.last_will) {
      setHeardWill(data.last_heard, data.last_will);
    }
    const resultText = data.last_error || data.last_result || "";
    if (resultText) setResult(resultText, !!data.last_error);
    if (data.last_answer) showAnswer(data.last_answer);
    else showAnswer("");
    showPrompt(data.prompt_kind, data.prompt_message, data.prompt_choices);
    showCtas(data.ctas || []);
    if (data.last_error) setLast("Error: " + data.last_error);
    else if (data.last_heard) setLast("Last: " + data.last_heard);
  }

  function schedulePoll(busy) {
    clearTimeout(pollTimer);
    if (eventSource) return;
    const ms = busy ? POLL_BUSY_MS : POLL_IDLE_MS;
    pollTimer = setTimeout(() => {
      refreshStatus().finally(() => schedulePoll(lastBusy));
    }, ms);
  }

  function startEvents() {
    if (!window.EventSource || eventSource) return;
    try {
      eventSource = new EventSource("/api/events?token=" + encodeURIComponent(token));
      eventSource.onmessage = (ev) => {
        try {
          const data = JSON.parse(ev.data);
          if (recording || uploading) return;
          applyStatus(data);
        } catch (_) {}
      };
      eventSource.onerror = () => {
        try {
          eventSource.close();
        } catch (_) {}
        eventSource = null;
        schedulePoll(lastBusy);
      };
    } catch (_) {
      eventSource = null;
    }
  }

  async function refreshStatus() {
    if (recording || uploading) return;
    try {
      applyStatus(await api("/api/status"));
    } catch (err) {
      lastBusy = false;
      setDegraded(false);
      showPrompt("", "", []);
      showCtas([]);
      if (err && (err.code === "invalid_token" || err.status === 401)) {
        setReconnect(true, "invalid_token");
        setPill("RE-PAIR", "err");
        setStatus("Expired ang token — Re-pair via QR", "err");
      } else {
        setReconnect(true);
        setPill("OFFLINE", "err");
        setStatus("Hindi maabot ang PC — same Wi‑Fi?", "err");
      }
    }
  }

  async function sendText(text) {
    const trimmed = (text || "").trim();
    if (!trimmed) return;
    sendBtn.disabled = true;
    dictateBtn.disabled = true;
    setStatus("Sending…", "busy");
    setPill("SENDING", "busy");
    try {
      const data = await api("/api/command", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ text: trimmed }),
      });
      vibrate(20);
      setHeardWill(data.heard || trimmed, data.will || trimmed);
      setLast("Sent: " + (data.heard || trimmed));
      rememberRecent(data.heard || trimmed);
      setStatus(data.busy ? "Nasa PC na…" : "Ready · LAN", data.busy ? "busy" : "ok");
      cmdEl.value = "";
      lastBusy = true;
      maybeFirstRun();
    } catch (err) {
      if (err && (err.code === "invalid_token" || err.status === 401)) {
        setReconnect(true, "invalid_token");
      }
      setStatus(String(err.message || err), "err");
      setResult(String(err.message || err), true);
      setPill("ERROR", "err");
      showCtas([{ id: "help", label: "Help" }, { id: "stop", label: "STOP" }]);
    } finally {
      sendBtn.disabled = false;
      dictateBtn.disabled = false;
      refreshStatus();
    }
  }

  async function stopPc() {
    stopBtn.disabled = true;
    setStatus("Stopping…", "busy");
    try {
      await api("/api/stop", { method: "POST", body: "{}" });
      vibrate(30);
      setPill("STOPPED", "err");
      setStatus("Stopped — Send o Dictate ulit", "err");
      willLine.textContent = "Gagawin: —";
    } catch (err) {
      setStatus(String(err.message || err), "err");
    } finally {
      stopBtn.disabled = false;
      refreshStatus();
    }
  }

  async function rewarmVoice() {
    if (rewarmBtn) rewarmBtn.disabled = true;
    setStatus("Rine-retry ang voice…", "busy");
    try {
      const data = await api("/api/rewarm", { method: "POST", body: "{}" });
      setStatus(data.message || "Handa na ang voice", "ok");
      setDegraded(false);
      vibrate(25);
    } catch (err) {
      setStatus(String(err.message || err), "err");
    } finally {
      if (rewarmBtn) rewarmBtn.disabled = false;
      refreshStatus();
    }
  }

  async function showHelp() {
    try {
      const data = await api("/api/help");
      helpList.innerHTML = "";
      (data.phrases || []).forEach((p) => {
        const li = document.createElement("li");
        const btn = document.createElement("button");
        btn.type = "button";
        btn.className = "linkish";
        btn.textContent = p;
        btn.addEventListener("click", () => {
          helpSheet.hidden = true;
          sendText(p.replace(/^CAST\s+/i, ""));
        });
        li.appendChild(btn);
        helpList.appendChild(li);
      });
      helpTip.textContent = data.tip || "";
      helpSheet.hidden = false;
    } catch (err) {
      setStatus(String(err.message || err), "err");
    }
  }

  form.addEventListener("submit", (ev) => {
    ev.preventDefault();
    sendText(cmdEl.value);
  });

  stopBtn.addEventListener("click", () => stopPc());
  retryBtn.addEventListener("click", () => refreshStatus());
  if (repairHintBtn) {
    repairHintBtn.addEventListener("click", () => {
      setStatus("Buksan ang Re-pair / i-scan ang QR sa PC", "err");
    });
  }
  if (rewarmBtn) rewarmBtn.addEventListener("click", () => rewarmVoice());
  if (helpBtn) helpBtn.addEventListener("click", () => showHelp());
  if (helpClose) helpClose.addEventListener("click", () => { helpSheet.hidden = true; });
  if (editPresetsBtn) {
    editPresetsBtn.addEventListener("click", () => {
      editingPresets = !editingPresets;
      editPresetsBtn.textContent = editingPresets ? "Done" : "Edit";
      renderPresets();
    });
  }
  if (firstRunGo) {
    firstRunGo.addEventListener("click", () => {
      try { localStorage.setItem(FIRST_RUN_KEY, "1"); } catch (_) {}
      firstRun.hidden = true;
      sendText("open Notepad");
    });
  }
  if (firstRunDismiss) {
    firstRunDismiss.addEventListener("click", () => {
      try { localStorage.setItem(FIRST_RUN_KEY, "1"); } catch (_) {}
      firstRun.hidden = true;
    });
  }

  function mergeBuffers(list) {
    let len = 0;
    for (const c of list) len += c.length;
    const out = new Float32Array(len);
    let off = 0;
    for (const c of list) {
      out.set(c, off);
      off += c.length;
    }
    return out;
  }

  function downsample(buffer, fromRate, toRate) {
    if (fromRate === toRate) return buffer;
    const ratio = fromRate / toRate;
    const newLen = Math.floor(buffer.length / ratio);
    const result = new Float32Array(newLen);
    for (let i = 0; i < newLen; i++) {
      const src = i * ratio;
      const i0 = Math.floor(src);
      const i1 = Math.min(i0 + 1, buffer.length - 1);
      const t = src - i0;
      result[i] = buffer[i0] * (1 - t) + buffer[i1] * t;
    }
    return result;
  }

  function peakNormalize(samples) {
    let peak = 0;
    for (let i = 0; i < samples.length; i++) {
      const a = Math.abs(samples[i]);
      if (a > peak) peak = a;
    }
    if (peak < 0.01 || peak >= 0.9) return samples;
    const gain = 0.9 / peak;
    const out = new Float32Array(samples.length);
    for (let i = 0; i < samples.length; i++) {
      out[i] = Math.max(-1, Math.min(1, samples[i] * gain));
    }
    return out;
  }

  function encodeWav(samples, sampleRate) {
    const buffer = new ArrayBuffer(44 + samples.length * 2);
    const view = new DataView(buffer);
    const writeStr = (offset, str) => {
      for (let i = 0; i < str.length; i++) view.setUint8(offset + i, str.charCodeAt(i));
    };
    writeStr(0, "RIFF");
    view.setUint32(4, 36 + samples.length * 2, true);
    writeStr(8, "WAVE");
    writeStr(12, "fmt ");
    view.setUint32(16, 16, true);
    view.setUint16(20, 1, true);
    view.setUint16(22, 1, true);
    view.setUint32(24, sampleRate, true);
    view.setUint32(28, sampleRate * 2, true);
    view.setUint16(32, 2, true);
    view.setUint16(34, 16, true);
    writeStr(36, "data");
    view.setUint32(40, samples.length * 2, true);
    let offset = 44;
    for (let i = 0; i < samples.length; i++, offset += 2) {
      const s = Math.max(-1, Math.min(1, samples[i]));
      view.setInt16(offset, s < 0 ? s * 0x8000 : s * 0x7fff, true);
    }
    return buffer;
  }

  function clearSilenceTimer() {
    if (silenceTimer) {
      clearTimeout(silenceTimer);
      silenceTimer = null;
    }
  }

  function clearCountdown() {
    if (countdownTimer) {
      clearInterval(countdownTimer);
      countdownTimer = null;
    }
  }

  async function requestWakeLock() {
    try {
      if (navigator.wakeLock) wakeLock = await navigator.wakeLock.request("screen");
    } catch (_) {
      wakeLock = null;
    }
  }

  async function releaseWakeLock() {
    try {
      await wakeLock?.release();
    } catch (_) {}
    wakeLock = null;
  }

  function resetDictateUi() {
    dictateBtn.classList.remove("rec");
    dictateBtn.textContent = "Hold to talk";
    cancelBtn.hidden = true;
    sendBtn.disabled = false;
    setMeter(0);
    clearSilenceTimer();
    clearCountdown();
    releaseWakeLock();
  }

  async function openMicStream() {
    const media = navigator.mediaDevices;
    if (!media || typeof media.getUserMedia !== "function") {
      throw new Error(mapMicError({ message: "mediaDevices undefined" }));
    }
    try {
      return await media.getUserMedia({
        audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true },
      });
    } catch (err) {
      if (err && err.name === "OverconstrainedError") {
        return media.getUserMedia({ audio: true });
      }
      throw err;
    }
  }

  function startMeterLoop() {
    if (!analyser) return;
    const data = new Uint8Array(analyser.fftSize);
    const tick = () => {
      if (!recording || !analyser) return;
      analyser.getByteTimeDomainData(data);
      let sum = 0;
      for (let i = 0; i < data.length; i++) {
        const v = (data[i] - 128) / 128;
        sum += v * v;
      }
      const rms = Math.sqrt(sum / data.length);
      if (rms > peakRms) peakRms = rms;
      setMeter(rms);
      meterRaf = requestAnimationFrame(tick);
    };
    meterRaf = requestAnimationFrame(tick);
  }

  async function startRec() {
    if (recording || uploading) return;
    if (!isSecureEnough() || !micApiReady()) {
      showSecureBanner();
      throw new Error(mapMicError({ message: "insecure" }));
    }
    cancelled = false;
    peakRms = 0;
    pcmChunks = [];
    mediaStream = await openMicStream();
    audioCtx = new (window.AudioContext || window.webkitAudioContext)();
    if (audioCtx.state === "suspended") await audioCtx.resume();
    const source = audioCtx.createMediaStreamSource(mediaStream);
    analyser = audioCtx.createAnalyser();
    analyser.fftSize = 2048;
    source.connect(analyser);
    if (!audioCtx.createScriptProcessor) {
      throw new Error("Hindi supported ang audio capture dito");
    }
    scriptFallback = audioCtx.createScriptProcessor(4096, 1, 1);
    muteGain = audioCtx.createGain();
    muteGain.gain.value = 0;
    scriptFallback.onaudioprocess = (e) => {
      pcmChunks.push(new Float32Array(e.inputBuffer.getChannelData(0)));
    };
    source.connect(scriptFallback);
    scriptFallback.connect(muteGain);
    muteGain.connect(audioCtx.destination);

    recording = true;
    startMeterLoop();
    await requestWakeLock();
    dictateBtn.classList.add("rec");
    dictateBtn.textContent = "Release to send · " + MAX_SECONDS;
    cancelBtn.hidden = false;
    sendBtn.disabled = true;
    setStatus("Nakikinig… hold to talk", "busy");
    setPill("DICTATE", "busy");
    vibrate(15);

    clearSilenceTimer();
    silenceTimer = setTimeout(() => {
      if (recording && peakRms < 0.008) {
        setStatus("Walang audio — check mic / phone mute, tapos hold ulit.", "err");
        vibrate(40);
      }
    }, SILENCE_WARN_MS);

    countdownLeft = MAX_SECONDS;
    clearCountdown();
    countdownTimer = setInterval(() => {
      countdownLeft -= 1;
      if (!recording) return;
      if (countdownLeft <= 0) {
        clearCountdown();
        stopRecAndSend();
        return;
      }
      dictateBtn.textContent = "Release to send · " + countdownLeft;
    }, 1000);
  }

  async function teardownCapture() {
    try {
      if (meterRaf) cancelAnimationFrame(meterRaf);
      meterRaf = 0;
      if (scriptFallback) {
        scriptFallback.disconnect();
        scriptFallback.onaudioprocess = null;
      }
      if (muteGain) muteGain.disconnect();
      if (analyser) analyser.disconnect();
      if (audioCtx) await audioCtx.close();
      if (mediaStream) mediaStream.getTracks().forEach((t) => t.stop());
    } catch (_) {}
    scriptFallback = null;
    muteGain = null;
    analyser = null;
    audioCtx = null;
    mediaStream = null;
  }

  async function cancelRec() {
    if (!recording) return;
    cancelled = true;
    recording = false;
    clearSilenceTimer();
    clearCountdown();
    await teardownCapture();
    pcmChunks = [];
    resetDictateUi();
    setStatus("Cancelled", "ok");
    refreshStatus();
  }

  async function stopRecAndSend() {
    if (!recording || uploading) return;
    recording = false;
    const fromRate = (audioCtx && audioCtx.sampleRate) || 48000;
    const captured = pcmChunks.slice();
    clearSilenceTimer();
    clearCountdown();
    await teardownCapture();
    if (cancelled) {
      pcmChunks = [];
      resetDictateUi();
      return;
    }
    const seconds = captured.length ? mergeBuffers(captured).length / fromRate : 0;
    if (!captured.length || seconds < MIN_SECONDS) {
      pcmChunks = [];
      resetDictateUi();
      setStatus("Masyadong maikli — hold nang mas matagal.", "err");
      vibrate(35);
      return;
    }
    if (peakRms < 0.006) {
      pcmChunks = [];
      resetDictateUi();
      setStatus("Halos walang tunog — check mic, hold ulit.", "err");
      vibrate(40);
      return;
    }

    const wav = encodeWav(peakNormalize(downsample(mergeBuffers(captured), fromRate, 16000)), 16000);
    pcmChunks = [];
    uploading = true;
    sendBtn.disabled = true;
    dictateBtn.disabled = true;
    cancelBtn.hidden = true;
    dictateBtn.classList.remove("rec");
    dictateBtn.textContent = "Hold to talk";
    setMeter(0);
    setStatus("Tini-transcribe sa PC…", "busy");
    setPill("STT", "busy");
    try {
      const data = await api("/api/dictate", {
        method: "POST",
        headers: { "Content-Type": "audio/wav" },
        body: wav,
      });
      const heard = data.heard || "";
      const raw = data.raw || heard;
      if (heard) cmdEl.value = heard;
      vibrate(20);
      setHeardWill(heard, data.will || heard);
      setLast(raw && raw !== heard ? "Narinig: " + raw + " → " + heard : "Narinig: " + heard);
      if (heard) rememberRecent(heard);
      setStatus("Nasa PC na…", "busy");
      lastBusy = true;
    } catch (err) {
      vibrate(45);
      if (err && err.code === "empty_transcript") {
        setStatus("Walang narinig — hold ulit nang mas malapit sa mic.", "err");
      } else if (err && (err.code === "invalid_token" || err.status === 401)) {
        setReconnect(true, "invalid_token");
        setStatus("Expired ang token — Re-pair via QR", "err");
      } else {
        setStatus(String(err.message || err), "err");
      }
      showCtas([{ id: "help", label: "Help" }]);
    } finally {
      uploading = false;
      sendBtn.disabled = false;
      dictateBtn.disabled = false;
      resetDictateUi();
      refreshStatus();
    }
  }

  function onPointerDown(ev) {
    if (ev.button != null && ev.button !== 0) return;
    if (uploading || dictateBtn.disabled) return;
    ev.preventDefault();
    pointerDownAt = Date.now();
    holdActive = true;
    toggleArmed = false;
    dictateBtn.setPointerCapture?.(ev.pointerId);
    startRec().catch((err) => {
      holdActive = false;
      recording = false;
      resetDictateUi();
      setStatus(mapMicError(err), "err");
      if (!isSecureEnough() || !micApiReady()) showSecureBanner();
    });
  }

  function onPointerUp(ev) {
    if (!holdActive) return;
    holdActive = false;
    const held = Date.now() - pointerDownAt;
    try {
      dictateBtn.releasePointerCapture?.(ev.pointerId);
    } catch (_) {}
    if (!recording) return;
    if (held < HOLD_MS) {
      toggleArmed = true;
      dictateBtn.textContent = "Tap to send · " + countdownLeft;
      setStatus("Nakikinig… tap Dictate para i-send", "busy");
      return;
    }
    stopRecAndSend();
  }

  dictateBtn.addEventListener("pointerdown", onPointerDown);
  dictateBtn.addEventListener("pointerup", onPointerUp);
  dictateBtn.addEventListener("pointercancel", () => {
    if (holdActive && recording) stopRecAndSend();
    holdActive = false;
  });
  dictateBtn.addEventListener("lostpointercapture", () => {
    if (holdActive && recording && !toggleArmed) stopRecAndSend();
    holdActive = false;
  });
  dictateBtn.addEventListener("click", (ev) => {
    ev.preventDefault();
    if (toggleArmed && recording) {
      toggleArmed = false;
      stopRecAndSend();
    }
  });
  cancelBtn.addEventListener("click", (ev) => {
    ev.preventDefault();
    holdActive = false;
    toggleArmed = false;
    cancelRec();
  });

  if (!isSecureEnough() || !micApiReady()) showSecureBanner();
  renderPresets();
  renderRecent();
  maybeFirstRun();
  refreshStatus().finally(() => {
    startEvents();
    schedulePoll(lastBusy);
  });
})();
