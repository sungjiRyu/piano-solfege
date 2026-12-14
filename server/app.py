"""웹 서버: 업로드 → 악보 검사 → 악보 인식(대기열) → 미리보기 데이터 → PDF 다운로드.

실행: .venv/bin/uvicorn server.app:app --port 8000   (프로젝트 폴더에서)
로그: 실행한 터미널 창 + logs/server.log
"""
import json
import logging
import re
import shutil
import threading
import time
import unicodedata
import uuid
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import quote

import pymupdf
from fastapi import FastAPI, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles

from piano_solfege.layer import looks_labeled, strip_labels
from piano_solfege.layout import layout_document
from piano_solfege.omr import OmrError, OmrTimeout, read_omr, run_audiveris
from piano_solfege.precheck import music_pages
from piano_solfege.render import render_pdf
from piano_solfege.solfege import assign_labels
from piano_solfege.styles import COLORS, FONTS, HANDS, SIZE_MAX, SIZE_MIN, Style

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data" / "jobs"
WEB_DIR = ROOT / "web"
FONT_DIR = ROOT / "fonts"

MAX_BYTES = 20 * 1024 * 1024   # 업로드 최대 20MB
MAX_PAGES = 10                 # 최대 10페이지
MAX_CONCURRENT = 2             # 동시에 악보 인식하는 개수 (서버 부담의 대부분)
PREVIEW_DPI = 200              # 미리보기 페이지 이미지 해상도 (200% 확대에서도 흐리지 않게)
# 악보 인식 시간 제한: 기본 60초 + 페이지당 30초 (보통은 페이지당 6~10초)
OMR_TIMEOUT_BASE, OMR_TIMEOUT_PER_PAGE = 60, 30

# ---------------------------------------------------------------------------
# 예상 시간: 인식 시간은 오선 수에 거의 비례한다 (미뉴에트 오선 12개 7.7초, 엘리제 37개 22.1초)
# 실제로 걸린 시간으로 "오선 하나당 초"를 조금씩 고쳐서 서버 컴퓨터에 맞춘다 (data/timing.json)
# ---------------------------------------------------------------------------
ETA_BASE = 1.0          # Audiveris 시작 등 고정 시간 (초)
ETA_PER_STAFF = 0.57    # 오선 하나당 초 (처음 값)
ETA_LEARN = 0.3         # 새 측정값을 얼마나 반영할지
ETA_AFTER = 0.3         # 인식 뒤 계이름 달기 (초)
TIMING_FILE = ROOT / "data" / "timing.json"
_timing_lock = threading.Lock()


def per_staff_seconds():
    try:
        return float(json.loads(TIMING_FILE.read_text())["per_staff"])
    except (OSError, ValueError, KeyError, TypeError):
        return ETA_PER_STAFF


def learn_timing(staves, seconds):
    if staves <= 0:
        return
    measured = max(0.05, (seconds - ETA_BASE) / staves)
    with _timing_lock:
        new = per_staff_seconds() * (1 - ETA_LEARN) + measured * ETA_LEARN
        TIMING_FILE.parent.mkdir(parents=True, exist_ok=True)
        TIMING_FILE.write_text(json.dumps({"per_staff": round(new, 4)}))
    return new

ALREADY_LABELED = ("이미 계이름이 달린 악보 같아요. 다른 프로그램에서 저장하면서 계이름 정보가 사라져서 지울 수 없어요. "
                   "계이름이 없는 원본 악보를 올려주세요.")
NOT_MUSIC = "이 파일에서 피아노 악보를 찾지 못했어요. 악보 PDF가 맞는지 확인해주세요."
TOO_SLOW = ("악보를 읽는 데 시간이 너무 오래 걸려서 멈췄어요. "
            "악보가 아닌 페이지가 섞여 있거나 악보가 아주 복잡하면 그럴 수 있어요.")

# ---------------------------------------------------------------------------
# 로그: 터미널과 logs/server.log에 같이 남긴다
# ---------------------------------------------------------------------------
LOG_DIR = ROOT / "logs"
LOG_DIR.mkdir(exist_ok=True)
log = logging.getLogger("piano_solfege")
log.setLevel(logging.INFO)
if not log.handlers:
    _fmt = logging.Formatter("%(asctime)s %(levelname)-5s %(message)s", "%H:%M:%S")
    for _h in (logging.StreamHandler(), logging.FileHandler(LOG_DIR / "server.log", encoding="utf-8")):
        _h.setFormatter(_fmt)
        log.addHandler(_h)
    log.propagate = False


class _HidePolling(logging.Filter):
    """화면이 1초마다 보내는 진행 상황 요청은 접속 로그에서 숨긴다 (너무 많아서 다른 로그가 묻힘)."""
    _poll = re.compile(r"/api/jobs/[0-9a-f]{32}$")

    def filter(self, record):
        args = record.args if isinstance(record.args, tuple) else ()
        return not (len(args) >= 3 and args[1] == "GET" and self._poll.match(str(args[2])))


logging.getLogger("uvicorn.access").addFilter(_HidePolling())

executor = ThreadPoolExecutor(max_workers=MAX_CONCURRENT)


@asynccontextmanager
async def lifespan(app):
    yield
    # 서버를 끌 때 업로드 파일을 지운다 (MVP: 작업은 메모리에만 있으므로 재시작하면 어차피 쓸 수 없음)
    executor.shutdown(wait=False, cancel_futures=True)
    shutil.rmtree(DATA_DIR, ignore_errors=True)


app = FastAPI(title="계이름 악보", lifespan=lifespan)


@dataclass
class Job:
    id: str
    filename: str
    pages: int
    page_sizes: list
    status: str = "queued"      # queued → processing → done / error
    progress: float = 0.0       # 악보 인식 진행률 (0~1, 단계별 실제 시간 비중으로 센다)
    stage: str = "queued"       # 화면 단계: queued → check(악보 확인) → staff(오선) → notes(음표) → labels(계이름) → done
    music_pages: list = field(default_factory=list)  # 인식할 악보 페이지 번호
    page_index: int = 0         # 지금 읽는 악보 페이지 순서 (0부터)
    staves: int = 0             # 인식할 페이지의 오선 수 합 (예상 시간 계산)
    estimate: float = 0.0       # 인식에 걸릴 것으로 예상한 시간 (초)
    omr_started: float = 0.0    # 인식을 시작한 시각
    error: str | None = None
    created: float = field(default_factory=time.time)
    sheets: list | None = None  # 인식 결과 (배치를 다른 크기로 다시 계산할 때 사용)
    layouts: dict = field(default_factory=dict)  # 크기 -> 배치 데이터
    skipped: list = field(default_factory=list)  # 계이름을 달지 못한 페이지 번호 (악보가 아니거나 인식 실패)
    reuploaded: bool = False    # 우리가 계이름을 달았던 PDF를 다시 올렸는지 (기존 계이름은 지우고 시작)
    prev_style: dict | None = None  # 그 PDF를 만들 때 고른 스타일

    @property
    def dir(self):
        return DATA_DIR / self.id

    @property
    def short(self):
        """로그용 짧은 작업 번호"""
        return self.id[:8]


jobs: dict[str, Job] = {}
jobs_lock = threading.Lock()


# ---------------------------------------------------------------------------
# 작업 처리 (대기열의 일꾼 스레드에서 실행)
# ---------------------------------------------------------------------------

def process(job: Job):
    job.status = "processing"
    job.stage = "check"
    started = time.time()
    log.info("[%s] 처리 시작 (대기 %.1f초)", job.short, started - job.created)
    try:
        pdf = job.dir / "original.pdf"

        # 미리보기용 페이지 이미지 (계이름 없는 원본)
        with pymupdf.open(pdf) as doc:
            for i, page in enumerate(doc):
                page.get_pixmap(dpi=PREVIEW_DPI).save(job.dir / f"page-{i + 1}.png")

        # 0단계: 악보 페이지 검사. 악보가 아닌 페이지는 Audiveris에 넘기지 않는다
        t = time.time()
        pages, staves = music_pages(pdf)
        log.info("[%s] 악보 검사 %.2f초: 악보 페이지 %s / 전체 %d (페이지별 오선 수 %s)",
                 job.short, time.time() - t, pages or "없음", job.pages, staves)
        if not pages:
            raise OmrError(NOT_MUSIC)
        job.music_pages = pages
        job.staves = sum(staves[p - 1] for p in pages)
        job.estimate = ETA_BASE + per_staff_seconds() * job.staves

        def on_progress(r, stage, i):
            job.progress, job.stage, job.page_index = r, stage, i

        timeout = OMR_TIMEOUT_BASE + OMR_TIMEOUT_PER_PAGE * len(pages)
        job.stage = "staff"
        job.omr_started = t = time.time()
        omr = run_audiveris(pdf, job.dir / "omr", pages, on_progress, timeout)
        took = time.time() - t
        job.stage, job.progress = "labels", 1.0
        new = learn_timing(job.staves, took)
        log.info("[%s] 악보 인식 %.1f초 (%d페이지, 오선 %d개, 예상 %.1f초, 제한 %d초) → 오선당 %.2f초로 조정",
                 job.short, took, len(pages), job.staves, job.estimate, timeout, new or 0)

        sheets = read_omr(omr, job.pages)
        if not any(s and s.heads for s in sheets):
            raise OmrError(NOT_MUSIC)
        assign_labels(sheets)
        job.sheets = sheets
        job.skipped = [i + 1 for i, s in enumerate(sheets) if not (s and s.heads)]
        layout = get_layout(job, 1.0)

        labels = [l for p in layout["pages"] for l in p["labels"]]
        log.info("[%s] 완료 %.1f초: 음표 %d개, 계이름 %d곳 (겹침 의심 %d곳), 건너뛴 페이지 %s",
                 job.short, time.time() - started, sum(len(s.heads) for s in sheets if s),
                 len(labels), sum(l["collision"] for l in labels), job.skipped or "없음")
        job.progress = 1.0
        job.stage = "done"
        job.status = "done"
    except OmrTimeout as e:
        log.warning("[%s] 시간 초과: %s", job.short, e)
        job.status, job.error = "error", TOO_SLOW
    except OmrError as e:
        first, _, detail = str(e).partition("\n")
        log.warning("[%s] 실패: %s%s", job.short, first, f"\n{detail}" if detail else "")
        job.status, job.error = "error", first
    except Exception as e:  # 예상하지 못한 오류도 사용자에게 알린다
        log.exception("[%s] 예상하지 못한 오류", job.short)
        job.status, job.error = "error", f"처리 중 오류가 났어요: {e}"


def get_layout(job: Job, size: float):
    """크기별 배치 데이터. 한 번 계산하면 저장해두고 다시 쓴다."""
    key = round(size, 2)
    if key not in job.layouts:
        job.layouts[key] = layout_document(job.sheets, job.page_sizes, key)
    return job.layouts[key]


def find_job(job_id: str) -> Job:
    job = jobs.get(job_id)
    if not job:
        raise HTTPException(404, "작업을 찾을 수 없어요. 악보를 다시 올려주세요.")
    return job


def require_done(job: Job):
    if job.status != "done":
        raise HTTPException(409, "아직 변환이 끝나지 않았어요.")


# ---------------------------------------------------------------------------
# API
# ---------------------------------------------------------------------------

@app.get("/api/styles")
def styles():
    return {
        "fonts": [{"name": n, "file": f"/fonts/{f}"} for n, f in FONTS.items()],
        "colors": [{"name": n, "hex": h} for n, h in COLORS.items()],
        "hands": [{"value": v, "name": n} for v, n in HANDS.items()],
        "default": {"font": Style.font, "color": Style.color, "size": Style.size, "hands": Style.hands},
        "size": {"min": SIZE_MIN, "max": SIZE_MAX},
    }


@app.post("/api/jobs")
async def create_job(file: UploadFile):
    data = await file.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise HTTPException(413, f"파일이 너무 커요. {MAX_BYTES // 1024 // 1024}MB 이하로 올려주세요.")
    if not data.startswith(b"%PDF"):
        raise HTTPException(415, "PDF 파일만 올릴 수 있어요.")
    try:
        with pymupdf.open(stream=data, filetype="pdf") as doc:
            if doc.needs_pass:
                raise HTTPException(400, "암호가 걸린 PDF는 사용할 수 없어요.")
            page_sizes = [(p.rect.width, p.rect.height) for p in doc]
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(400, "PDF를 열 수 없어요. 파일이 손상되지 않았는지 확인해주세요.")
    if not page_sizes:
        raise HTTPException(400, "빈 PDF예요.")
    if len(page_sizes) > MAX_PAGES:
        raise HTTPException(400, f"{MAX_PAGES}페이지 이하의 악보만 올릴 수 있어요. (지금 {len(page_sizes)}페이지)")

    # 이미 계이름을 단 PDF면 계이름 레이어를 지워서 원본 악보로 되돌린다 (두 겹으로 찍히지 않게)
    try:
        data, layer_info = strip_labels(data)
    except Exception:
        log.exception("계이름 레이어 지우기 실패 → 받은 파일 그대로 진행")
        layer_info = {"found": False, "removed": 0, "style": None}
    # 레이어는 없는데 계이름이 그려져 있으면 (미리보기 등에서 다시 저장했거나 예전에 만든 파일) 지울 수 없어서 안내한다
    if not layer_info["found"]:
        n = looks_labeled(data)
        if n:
            log.info("계이름 악보로 보여서 거절 (레이어 없음, 계이름 %d곳): %s", n, file.filename)
            raise HTTPException(422, ALREADY_LABELED)

    job = Job(id=uuid.uuid4().hex, filename=file.filename or "악보.pdf",
              pages=len(page_sizes), page_sizes=page_sizes,
              reuploaded=layer_info["found"], prev_style=layer_info["style"])
    job.dir.mkdir(parents=True)
    (job.dir / "original.pdf").write_bytes(data)
    with jobs_lock:
        jobs[job.id] = job
    log.info("[%s] 업로드: %d페이지, %.1fMB", job.short, job.pages, len(data) / 1024 / 1024)
    if job.reuploaded:
        log.info("[%s] 계이름 악보 재업로드 → 기존 계이름 %d묶음 지움 (이전 스타일 %s)",
                 job.short, layer_info["removed"], job.prev_style)
    executor.submit(process, job)
    return {"id": job.id}


@app.get("/api/jobs/{job_id}")
def job_status(job_id: str):
    job = find_job(job_id)
    ahead = 0
    if job.status == "queued":
        # 내 앞에 기다리거나 처리 중인 작업 수에서 동시 처리 개수만큼 빼면 대기 순서
        busy = sum(1 for j in jobs.values()
                   if j.status in ("queued", "processing") and j.created < job.created)
        ahead = max(0, busy - MAX_CONCURRENT + 1)
    return {"id": job.id, "status": job.status, "progress": round(job.progress, 3),
            "stage": job.stage, "page_index": job.page_index, "music_pages": job.music_pages,
            "eta": remaining_seconds(job),
            "ahead": ahead, "pages": job.pages, "filename": job.filename, "error": job.error,
            "skipped": job.skipped, "reuploaded": job.reuploaded, "prev_style": job.prev_style}


def remaining_seconds(job: Job):
    """남은 시간 예상 (초). 예상할 수 없으면 None

    처음에는 오선 수로 정한 예상을 믿고, 진행될수록 실제 속도(지난 시간 / 진행률)를 더 믿는다.
    """
    if job.stage in ("check",) and not job.estimate:
        return None
    if job.stage == "check":
        return round(job.estimate + ETA_AFTER, 1)
    if job.stage in ("staff", "notes"):
        elapsed = time.time() - job.omr_started
        p = job.progress
        total = job.estimate
        if p > 0.05:
            trust = min(1.0, p * 1.5)
            total = job.estimate * (1 - trust) + (elapsed / p) * trust
        return round(max(0.0, total - elapsed) + ETA_AFTER, 1)
    if job.stage == "labels":
        return ETA_AFTER
    return None


@app.get("/api/jobs/{job_id}/pages/{n}")
def page_image(job_id: str, n: int):
    job = find_job(job_id)
    path = job.dir / f"page-{n}.png"
    if not 1 <= n <= job.pages or not path.exists():
        raise HTTPException(404, "페이지가 없어요.")
    return FileResponse(path, media_type="image/png")


@app.get("/api/jobs/{job_id}/layout")
def layout(job_id: str, size: float = Query(Style.size, ge=SIZE_MIN, le=SIZE_MAX)):
    job = find_job(job_id)
    require_done(job)
    return get_layout(job, size)


@app.get("/api/jobs/{job_id}/download")
def download(job_id: str, font: str = Style.font, color: str = Style.color,
             size: float = Query(Style.size, ge=SIZE_MIN, le=SIZE_MAX), hands: str = Style.hands):
    job = find_job(job_id)
    require_done(job)
    try:
        style = Style(font, color, size, hands).validate()
    except ValueError as e:
        raise HTTPException(400, str(e))
    pdf = render_pdf(job.dir / "original.pdf", get_layout(job, size), style)
    log.info("[%s] 다운로드: %s / %s / 크기 %.1f / %s (%dKB)", job.short, style.font, style.color, size,
             HANDS[style.hands], len(pdf) // 1024)
    # 맥에서 올린 한글 파일 이름은 자모가 풀린 형태(NFD)일 수 있어서 합친 형태(NFC)로 맞춘다
    stem = unicodedata.normalize("NFC", Path(job.filename).stem)
    if stem.endswith("_계이름"):  # 다시 올린 파일이면 '_계이름_계이름'이 되지 않게
        stem = stem[: -len("_계이름")]
    name = f"{stem}_계이름.pdf"
    return Response(pdf, media_type="application/pdf", headers={
        "Content-Disposition": f"attachment; filename=\"solfege.pdf\"; filename*=UTF-8''{quote(name)}"})


# 폰트(미리보기 웹폰트)와 화면 파일. API 경로보다 뒤에 등록해야 API가 가려지지 않는다.
app.mount("/fonts", StaticFiles(directory=FONT_DIR), name="fonts")
app.mount("/", StaticFiles(directory=WEB_DIR, html=True), name="web")
