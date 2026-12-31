// 계이름 악보 화면
// ① 업로드 → ② 변환 중 → ③ 결과
// 폰트/색상 변경은 CSS만 바꾼다 (서버 요청 없음).
// 크기 변경: 막대를 끄는 동안 글자를 바로 키우고(CSS), 멈추면 그 크기의 정확한 배치를 받아온다.
// 첫 화면의 예시 악보도 같은 방식으로 그려서 스타일을 고르면 바로 보인다.

const $ = (sel) => document.querySelector(sel);

const MAX_BYTES = 20 * 1024 * 1024;
const POLL_MS = 1000;

const state = {
  styles: null,                       // /api/styles 응답
  style: { font: "", color: "", size: 1.0, hands: "both" },
  jobId: null,          // 변환하는 동안만 쓴다 (진행 상황 확인용). 결과를 받으면 서버는 이 작업을 잊는다
  file: null,           // 사용자가 올린 원본 PDF. 서버에는 저장되지 않으므로 다운로드할 때 다시 보낸다
  filename: "",
  pageImages: [],       // 페이지 이미지 (data URL). 변환이 끝날 때 한 번 받는다
  pages: 1,
  page: 1,
  layout: null,         // 지금 화면에 그린 배치 데이터
  layoutCache: new Map(),  // 크기("1.2") -> 배치 데이터. 한 번 받은 크기는 다시 요청하지 않는다
  example: null,        // 첫 화면 예시 악보의 크기별 배치 데이터
  styleTouched: false,  // 사용자가 스타일을 직접 바꿨는지 (다시 올린 악보의 이전 스타일을 덮어쓸지 정할 때)
  pollTimer: null,
  holding: null,        // 연결을 열어둔 작업 번호 (holdConnection)
  progress: null,       // 변환 중 화면 상태 (예상 시간, 진행 막대, 상식 카드)
  lastError: "",        // 마지막으로 화면에 띄운 오류 문구 (오류 신고에 함께 보낸다)
};

const BASE_TITLE = document.title;

const sizeKey = (size) => Number(size).toFixed(1);

// ---------------------------------------------------------------------------
// 시작
// ---------------------------------------------------------------------------

init();
bindTheme();
bindReport();
bindPrivacy();

// ---------------------------------------------------------------------------
// 밝은 / 어두운 모드
// ---------------------------------------------------------------------------
// 처음 모드는 index.html의 head 스크립트가 정했다. 여기서는 버튼과 기기 설정 변경만 다룬다.
// 버튼으로 직접 고르면 그 선택을 저장하고, 고른 적이 없으면 기기 설정을 따라간다.
function bindTheme() {
  const btn = $("#theme-toggle");
  const media = matchMedia("(prefers-color-scheme: dark)");
  const stored = () => {
    try { return localStorage.getItem("theme"); } catch { return null; }
  };
  const apply = (theme, animate) => {
    const root = document.documentElement;
    if (animate) {
      root.classList.add("theme-fade");
      setTimeout(() => root.classList.remove("theme-fade"), 300);
    }
    root.dataset.theme = theme;
    const label = theme === "dark" ? "밝은 모드로 바꾸기" : "어두운 모드로 바꾸기";
    btn.setAttribute("aria-label", label);
    btn.title = label;
  };
  apply(document.documentElement.dataset.theme === "dark" ? "dark" : "light", false);

  btn.addEventListener("click", () => {
    const next = document.documentElement.dataset.theme === "dark" ? "light" : "dark";
    try { localStorage.setItem("theme", next); } catch { /* 저장이 막힌 브라우저면 이번에만 바꾼다 */ }
    apply(next, true);
  });
  media.addEventListener("change", (e) => {
    if (stored() !== "dark" && stored() !== "light") apply(e.matches ? "dark" : "light", true);
  });
}

// 이용 통계: 쿠키 없이 횟수만 센다 (server/stats.py). 실패해도 화면에는 영향이 없다
function count(url, body) {
  fetch(url, {
    method: "POST", keepalive: true,
    headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
  }).catch(() => {});
}

async function init() {
  count("/api/visit", {
    referrer: document.referrer.slice(0, 2000),
    utm: (new URLSearchParams(location.search).get("utm_source") || "").slice(0, 200),
  });
  // 지금 열려 있는 화면 수를 세는 신호. 번호는 화면을 열 때마다 새로 만들고, 다른 탭을 보는 동안에는 보내지 않는다
  const id = Array.from(crypto.getRandomValues(new Uint8Array(16)), (b) => b.toString(16).padStart(2, "0")).join("");
  const ping = () => { if (!document.hidden) count("/api/ping", { id }); };
  ping();
  setInterval(ping, 60000);
  document.addEventListener("visibilitychange", ping);
  state.styles = await (await fetch("/api/styles")).json();
  state.style = { ...state.styles.default };
  injectFontFaces(state.styles.fonts);
  buildStylePanel();
  placeStylePanel("upload");
  applyStyle();
  bindUpload();
  bindResult();
  loadExample();
  loadFreeScores();

  // 서버에는 결과가 남지 않으므로, 변환 중이거나 결과를 보는 중에 나가면 작업이 사라진다고 알려준다
  window.addEventListener("beforeunload", (e) => {
    if (!state.file || $("#step-upload").hidden === false) return;
    if (state.downloaded && !$("#step-result").hidden) return;  // 이미 받았으면 막지 않는다
    e.preventDefault();
    e.returnValue = "";
  });
}

// 고를 수 있는 폰트를 웹폰트로 등록한다. 브라우저는 실제로 쓰일 때만 내려받는다.
function injectFontFaces(fonts) {
  const css = fonts
    .map((f) => `@font-face { font-family: "ps-${f.name}"; src: url("${f.file}") format("truetype"); font-display: swap; }`)
    .join("\n");
  const el = document.createElement("style");
  el.textContent = css;
  document.head.appendChild(el);
}

// ---------------------------------------------------------------------------
// 스타일 패널 (업로드 화면과 결과 화면이 같은 패널을 옮겨 쓴다)
// ---------------------------------------------------------------------------

const COLOR_GROUPS = [
  { name: "회색", colors: ["진회색", "회색", "연회색", "푸른회색"] },
  { name: "차분한 색", colors: ["남색", "차분한파랑", "청록", "올리브", "고동", "벽돌", "자두", "차분한보라"] },
  { name: "선명한 색", colors: ["파랑", "빨강", "초록", "주황", "보라", "분홍", "검정"] },
];

function buildStylePanel() {
  const panel = $("#style-panel-template").content.firstElementChild.cloneNode(true);
  document.body.appendChild(panel);

  // 계이름 달 손: 양손 / 오른손 / 왼손. 화면에서는 CSS로 숨기기만 한다 (서버 요청 없음)
  const handBox = panel.querySelector("#hand-options");
  for (const h of state.styles.hands) {
    const label = document.createElement("label");
    label.className = "segment";
    label.innerHTML = `<input type="radio" name="hands" value="${h.value}"><span>${h.name}</span>`;
    handBox.appendChild(label);
  }
  handBox.addEventListener("change", (e) => {
    state.style.hands = e.target.value;
    applyStyle();
  });

  // 글꼴
  const fontBox = panel.querySelector("#font-options");
  for (const f of state.styles.fonts) {
    const label = document.createElement("label");
    label.className = "chip";
    label.innerHTML = `
      <input type="radio" name="font" value="${f.name}">
      <span class="chip-sample" style="font-family:'ps-${f.name}'">도레미</span>
      <span class="chip-name">${f.name}</span>`;
    fontBox.appendChild(label);
  }
  fontBox.addEventListener("change", (e) => {
    state.style.font = e.target.value;
    applyStyle();
  });

  // 색상
  const hexByName = Object.fromEntries(state.styles.colors.map((c) => [c.name, c.hex]));
  const colorBox = panel.querySelector("#color-options");
  for (const group of COLOR_GROUPS) {
    const g = document.createElement("div");
    g.className = "color-group";
    g.innerHTML = `<div class="color-group-name">${group.name}</div><div class="swatches"></div>`;
    for (const name of group.colors) {
      const label = document.createElement("label");
      label.className = "swatch";
      label.title = name;
      label.style.background = hexByName[name];
      label.innerHTML = `<input type="radio" name="color" value="${name}" aria-label="${name}">`;
      g.querySelector(".swatches").appendChild(label);
    }
    colorBox.appendChild(g);
  }
  colorBox.addEventListener("change", (e) => {
    state.style.color = e.target.value;
    applyStyle();
  });
  panel.querySelector("#color-custom").addEventListener("input", (e) => {
    state.style.color = e.target.value;  // #rrggbb
    applyStyle();
  });

  // 무엇이든 직접 고르면 기억해둔다 (라디오, 색 고르기, 막대 모두 input 이벤트가 난다)
  panel.addEventListener("input", () => (state.styleTouched = true));

  // 크기
  const size = panel.querySelector("#size");
  size.min = state.styles.size.min;
  size.max = state.styles.size.max;
  let sizeTimer;
  size.addEventListener("input", () => {
    state.style.size = Number(size.value);
    panel.querySelector("#size-value").textContent = sizeKey(state.style.size);
    renderExample();
    // 1) 바로: 지금 그려진 배치의 글자만 비율대로 키운다 → 막대를 끄는 동안 부드럽게 따라온다
    if (state.layout) {
      $("#labels").style.setProperty("--size-ratio", state.style.size / state.layout.size);
    }
    // 2) 잠깐 멈추면: 그 크기의 정확한 배치(빔 피하기 등)를 받아와서 바꿔 끼운다
    clearTimeout(sizeTimer);
    sizeTimer = setTimeout(reloadLayout, 60);
  });
}

function placeStylePanel(where) {
  const panel = $("#style-panel");
  if (where === "upload") $("#style-slot-upload").appendChild(panel);
  else $("#style-slot-result").appendChild(panel);
}

// 현재 스타일을 화면에 반영한다 (선택 표시 + 미리보기 CSS + 다운로드 링크)
function applyStyle() {
  const { font, color, size, hands } = state.style;
  const hexByName = Object.fromEntries(state.styles.colors.map((c) => [c.name, c.hex]));
  const hex = hexByName[color] || color;

  document.querySelectorAll('input[name="hands"]').forEach((i) => (i.checked = i.value === hands));
  document.querySelectorAll('input[name="font"]').forEach((i) => (i.checked = i.value === font));
  document.querySelectorAll('input[name="color"]').forEach((i) => (i.checked = i.value === color));
  $("#color-custom").value = hex;
  $("#size").value = size;
  $("#size-value").textContent = Number(size).toFixed(1);

  document.documentElement.style.setProperty("--label-font", `"ps-${font}"`);
  document.documentElement.style.setProperty("--label-color", hex);
  document.documentElement.dataset.hands = hands;  // style.css가 고르지 않은 손의 계이름을 숨긴다
  renderExample();
}

// ---------------------------------------------------------------------------
// 첫 화면 예시 악보 (scripts/make_example.py가 만든 크기별 배치 데이터)
// ---------------------------------------------------------------------------

async function loadExample() {
  try {
    state.example = await (await fetch("img/example-layout.json")).json();
  } catch {
    return;  // 예시는 없어도 서비스에 지장 없음
  }
  renderExample();
}

function renderExample() {
  const ex = state.example;
  if (!ex) return;
  const labels = ex.sizes[sizeKey(state.style.size)] || ex.sizes["1.0"];
  renderLabels($("#example-labels"), { width: ex.width, height: ex.height, labels });
}

// PDF 다운로드: 서버에는 아무것도 남아 있지 않으므로 원본 PDF와 지금 크기의 계이름 위치를 함께 보내
// 그 자리에서 PDF를 만들어 받는다. 서버는 받은 파일을 저장하지 않는다.
async function downloadPdf(e) {
  e.preventDefault();
  const btn = $("#download");
  if (btn.dataset.busy || !state.file || !state.layout) return;
  const { font, color, hands } = state.style;
  const form = new FormData();
  form.append("file", state.file, state.filename);
  form.append("layout", new Blob([JSON.stringify(state.layout)], { type: "application/json" }), "layout.json");
  form.append("font", font);
  form.append("color", color);
  form.append("hands", hands);
  const label = btn.textContent;
  btn.dataset.busy = "1";
  btn.textContent = "PDF 만드는 중…";
  try {
    const res = await fetch("/api/render", { method: "POST", body: form });
    if (!res.ok) {
      const body = await res.json().catch(() => ({}));
      throw new Error(body.detail || "PDF를 만들지 못했어요.");
    }
    const blob = await res.blob();
    const name = state.filename.replace(/\.pdf$/i, "").normalize("NFC").replace(/_계이름$/, "") + "_계이름.pdf";
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = name;
    document.body.appendChild(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(a.href), 10000);
    state.downloaded = true;
  } catch (err) {
    state.lastError = err.message || "PDF를 만들지 못했어요. 잠시 후 다시 시도해주세요.";
    alert(state.lastError);
  } finally {
    delete btn.dataset.busy;
    btn.textContent = label;
  }
}

// ---------------------------------------------------------------------------
// 무료 악보 목록 (scripts/make_free_scores.py가 만든 web/scores/scores.json)
// ---------------------------------------------------------------------------

async function loadFreeScores() {
  if ($(".free-scores").hidden) return;  // 숨겨둔 동안에는 목록과 그림을 받지 않는다
  let scores;
  try {
    scores = await (await fetch("scores/scores.json")).json();
  } catch {
    return $(".free-scores").remove();  // 목록이 없으면 칸을 숨긴다
  }
  const list = $("#score-list");
  for (const s of scores) {
    const card = document.createElement("article");
    card.className = "score-card";
    card.innerHTML = `
      <div class="score-thumb"><img src="${s.thumb}" alt="" loading="lazy"></div>
      <div class="score-body">
        <span class="level level-${s.level}">${s.level}</span>
        <h3 class="score-title"></h3>
        <p class="score-meta"></p>
        <a class="btn btn-small" href="${s.pdf}" download>PDF 받기</a>
        <a class="score-source" href="${s.source}" target="_blank" rel="noopener">출처</a>
      </div>`;
    // 제목과 작곡가는 글자로만 넣는다 (HTML로 해석되지 않게)
    card.querySelector(".score-title").textContent = s.title;
    card.querySelector(".score-meta").textContent = `${s.composer} · ${s.pages}페이지`;
    const file = s.pdf.split("/").pop().replace(/\.pdf$/, "");
    card.querySelector(".btn").addEventListener("click", () => count("/api/free-score", { file }));
    list.appendChild(card);
  }
}

// ---------------------------------------------------------------------------
// ① 업로드
// ---------------------------------------------------------------------------

function bindUpload() {
  const zone = $("#dropzone");
  const input = $("#file");

  input.addEventListener("change", () => input.files[0] && upload(input.files[0]));
  zone.addEventListener("keydown", (e) => {
    if (e.key === "Enter" || e.key === " ") {
      e.preventDefault();
      input.click();
    }
  });
  zone.addEventListener("dragover", (e) => {
    e.preventDefault();
    zone.classList.add("dragover");
  });
  zone.addEventListener("dragleave", () => zone.classList.remove("dragover"));
  zone.addEventListener("drop", (e) => {
    e.preventDefault();
    zone.classList.remove("dragover");
    const file = e.dataTransfer.files[0];
    if (file) upload(file);
  });
}

async function upload(file) {
  showUploadError("");
  if (!(file.type === "application/pdf" || file.name.toLowerCase().endsWith(".pdf"))) {
    return showUploadError("PDF 파일만 올릴 수 있어요.");
  }
  if (file.size > MAX_BYTES) {
    return showUploadError("파일이 너무 커요. 20MB 이하로 올려주세요.");
  }

  const form = new FormData();
  form.append("file", file);
  let res;
  try {
    res = await fetch("/api/jobs", { method: "POST", body: form });
  } catch {
    return showUploadError("서버에 연결할 수 없어요. 잠시 후 다시 시도해주세요.");
  }
  const body = await res.json().catch(() => ({}));
  if (!res.ok) return showUploadError(body.detail || "업로드에 실패했어요.");

  state.jobId = body.id;
  state.file = file;
  state.filename = file.name;
  state.downloaded = false;
  showStep("progress");
  $("#progress-file").textContent = file.name;
  startProgress();
  poll();
}

function showUploadError(msg) {
  const el = $("#upload-error");
  state.lastError = msg;  // 새 파일을 고르면 빈 문구로 불려서 이전 오류가 지워진다
  el.textContent = msg;
  el.hidden = !msg;
  $("#upload-error-help").hidden = !msg;
  $("#file").value = "";
}

// ---------------------------------------------------------------------------
// ② 변환 중
// ---------------------------------------------------------------------------

// 변환이 끝날 때까지 서버와 연결을 하나 열어둔다. Cloud Run은 열린 요청이 있을 때만 CPU를 주기 때문이다.
// 받은 내용은 쓰지 않는다. 연결이 끊기면 다음 진행 확인 때 다시 연다.
async function holdConnection(jobId) {
  if (state.holding === jobId) return;
  state.holding = jobId;
  try {
    await (await fetch(`/api/jobs/${jobId}/hold`)).text();
  } catch { /* 연결이 끊김: poll()이 다시 연다 */ }
  if (state.holding === jobId) state.holding = null;
}

async function poll() {
  clearTimeout(state.pollTimer);
  let job;
  try {
    job = await (await fetch(`/api/jobs/${state.jobId}`)).json();
  } catch {
    state.pollTimer = setTimeout(poll, POLL_MS * 2);
    return;
  }
  if (job.detail) return showProgressError(job.detail);

  state.pages = job.pages;
  if (job.status === "done") {
    finishProgress();
    return showResult();
  }
  if (job.status === "error") return showProgressError(job.error);
  holdConnection(state.jobId);
  updateProgress(job);
  state.pollTimer = setTimeout(poll, POLL_MS);
}

// ---- 변환 중 화면 ---------------------------------------------------------

// 악보 상식 카드 (초보자용, 짧게)
const TIPS = [
  "이 서비스는 <b>고정 도</b>로 읽어요. 어떤 조의 곡이든 건반의 C는 언제나 '도'예요.",
  "<b>♯(샵)</b>은 반음 올리라는 뜻이에요. 바로 오른쪽 건반을 쳐요.",
  "<b>♭(플랫)</b>은 반음 내리라는 뜻이에요. 바로 왼쪽 건반을 쳐요.",
  "<b>♮(제자리표)</b>는 ♯이나 ♭을 풀고 원래 음으로 돌아가라는 뜻이에요.",
  "마디 안에서 붙은 ♯, ♭은 <b>그 마디가 끝날 때까지</b> 같은 높이의 음에 계속 적용돼요.",
  "악보 맨 앞의 ♯, ♭(<b>조표</b>)은 곡 전체에 적용돼요.",
  "<b>높은음자리표</b>는 주로 오른손, <b>낮은음자리표</b>는 주로 왼손이 쳐요.",
  "검은 건반 두 개 묶음의 <b>바로 왼쪽 흰 건반</b>이 '도'예요.",
  "피아노 한가운데 있는 도를 <b>가온 도</b>라고 해요. 높은음자리표에서는 아래 덧줄 하나에 그려요.",
  "세로로 겹쳐 그린 음표(<b>화음</b>)는 동시에 눌러요.",
  "음표 옆에 <b>점</b>이 붙으면 원래 길이의 1.5배만큼 길게 쳐요.",
  "<b>붙임줄</b>로 이어진 같은 높이의 음은 한 번만 치고 길게 눌러요.",
  "<b>4/4박자</b>는 한 마디에 4분음표가 4개 들어간다는 뜻이에요.",
  "<b>p</b>(피아노)는 여리게, <b>f</b>(포르테)는 세게 치라는 뜻이에요.",
];
const TIP_MS = 5500;       // 카드가 바뀌는 간격
const TICK_MS = 250;       // 남은 시간, 진행 막대를 다시 그리는 간격
const STAGES = ["check", "staff", "notes", "labels"];
const STAGE_TITLE = {
  queued: "순서를 기다리고 있어요",
  check: "악보를 확인하고 있어요",
  staff: "오선과 음자리표를 찾고 있어요",
  notes: "음표를 찾고 있어요",
  labels: "계이름을 달고 있어요",
};

function startProgress() {
  stopProgress();
  const p = (state.progress = {
    eta: null,          // 화면에 보이는 남은 시간 (초). 1초마다 부드럽게 줄어든다
    started: null,      // 처리가 시작된 시각 (대기 시간은 빼고 잰다)
    pct: 0,
    tip: Math.floor(Math.random() * TIPS.length),
    scanSrc: "",
  });
  $("#bar-fill").style.width = "0%";
  $("#progress-eta").textContent = "";
  $("#progress-detail").textContent = "";
  $("#progress-title").textContent = "악보를 읽을 준비를 하고 있어요";
  $("#scan").hidden = true;
  renderStepper({ stage: "check", page_index: 0, music_pages: [] });
  showTip(p.tip, false);
  p.tipTimer = setInterval(() => showTip(++p.tip), TIP_MS);
  p.ticker = setInterval(tickProgress, TICK_MS);
}

function stopProgress() {
  const p = state.progress;
  if (!p) return;
  clearInterval(p.tipTimer);
  clearInterval(p.ticker);
  state.progress = null;
}

function finishProgress() {
  renderStepper({ stage: "done" });
  setBar(100);
  $("#progress-eta").textContent = "";
  stopProgress();
  setTabTitle("✅ 완료");
}

// 상식 카드 바꾸기: 위로 살짝 밀려나며 사라지고, 새 카드가 아래에서 떠오른다
function showTip(i, animate = true) {
  const card = $("#tip-card");
  const text = TIPS[((i % TIPS.length) + TIPS.length) % TIPS.length];
  if (!animate) {
    $("#tip-text").innerHTML = text;
    return;
  }
  card.classList.add("leaving");
  setTimeout(() => {
    $("#tip-text").innerHTML = text;
    card.classList.remove("leaving");
    card.classList.add("entering");
    card.offsetHeight;  // 시작 위치를 먼저 그리게 해서 전환이 보이게 한다
    card.classList.remove("entering");
  }, 450);
}

function updateProgress(job) {
  const p = state.progress;
  const stage = job.status === "queued" ? "queued" : job.stage || "check";
  if (stage !== "queued" && !p.started) p.started = Date.now();

  // 남은 시간: 서버 예상이 줄면 따라 내려가고, 늘면 3초 넘게 차이 날 때만 한 번에 1초씩 올린다
  // (화면 숫자가 오르락내리락하지 않고 거의 줄어들기만 하게)
  if (job.eta != null) {
    if (p.eta == null) p.eta = job.eta;
    else if (job.eta < p.eta) p.eta = (p.eta + job.eta) / 2;
    else if (job.eta - p.eta > 3) p.eta += 1;
  }

  $("#progress-title").textContent = STAGE_TITLE[stage] || STAGE_TITLE.check;
  $("#progress-detail").textContent = stage !== "queued" ? ""
    : job.ahead > 0 ? `앞에 ${job.ahead}개의 악보가 기다리고 있어요` : "곧 시작해요";

  // 여러 페이지면 페이지마다 오선 → 음표를 되풀이한다. 단계 표시는 뒤로 가지 않게 지금까지 간 곳까지 유지
  const at = STAGES.indexOf(stage);
  p.maxStage = Math.max(p.maxStage ?? -1, at);
  renderStepper({ ...job, stage: at < 0 ? stage : STAGES[p.maxStage] });
  renderScan(job, stage);
  tickProgress();
}

function tickProgress() {
  const p = state.progress;
  if (!p || !p.started) {
    setEta("");
    return setTabTitle(null);
  }
  if (p.eta != null) p.eta = Math.max(0, p.eta - TICK_MS / 1000);
  const elapsed = (Date.now() - p.started) / 1000;
  // 진행 막대: 지난 시간 / (지난 시간 + 남은 시간). 뒤로 가지 않고, 끝나기 전에는 99%까지만
  if (p.eta != null) p.pct = Math.max(p.pct, Math.min(99, (elapsed / (elapsed + p.eta)) * 100));
  setBar(p.pct);
  setEta(p.eta == null ? "남은 시간을 계산하고 있어요" : formatEta(p.eta));
  setTabTitle(`(${Math.floor(p.pct)}%)`);
}

function formatEta(sec) {
  if (sec < 1) return "거의 다 됐어요";
  const s = Math.ceil(sec);
  if (s < 60) return `약 ${s}초 남았어요`;
  return `약 ${Math.floor(s / 60)}분 ${s % 60}초 남았어요`;
}

function setBar(pct) {
  $("#bar-fill").style.width = `${pct}%`;
  $(".bar").setAttribute("aria-valuenow", Math.round(pct));
}

function setEta(text) {
  $("#progress-eta").textContent = text;
}

// 단계 표시. 여러 페이지면 진행 중인 단계 아래에 지금 읽는 페이지를 적는다 (예: 2/3페이지)
function renderStepper(job) {
  const n = (job.music_pages || []).length;
  const at = STAGES.indexOf(job.stage);  // queued면 -1
  for (const li of $("#stepper").children) {
    const idx = STAGES.indexOf(li.dataset.stage);
    const done = job.stage === "done" || at > idx;
    const active = !done && at === idx;
    li.classList.toggle("done", done);
    li.classList.toggle("active", active);
    li.querySelector(".step-sub").textContent =
      active && n > 1 && (idx === 1 || idx === 2) ? `${(job.page_index || 0) + 1}/${n}페이지` : "";
  }
}

// 지금 읽고 있는 원본 페이지를 보여준다 (이미지는 처리 시작 직후에 만들어진다)
function renderScan(job, stage) {
  const p = state.progress;
  const pages = job.music_pages || [];
  if (stage === "queued" || !pages.length) return;
  const page = pages[Math.min(job.page_index || 0, pages.length - 1)];
  const src = `/api/jobs/${state.jobId}/pages/${page}`;
  if (p.scanSrc !== src) {
    p.scanSrc = src;
    const img = $("#scan-img");
    img.onload = () => ($("#scan").hidden = false);
    img.onerror = () => (p.scanSrc = "");  // 아직 준비 안 됐으면 다음 확인 때 다시
    img.src = src;
  }
  $("#scan-caption").textContent = stage === "labels"
    ? "계이름을 달고 있어요"
    : pages.length > 1 ? `${page}페이지를 읽고 있어요` : "악보를 읽고 있어요";
}

// 다른 탭에 가 있어도 진행 상황이 보이게 탭 제목을 바꾼다
function setTabTitle(prefix) {
  document.title = prefix ? `${prefix} ${BASE_TITLE}` : BASE_TITLE;
}

// "✅ 완료"는 사용자가 탭으로 돌아와서 본 뒤 잠시 후 원래 제목으로 되돌린다
document.addEventListener("visibilitychange", () => {
  if (!document.hidden && document.title.startsWith("✅")) {
    setTimeout(() => document.title.startsWith("✅") && setTabTitle(null), 3000);
  }
});

function showProgressError(msg) {
  stopProgress();
  setTabTitle("⚠️");
  $(".progress-card").hidden = true;
  $("#progress-error").hidden = false;
  $("#progress-error-msg").textContent = msg || "알 수 없는 오류가 났어요.";
  state.lastError = $("#progress-error-msg").textContent;
}

// ---------------------------------------------------------------------------
// ③ 결과
// ---------------------------------------------------------------------------

function bindResult() {
  $("#prev").addEventListener("click", () => goToPage(state.page - 1));
  $("#next").addEventListener("click", () => goToPage(state.page + 1));
  $("#zoom-in").addEventListener("click", () => setZoom(state.zoomIndex + 1));
  $("#zoom-out").addEventListener("click", () => setZoom(state.zoomIndex - 1));
  setZoom(0);
  document.addEventListener("keydown", (e) => {
    if ($("#step-result").hidden || e.target.matches("input")) return;
    if (e.key === "ArrowLeft") goToPage(state.page - 1);
    if (e.key === "ArrowRight") goToPage(state.page + 1);
  });
  $("#download").addEventListener("click", downloadPdf);
  document.querySelectorAll('[data-action="restart"]').forEach((b) => b.addEventListener("click", restart));
}

async function showResult() {
  // 결과를 한 번에 받는다 (페이지 이미지 + 크기별 계이름 위치). 받으면 서버는 이 작업을 잊는다.
  let job;
  try {
    const res = await fetch(`/api/jobs/${state.jobId}/result`);
    if (!res.ok) throw new Error((await res.json().catch(() => ({}))).detail || "결과를 받지 못했어요.");
    job = await res.json();
  } catch (err) {
    return showProgressError(err.message || "결과를 받지 못했어요. 악보를 다시 올려주세요.");
  }
  state.jobId = null;
  state.pageImages = job.pages.map((p) => p.image);
  state.layoutCache = new Map(Object.entries(job.layouts));
  showReuploadNotice(job);
  reloadLayout();
  const n = state.layout.pages.reduce((s, p) => s + p.labels.length, 0);
  const skipped = state.layout.pages.map((p, i) => (p.labels.length ? 0 : i + 1)).filter(Boolean);
  $("#result-summary").textContent = `${state.filename} · ${state.pages}페이지 · 계이름 ${n}곳` +
    (skipped.length ? ` · ${skipped.join(", ")}페이지는 악보가 아니라서 그대로 두었어요` : "");
  placeStylePanel("result");
  applyStyle();
  showStep("result");
  goToPage(1);
}

// 계이름을 달았던 PDF를 다시 올린 경우: 서버가 기존 계이름을 지웠다고 알리고,
// 사용자가 스타일을 따로 고르지 않았으면 그 PDF를 만들 때 고른 스타일을 이어받는다.
function showReuploadNotice(job) {
  const el = $("#result-notice");
  el.hidden = !job.reuploaded;
  if (!job.reuploaded) return;
  let msg = "이미 계이름이 달린 악보라서, 기존 계이름을 지우고 새로 달았어요.";
  const prev = job.prev_style;
  if (prev && !state.styleTouched) {
    const fonts = state.styles.fonts.map((f) => f.name);
    const colors = state.styles.colors.map((c) => c.name);
    const hands = state.styles.hands.map((h) => h.value);
    if (fonts.includes(prev.font)) state.style.font = prev.font;
    if (colors.includes(prev.color) || /^#[0-9a-f]{6}$/i.test(prev.color || "")) state.style.color = prev.color;
    if (hands.includes(prev.hands)) state.style.hands = prev.hands;
    const size = Number(prev.size);
    if (size >= state.styles.size.min && size <= state.styles.size.max) state.style.size = Math.round(size * 10) / 10;
    msg += " 그때 고른 스타일도 불러왔어요.";
  }
  el.textContent = msg;
}

// 결과에 들어 있는 크기별 배치 중 지금 크기의 것을 화면에 올린다 (서버에 다시 묻지 않는다)
function reloadLayout() {
  const layout = state.layoutCache.get(sizeKey(state.style.size));
  if (!layout) return;
  state.layout = layout;
  if (!$("#step-result").hidden) renderPageLabels();
}

function goToPage(n) {
  if (n < 1 || n > state.pages) return;
  state.page = n;
  $("#page-indicator").textContent = `${n} / ${state.pages}`;
  $("#prev").disabled = n === 1;
  $("#next").disabled = n === state.pages;
  $("#page-img").src = state.pageImages[n - 1];
  $("#page-notice").hidden = state.layout.pages[n - 1].labels.length > 0;
  renderPageLabels();
}

function renderPageLabels() {
  const box = $("#labels");
  box.style.setProperty("--size-ratio", state.style.size / state.layout.size);
  renderLabels(box, state.layout.pages[state.page - 1]);
}

const ZOOMS = [1, 1.5, 2];

function setZoom(i) {
  state.zoomIndex = Math.max(0, Math.min(ZOOMS.length - 1, i));
  const z = ZOOMS[state.zoomIndex];
  $("#sheet").style.setProperty("--zoom", z);
  $("#zoom-indicator").textContent = `${Math.round(z * 100)}%`;
  $("#zoom-out").disabled = state.zoomIndex === 0;
  $("#zoom-in").disabled = state.zoomIndex === ZOOMS.length - 1;
}

// 배치 데이터(PDF 좌표, pt)를 페이지 폭 대비 비율로 바꿔서 얹는다 → 화면 크기와 무관하게 정확한 자리.
// 같은 계이름(id)은 글자 칸을 새로 만들지 않고 자리와 크기만 바꾼다 → CSS transition으로 부드럽게 움직인다.
function renderLabels(box, page) {
  if (!box) return;
  if (!page) return box.replaceChildren();
  const old = new Map([...box.children].map((d) => [d.dataset.id, d]));
  const next = [];
  for (const l of page.labels) {
    let div = old.get(l.id);
    if (!div) {
      div = document.createElement("div");
      div.className = "label";
      div.dataset.id = l.id;
      div.dataset.hand = l.hand || "right";
    }
    div.style.left = `${(l.x / page.width) * 100}%`;
    div.style.top = `${(l.y / page.height) * 100}%`;
    div.style.setProperty("--fs", `${(l.font_size / page.width) * 100}cqw`);
    const text = l.lines.join("\n");
    if (div.dataset.text !== text) {
      div.dataset.text = text;
      div.replaceChildren(...l.lines.map((line) => {
        const span = document.createElement("span");
        span.textContent = line;
        return span;
      }));
    }
    next.push(div);
  }
  box.replaceChildren(...next);
}

// ---------------------------------------------------------------------------
// 공통
// ---------------------------------------------------------------------------

function showStep(name) {
  for (const s of ["upload", "progress", "result"]) $(`#step-${s}`).hidden = s !== name;
}

function restart() {
  clearTimeout(state.pollTimer);
  stopProgress();
  setTabTitle(null);
  Object.assign(state, { jobId: null, file: null, filename: "", pageImages: [], downloaded: false,
    layout: null, layoutCache: new Map(), page: 1, pages: 1 });
  $("#result-notice").hidden = true;
  $("#labels").replaceChildren();
  $(".progress-card").hidden = false;
  $("#progress-error").hidden = true;
  $("#file").value = "";
  placeStylePanel("upload");
  showStep("upload");
}

// ---------------------------------------------------------------------------
// 오류 신고 → 서버 → 운영자의 디스코드 채널 (서버는 저장하지 않는다)
// ---------------------------------------------------------------------------

function currentScreen() {
  if (!$("#step-result").hidden) return `결과 ${state.page}/${state.pages}쪽`;
  if (!$("#step-progress").hidden) return "변환 중";
  return "업로드";
}

// 개인정보 처리방침 창. 문의 창 위에도 겹쳐 뜨고, 닫으면 쓰던 문의로 돌아간다
function bindPrivacy() {
  const dialog = $("#privacy-dialog");
  document.querySelectorAll('[data-action="privacy"]').forEach((b) => b.addEventListener("click", () => {
    dialog.showModal();
    $(".privacy-body").scrollTop = 0;
  }));
  $('[data-action="privacy-close"]').addEventListener("click", () => dialog.close());
  dialog.addEventListener("click", (e) => { if (e.target === dialog) dialog.close(); });
}

function bindReport() {
  const dialog = $("#report-dialog");
  const form = $("#report-form");
  const message = $("#report-message");
  const errorEl = $("#report-error");
  const send = $("#report-send");

  const INTRO = {
    "": "불편했던 점이나 잘못된 계이름을 알려주세요. 고치는 데 큰 도움이 돼요.",
    label: "몇째 줄 몇째 마디인지 적어주시면 빨리 찾을 수 있어요. 보고 계신 쪽 번호는 함께 보내요.",
  };
  const open = (e) => {
    $("#report-intro").textContent = INTRO[e.currentTarget.dataset.kind || ""];
    form.hidden = false;
    $("#report-done").hidden = true;
    errorEl.hidden = true;
    const ctx = [`화면: ${currentScreen()}`];
    if (state.lastError) ctx.push(`오류 문구: “${state.lastError}”`);
    $("#report-context").textContent = `함께 보내는 정보 · ${ctx.join(" · ")} · 브라우저 종류`;
    dialog.showModal();
    message.focus();
  };
  const close = () => dialog.close();

  document.querySelectorAll('[data-action="report"]').forEach((b) => b.addEventListener("click", open));
  dialog.querySelectorAll('[data-action="report-close"]').forEach((b) => b.addEventListener("click", close));
  // 창 바깥(어두운 배경)을 누르면 닫는다. 쓰던 글은 다시 열면 그대로 있다
  dialog.addEventListener("click", (e) => { if (e.target === dialog) close(); });
  message.addEventListener("input", () => { $("#report-count").textContent = message.value.length; });

  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    const text = message.value.trim();
    if (!text) {
      errorEl.textContent = "어떤 일이 있었는지 적어주세요.";
      errorEl.hidden = false;
      message.focus();
      return;
    }
    errorEl.hidden = true;
    send.disabled = true;
    send.textContent = "보내는 중…";
    try {
      const res = await fetch("/api/report", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          message: text,
          contact: $("#report-contact").value.trim(),
          error: state.lastError.slice(0, 300),
          screen: currentScreen(),
          browser: navigator.userAgent.slice(0, 300),
          website: $("#report-website").value,
        }),
      });
      if (!res.ok) {
        const body = await res.json().catch(() => ({}));
        throw new Error(typeof body.detail === "string" ? body.detail : "신고를 보내지 못했어요. 잠시 후 다시 시도해주세요.");
      }
      form.reset();
      $("#report-count").textContent = "0";
      form.hidden = true;
      $("#report-done").hidden = false;
      $("#report-done .btn").focus();
    } catch (err) {
      errorEl.textContent = err.message === "Failed to fetch" ? "서버에 연결할 수 없어요. 잠시 후 다시 시도해주세요." : err.message;
      errorEl.hidden = false;
    } finally {
      send.disabled = false;
      send.textContent = "보내기";
    }
  });
}
