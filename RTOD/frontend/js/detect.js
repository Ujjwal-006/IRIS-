(function () {
  "use strict";

  const ORT_VERSION = "1.18.0";
  const ORT_URL = "https://cdn.jsdelivr.net/npm/onnxruntime-web@" + ORT_VERSION + "/dist/ort.min.js";
  const MODEL_URL = "/models/yolov8n.onnx";
  const INPUT_SIZE = 640;
  const CONF_THRESHOLD = 0.35;
  const IOU_THRESHOLD = 0.45;
  const MAX_DETECTIONS = 50;
  const INFER_INTERVAL_MS = 66;
  const EVENT_DEBOUNCE_MS = 2000;
  const PAD_COLOR = "#0b1020";
  const BOX_COLORS = ["#22d3ee", "#a78bfa"];
  const CLASSES = [
    "person", "bicycle", "car", "motorcycle", "airplane", "bus", "train", "truck",
    "boat", "traffic light", "fire hydrant", "stop sign", "parking meter", "bench",
    "bird", "cat", "dog", "horse", "sheep", "cow", "elephant", "bear", "zebra",
    "giraffe", "backpack", "umbrella", "handbag", "tie", "suitcase", "frisbee",
    "skis", "snowboard", "sports ball", "kite", "baseball bat", "baseball glove",
    "skateboard", "surfboard", "tennis racket", "bottle", "wine glass", "cup",
    "fork", "knife", "spoon", "bowl", "banana", "apple", "sandwich", "orange",
    "broccoli", "carrot", "hot dog", "pizza", "donut", "cake", "chair", "couch",
    "potted plant", "bed", "dining table", "toilet", "tv", "laptop", "mouse",
    "remote", "keyboard", "cell phone", "microwave", "oven", "toaster", "sink",
    "refrigerator", "book", "clock", "vase", "scissors", "teddy bear",
    "hair drier", "toothbrush"
  ];

  let session = null;
  let ortLoading = null;
  let stream = null;
  let video = null;
  let canvas = null;
  let ctx = null;
  let running = false;
  let busy = false;
  let rafId = null;
  let lastInferAt = 0;
  let fpsWindowStart = 0;
  let fpsCount = 0;
  let lastEventAt = {};

  function loadScript(src) {
    return new Promise(function (resolve, reject) {
      const s = document.createElement("script");
      s.src = src;
      s.onload = resolve;
      s.onerror = function () { reject(new Error("Failed to load " + src)); };
      document.head.appendChild(s);
    });
  }

  async function ensureOrt() {
    if (window.ort) return;
    if (!ortLoading) {
      ortLoading = loadScript(ORT_URL).then(function () {
        window.ort.env.wasm.numThreads = 1;
      });
    }
    await ortLoading;
  }

  async function ensureSession() {
    if (session) return session;
    await ensureOrt();
    session = await window.ort.InferenceSession.create(MODEL_URL, {
      executionProviders: ["wasm"]
    });
    const zeros = new Float32Array(3 * INPUT_SIZE * INPUT_SIZE);
    await session.run({ images: new window.ort.Tensor("float32", zeros, [1, 3, INPUT_SIZE, INPUT_SIZE]) });
    return session;
  }

  function setPlaceholder(text, sub, isError) {
    const p = document.querySelector(".placeholder-text");
    const s = document.querySelector(".placeholder-sub");
    if (p) {
      p.textContent = text;
      p.style.color = isError ? "#fb7185" : "";
    }
    if (s && sub) s.textContent = sub;
  }

  function setStatus(text, connected) {
    const el = document.getElementById("connection-status");
    if (!el) return;
    el.dataset.status = connected ? "connected" : "disconnected";
    const t = el.querySelector(".status-text");
    if (t) t.textContent = text;
  }

  function letterbox() {
    const vw = video.videoWidth;
    const vh = video.videoHeight;
    const scale = Math.min(INPUT_SIZE / vw, INPUT_SIZE / vh);
    const dw = Math.round(vw * scale);
    const dh = Math.round(vh * scale);
    const dx = Math.round((INPUT_SIZE - dw) / 2);
    const dy = Math.round((INPUT_SIZE - dh) / 2);

    ctx.fillStyle = PAD_COLOR;
    ctx.fillRect(0, 0, INPUT_SIZE, INPUT_SIZE);
    ctx.drawImage(video, dx, dy, dw, dh);

    return { scale: scale, dx: dx, dy: dy, vw: vw, vh: vh };
  }

  function toTensor() {
    const imageData = ctx.getImageData(0, 0, INPUT_SIZE, INPUT_SIZE);
    const pixels = imageData.data;
    const size = INPUT_SIZE * INPUT_SIZE;
    const out = new Float32Array(3 * size);
    for (let i = 0, p = 0; i < size; i++, p += 4) {
      out[i] = pixels[p] / 255;
      out[size + i] = pixels[p + 1] / 255;
      out[2 * size + i] = pixels[p + 2] / 255;
    }
    return out;
  }

  function decode(output, meta) {
    const d = output.data;
    const S = 8400;
    const candidates = [];

    for (let i = 0; i < S; i++) {
      let best = 0;
      let bestCls = -1;
      for (let c = 4; c < 84; c++) {
        const s = d[c * S + i];
        if (s > best) {
          best = s;
          bestCls = c - 4;
        }
      }
      if (best < CONF_THRESHOLD || bestCls < 0) continue;
      const cx = d[i];
      const cy = d[S + i];
      const w = d[2 * S + i];
      const h = d[3 * S + i];
      candidates.push({
        x1: cx - w / 2,
        y1: cy - h / 2,
        x2: cx + w / 2,
        y2: cy + h / 2,
        score: best,
        cls: bestCls
      });
    }

    candidates.sort(function (a, b) { return b.score - a.score; });
    const kept = [];
    for (let n = 0; n < candidates.length; n++) {
      const b = candidates[n];
      let ok = true;
      for (let k = 0; k < kept.length; k++) {
        const a = kept[k];
        if (a.cls !== b.cls) continue;
        const ix1 = Math.max(a.x1, b.x1);
        const iy1 = Math.max(a.y1, b.y1);
        const ix2 = Math.min(a.x2, b.x2);
        const iy2 = Math.min(a.y2, b.y2);
        const iw = Math.max(0, ix2 - ix1);
        const ih = Math.max(0, iy2 - iy1);
        const inter = iw * ih;
        const areaA = (a.x2 - a.x1) * (a.y2 - a.y1);
        const areaB = (b.x2 - b.x1) * (b.y2 - b.y1);
        const iou = inter / (areaA + areaB - inter);
        if (iou > IOU_THRESHOLD) {
          ok = false;
          break;
        }
      }
      if (ok) {
        kept.push(b);
        if (kept.length >= MAX_DETECTIONS) break;
      }
    }

    return kept.map(function (b) {
      return {
        class_name: CLASSES[b.cls] || "object",
        confidence: b.score,
        x_min: Math.max(0, Math.round((b.x1 - meta.dx) / meta.scale)),
        y_min: Math.max(0, Math.round((b.y1 - meta.dy) / meta.scale)),
        x2: Math.max(0, Math.round((b.x2 - meta.dx) / meta.scale)),
        y2: Math.max(0, Math.round((b.y2 - meta.dy) / meta.scale)),
        lx1: b.x1,
        ly1: b.y1,
        lx2: b.x2,
        ly2: b.y2
      };
    });
  }

  function draw(dets) {
    ctx.strokeStyle = BOX_COLORS[0];
    ctx.lineWidth = 3;
    ctx.font = "600 16px 'Inter', monospace";
    for (let i = 0; i < dets.length; i++) {
      const d = dets[i];
      const color = BOX_COLORS[i % BOX_COLORS.length];
      ctx.strokeStyle = color;
      ctx.strokeRect(d.lx1, d.ly1, d.lx2 - d.lx1, d.ly2 - d.ly1);
      const label = d.class_name + " " + (d.confidence * 100).toFixed(0) + "%";
      const tw = ctx.measureText(label).width + 12;
      const ly = d.ly1 >= 22 ? d.ly1 - 22 : d.ly1;
      ctx.fillStyle = color;
      ctx.fillRect(d.lx1, ly, tw, 22);
      ctx.fillStyle = "#06121f";
      ctx.fillText(label, d.lx1 + 6, ly + 16);
    }
  }

  function updateHeader(dets, fps) {
    const fpsEl = document.getElementById("current-fps");
    const detEl = document.getElementById("current-detections");
    const srcEl = document.getElementById("current-source");
    if (fpsEl) fpsEl.textContent = fps.toFixed(1);
    if (detEl) detEl.textContent = dets.length;
    if (srcEl) srcEl.textContent = "BROWSER_0";
  }

  function pushEvents(dets) {
    const api = window.RTOD;
    if (!api || !api.pushBrowserEvent) return;
    const now = Date.now();
    for (let i = 0; i < dets.length; i++) {
      const d = dets[i];
      const last = lastEventAt[d.class_name] || 0;
      if (now - last < EVENT_DEBOUNCE_MS) continue;
      lastEventAt[d.class_name] = now;
      api.pushBrowserEvent({
        timestamp: new Date().toISOString(),
        object_class: d.class_name,
        confidence: d.confidence,
        x_min: d.x_min,
        y_min: d.y_min,
        x_max: d.x2,
        y_max: d.y2,
        source_id: "browser_0"
      });
    }
  }

  async function inferOnce() {
    const meta = letterbox();
    const tensorData = toTensor();
    const results = await session.run({
      images: new window.ort.Tensor("float32", tensorData, [1, 3, INPUT_SIZE, INPUT_SIZE])
    });
    const output = results[session.outputNames[0]];
    const dets = decode(output, meta);

    fpsCount += 1;
    const now = performance.now();
    if (now - fpsWindowStart >= 1000) {
      const fps = (fpsCount * 1000) / (now - fpsWindowStart);
      updateHeader(dets, fps);
      fpsWindowStart = now;
      fpsCount = 0;
    } else {
      updateHeader(dets, fpsWindowStart ? (fpsCount * 1000) / Math.max(1, now - fpsWindowStart) : 0);
    }

    draw(dets);
    pushEvents(dets);

    if (window.RTOD && window.RTOD.renderDetections) {
      window.RTOD.renderDetections(
        dets.map(function (d) {
          return { class_name: d.class_name, confidence: d.confidence };
        })
      );
    }
  }

  function loop(ts) {
    if (!running) return;
    if (!busy && video.videoWidth && ts - lastInferAt >= INFER_INTERVAL_MS) {
      busy = true;
      lastInferAt = ts;
      inferOnce()
        .catch(function (e) { console.warn("[IRIS browser] inference error", e); })
        .finally(function () { busy = false; });
    }
    rafId = requestAnimationFrame(loop);
  }

  function createHiddenVideo() {
    const v = document.createElement("video");
    v.id = "video-live";
    v.className = "video-hidden";
    v.playsInline = true;
    v.muted = true;
    v.autoplay = true;
    document.querySelector(".video-container").appendChild(v);
    return v;
  }

  async function start() {
    if (running) return;
    if (!window.isSecureContext) {
      setPlaceholder("CAMERA NEEDS HTTPS", "USE LOCALHOST OR THE VERCEL URL", true);
      return;
    }
    if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
      setPlaceholder("CAMERA API UNAVAILABLE", "THIS BROWSER DOES NOT SUPPORT getUserMedia", true);
      return;
    }

    setPlaceholder("LOADING AI MODEL (12 MB)…", "ONE-TIME DOWNLOAD, THEN CAMERA STARTS", false);
    document.getElementById("video-placeholder").classList.remove("hidden");

    try {
      if (!video) video = createHiddenVideo();
      stream = await navigator.mediaDevices.getUserMedia({
        video: { facingMode: "user", width: { ideal: 1280 }, height: { ideal: 720 } },
        audio: false
      });
      video.srcObject = stream;
      await video.play();
    } catch (e) {
      setPlaceholder("CAMERA ACCESS DENIED", "ALLOW CAMERA PERMISSION IN YOUR BROWSER", true);
      cleanupStreams();
      return;
    }

    try {
      setPlaceholder("LOADING AI MODEL (12 MB)…", "ONE-TIME DOWNLOAD, THEN CAMERA STARTS", false);
      await ensureSession();
    } catch (e) {
      console.error("[IRIS browser] model load failed", e);
      setPlaceholder("MODEL LOAD FAILED", "CHECK YOUR CONNECTION AND RETRY", true);
      cleanupStreams();
      return;
    }

    canvas = document.getElementById("browser-canvas");
    ctx = canvas.getContext("2d");
    canvas.classList.add("active");
    document.getElementById("video-stream").classList.remove("active");
    document.getElementById("video-placeholder").classList.add("hidden");

    running = true;
    busy = false;
    lastInferAt = 0;
    fpsWindowStart = performance.now();
    fpsCount = 0;
    lastEventAt = {};

    setStatus("BROWSER AI", true);
    if (window.RTOD && window.RTOD.markBrowserActive) window.RTOD.markBrowserActive();

    rafId = requestAnimationFrame(loop);
  }

  function cleanupStreams() {
    if (stream) {
      stream.getTracks().forEach(function (t) { t.stop(); });
      stream = null;
    }
    if (video) {
      video.srcObject = null;
    }
  }

  function stop() {
    running = false;
    if (rafId) {
      cancelAnimationFrame(rafId);
      rafId = null;
    }
    cleanupStreams();
    if (canvas) canvas.classList.remove("active");
    setPlaceholder("AWAITING STREAM", "CLICK START TO BEGIN DETECTION", false);
    updateHeader([], 0);
    setStatus(window.RTOD && window.RTOD.socketConnected() ? "CONNECTED" : "IDLE", !!(window.RTOD && window.RTOD.socketConnected()));
    if (window.RTOD && window.RTOD.renderDetections) window.RTOD.renderDetections([]);
    if (window.RTOD && window.RTOD.markBrowserIdle) window.RTOD.markBrowserIdle();
  }

  window.RTBROWSER = { start: start, stop: stop };
})();
