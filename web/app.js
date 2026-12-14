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
  jobId: null,
  filename: "",
  pages: 1,
  page: 1,
  layout: null,         // 지금 화면에 그린 배치 데이터
  layoutCache: new Map(),  // 크기("1.2") -> 배치 데이터. 한 번 받은 크기는 다시 요청하지 않는다
  example: null,        // 첫 화면 예시 악보의 크기별 배치 데이터
  styleTouched: false,  // 사용자가 스타일을 직접 바꿨는지 (다시 올린 악보의 이전 스타일을 덮어쓸지 정할 때)
  pollTimer: null,
};

const sizeKey = (size) => Number(size).toFixed(1);

// ---------------------------------------------------------------------------
// 시작
// ---------------------------------------------------------------------------

init();

async function init() {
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

  // 주소에 작업 번호(#id)가 있으면 이어서 보여준다 → 새로고침해도 작업을 잃지 않는다
  const id = location.hash.slice(1);
  if (/^[0-9a-f]{32}$/.test(id)) resume(id);
}

async function resume(id) {
  const res = await fetch(`/api/jobs/${id}`);
  if (!res.ok) {
    history.replaceState(null, "", location.pathname);
    return showUploadError("이전 작업이 만료됐어요. 악보를 다시 올려주세요.");
  }
  const job = await res.json();
  state.jobId = id;
  state.filename = job.filename;
  showStep("progress");
  $("#progress-file").textContent = job.filename;
  poll();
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
    updateDownloadLink();
    renderExample();
    // 1) 바로: 지금 그려진 배치의 글자만 비율대로 키운다 → 막대를 끄는 동안 부드럽게 따라온다
    if (state.layout) {
      $("#labels").style.setProperty("--size-ratio", state.style.size / state.layout.size);
    }
    // 2) 잠깐 멈추면: 그 크기의 정확한 배치(빔 피하기 등)를 받아와서 바꿔 끼운다
    clearTimeout(sizeTimer);
    sizeTimer = setTimeout(reloadLayout, 120);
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
  updateDownloadLink();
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

function updateDownloadLink() {
  if (!state.jobId) return;
  const q = new URLSearchParams({
    font: state.style.font,
    color: state.style.color,
    size: state.style.size.toFixed(1),
    hands: state.style.hands,
  });
  $("#download").href = `/api/jobs/${state.jobId}/download?${q}`;
}

// ---------------------------------------------------------------------------
// 무료 악보 목록 (scripts/make_free_scores.py가 만든 web/scores/scores.json)
// ---------------------------------------------------------------------------

async function loadFreeScores() {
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
  state.filename = file.name;
  history.replaceState(null, "", `#${body.id}`);
  showStep("progress");
  $("#progress-file").textContent = file.name;
  setProgress(0, "악보를 읽을 준비를 하고 있어요", "");
  poll();
}

function showUploadError(msg) {
  const el = $("#upload-error");
  el.textContent = msg;
  el.hidden = !msg;
  $("#file").value = "";
}

// ---------------------------------------------------------------------------
// ② 변환 중
// ---------------------------------------------------------------------------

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
  if (job.status === "queued") {
    const msg = job.ahead > 0 ? `앞에 ${job.ahead}개의 악보가 기다리고 있어요` : "곧 시작해요";
    setProgress(0, "순서를 기다리고 있어요", msg);
  } else if (job.status === "processing") {
    const pct = Math.round(job.progress * 100);
    setProgress(pct, "악보를 읽고 있어요", `${pct}% · ${job.pages}페이지 (페이지당 약 10초)`);
  } else if (job.status === "done") {
    setProgress(100, "거의 다 됐어요", "");
    return showResult(job);
  } else if (job.status === "error") {
    return showProgressError(job.error);
  }
  state.pollTimer = setTimeout(poll, POLL_MS);
}

function setProgress(pct, title, detail) {
  $("#bar-fill").style.width = `${pct}%`;
  $(".bar").setAttribute("aria-valuenow", pct);
  $("#progress-title").textContent = title;
  $("#progress-detail").textContent = detail;
}

function showProgressError(msg) {
  $(".progress-card").hidden = true;
  $("#progress-error").hidden = false;
  $("#progress-error-msg").textContent = msg || "알 수 없는 오류가 났어요.";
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
  document.querySelectorAll('[data-action="restart"]').forEach((b) => b.addEventListener("click", restart));
}

async function showResult(job) {
  showReuploadNotice(job);
  await reloadLayout();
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

async function reloadLayout() {
  if (!state.jobId) return;
  const key = sizeKey(state.style.size);
  let layout = state.layoutCache.get(key);
  if (!layout) {
    const res = await fetch(`/api/jobs/${state.jobId}/layout?size=${key}`);
    if (!res.ok) return;
    layout = await res.json();
    state.layoutCache.set(key, layout);
  }
  // 기다리는 사이에 막대가 또 움직였으면 이 응답은 저장만 하고 그리지 않는다 (처음 받는 배치는 예외)
  if (key !== sizeKey(state.style.size) && state.layout) return;
  state.layout = layout;
  if (!$("#step-result").hidden) renderPageLabels();
}

function goToPage(n) {
  if (n < 1 || n > state.pages) return;
  state.page = n;
  $("#page-indicator").textContent = `${n} / ${state.pages}`;
  $("#prev").disabled = n === 1;
  $("#next").disabled = n === state.pages;
  $("#page-img").src = `/api/jobs/${state.jobId}/pages/${n}`;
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
  Object.assign(state, { jobId: null, layout: null, layoutCache: new Map(), page: 1, pages: 1 });
  $("#result-notice").hidden = true;
  $("#labels").replaceChildren();
  history.replaceState(null, "", location.pathname);
  $(".progress-card").hidden = false;
  $("#progress-error").hidden = true;
  $("#file").value = "";
  placeStylePanel("upload");
  showStep("upload");
}
