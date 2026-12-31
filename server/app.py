"""웹 서버: 업로드 → 악보 검사 → 악보 인식(대기열) → 결과를 브라우저로 보내고 바로 삭제 → PDF 만들기.

서버는 변환이 끝나면 업로드한 악보를 아무것도 보관하지 않는다.
- 업로드 파일은 Audiveris가 읽는 동안에만 디스크에 있고, 끝나는 즉시 지운다
- 결과(페이지 이미지, 크기별 계이름 위치)는 브라우저가 한 번 받아가면 메모리에서도 지운다
- PDF 다운로드는 브라우저가 원본을 다시 보내면 그 요청 안에서 만들어 돌려주고 바로 버린다

실행: .venv/bin/uvicorn server.app:app --port 8000   (프로젝트 폴더에서)
로그: 실행한 터미널 창 + logs/server.log
"""
import asyncio
import base64
import gzip
import json
import logging
import math
import os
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
from fastapi import BackgroundTasks, FastAPI, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from starlette.concurrency import run_in_threadpool

from piano_solfege.layer import looks_labeled, strip_labels
from piano_solfege.layout import layout_document
from piano_solfege.omr import OmrError, OmrTimeout, read_omr, run_audiveris
from piano_solfege.precheck import music_pages
from piano_solfege.render import render_pdf
from piano_solfege.solfege import assign_labels
from piano_solfege.styles import COLORS, FONTS, HANDS, SIZE_MAX, SIZE_MIN, Style
from server import store
from server.admin import router as admin_router
from server.limits import client_ip, count_upload
from server.report import router as report_router
from server.stats import router as stats_router

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data" / "jobs"
WEB_DIR = ROOT / "web"
FONT_DIR = ROOT / "fonts"

MAX_BYTES = 20 * 1024 * 1024   # 업로드 최대 20MB
MAX_PAGES = 10                 # 최대 10페이지
MAX_CONCURRENT = int(os.environ.get("MAX_CONCURRENT", 2))  # 동시에 악보 인식하는 개수 (서버 부담의 대부분)
PREVIEW_DPI = 200              # 미리보기 페이지 이미지 해상도 (200% 확대에서도 흐리지 않게)
SIZE_STEP = 0.1                # 크기 막대의 한 칸. 이 칸마다 계이름 위치를 미리 계산해서 브라우저로 보낸다
RESULT_TTL = 120               # 변환이 끝났는데 브라우저가 결과를 안 받아가면 이 시간(초) 뒤에 메모리에서 버린다
ERROR_TTL = 300                # 실패한 작업의 안내 문구를 보관하는 시간 (초)
JPEG_OVER = 1024 * 1024         # 페이지 이미지(PNG)가 이보다 크면 스캔 악보로 보고 JPEG로 줄인다
HOLD_SECONDS = 10              # 변환 중 연결을 유지하려고 빈칸을 하나씩 보내는 간격 (초)
SWEEP_SECONDS = 15             # 오래된 작업을 치우는 간격 (초)
MAX_LAYOUT_BYTES = 8 * 1024 * 1024  # 다운로드 때 받는 계이름 위치 데이터 최대 크기
MAX_LABELS = 20000             # 문서 하나의 계이름 최대 개수 (다운로드 때 받은 데이터 검사)
NO_STORE = {"Cache-Control": "no-store"}  # 사용자의 악보 데이터는 브라우저나 중간 서버가 보관하지 않게 한다
# 악보 인식 시간 제한: 기본 60초 + 페이지당 30초 (보통은 페이지당 6~10초)
OMR_TIMEOUT_BASE, OMR_TIMEOUT_PER_PAGE = 60, 30

# ---------------------------------------------------------------------------
# 예상 시간: 인식 시간은 오선 수에 거의 비례한다 (미뉴에트 오선 12개 7.7초, 엘리제 37개 22.1초)
# 실제로 걸린 시간으로 "오선 하나당 초"를 조금씩 고쳐서 서버 컴퓨터에 맞춘다 (data/timing.json)
# ---------------------------------------------------------------------------
ETA_BASE = 1.0          # Audiveris 시작 등 고정 시간 (초)
ETA_PER_STAFF = 0.57    # 오선 하나당 초 (처음 값)
ETA_LEARN = 0.3         # 새 측정값을 얼마나 반영할지
ETA_AFTER = 1.0         # 인식 뒤 크기별 계이름 위치 계산과 결과 만들기 (초)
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


_stop_sweeper = threading.Event()


@asynccontextmanager
async def lifespan(app):
    # 서버가 갑자기 꺼졌을 때 남은 업로드 파일이 있으면 시작하면서 지운다
    shutil.rmtree(DATA_DIR, ignore_errors=True)
    _stop_sweeper.clear()
    threading.Thread(target=sweeper, name="sweeper", daemon=True).start()
    yield
    _stop_sweeper.set()
    executor.shutdown(wait=False, cancel_futures=True)
    shutil.rmtree(DATA_DIR, ignore_errors=True)


app = FastAPI(title="계이름 악보", lifespan=lifespan)


@dataclass
class Job:
    id: str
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
    finished: float = 0.0       # 끝난(done/error) 시각. 이 뒤로 TTL이 지나면 메모리에서도 버린다
    skipped: list = field(default_factory=list)  # 계이름을 달지 못한 페이지 번호 (악보가 아니거나 인식 실패)
    reuploaded: bool = False    # 우리가 계이름을 달았던 PDF를 다시 올렸는지 (기존 계이름은 지우고 시작)
    prev_style: dict | None = None  # 그 PDF를 만들 때 고른 스타일
    result_gz: bytes | None = None  # 브라우저로 보낼 결과(압축한 JSON). 한 번 받아가면 지운다

    @property
    def dir(self):
        return DATA_DIR / self.id

    @property
    def short(self):
        """로그용 짧은 작업 번호"""
        return self.id[:8]


jobs: dict[str, Job] = {}
jobs_lock = threading.Lock()


def size_steps():
    """크기 막대가 멈출 수 있는 값들 (예: 0.6, 0.7, ..., 2.0)"""
    n = round((SIZE_MAX - SIZE_MIN) / SIZE_STEP)
    return [round(SIZE_MIN + i * SIZE_STEP, 1) for i in range(n + 1)]


def wipe(job: Job):
    """이 작업의 업로드 파일, 인식 결과, 페이지 이미지를 디스크에서 지운다. 여러 번 불러도 안전하다."""
    if job.dir.exists():
        shutil.rmtree(job.dir, ignore_errors=True)
        log.info("[%s] 서버의 업로드 파일 삭제", job.short)


def drop_job(job_id: str):
    """결과를 브라우저로 보낸 뒤 메모리에서도 지운다."""
    with jobs_lock:
        job = jobs.pop(job_id, None)
    if job:
        job.result_gz = None
        log.info("[%s] 결과 전달 완료 → 메모리에서 삭제", job.short)


def purge():
    """끝났는데 아무도 가져가지 않은 작업을 메모리에서 버린다."""
    now = time.time()
    with jobs_lock:
        old = [j for j in jobs.values()
               if j.finished and now - j.finished > (RESULT_TTL if j.status == "done" else ERROR_TTL)]
        for j in old:
            del jobs[j.id]
    for j in old:
        j.result_gz = None
        log.info("[%s] %s초 안에 가져가지 않아 메모리에서 삭제 (%s)", j.short,
                 RESULT_TTL if j.status == "done" else ERROR_TTL, j.status)


def sweeper():
    while not _stop_sweeper.wait(SWEEP_SECONDS):
        try:
            purge()
        except Exception:
            log.exception("오래된 작업 정리 실패")


# ---------------------------------------------------------------------------
# 작업 처리 (대기열의 일꾼 스레드에서 실행)
# ---------------------------------------------------------------------------

def image_uri(png: bytes) -> str:
    """페이지 이미지를 화면에 바로 넣을 수 있는 글자로 바꾼다.

    컴퓨터 악보는 PNG가 작고 선명하다. 스캔 악보는 사진이라 PNG가 쪽당 몇 MB여서 JPEG로 줄인다.
    (Cloud Run은 응답 하나가 32MB를 넘으면 보내지 못한다)
    """
    kind, data = "png", png
    if len(png) > JPEG_OVER:
        jpg = pymupdf.Pixmap(png).tobytes("jpeg", jpg_quality=80)
        if len(jpg) < len(png):
            kind, data = "jpeg", jpg
    return f"data:image/{kind};base64," + base64.b64encode(data).decode()


def build_result(job: Job, sheets):
    """브라우저로 보낼 결과를 만든다: 페이지 이미지 + 크기별 계이름 위치.

    브라우저가 이 결과만으로 페이지 넘기기, 확대, 글꼴/색/손/크기 바꾸기를 모두 한다.
    파이썬 객체로 두면 메모리를 많이 쓰므로 바로 JSON으로 만들어 압축해서 보관한다.
    """
    layouts = {f"{z:.1f}": layout_document(sheets, job.page_sizes, z) for z in size_steps()}
    pages = []
    for i in range(job.pages):
        pages.append({"image": image_uri((job.dir / f"page-{i + 1}.png").read_bytes())})
    raw = json.dumps({
        "pages": pages, "layouts": layouts, "skipped": job.skipped,
        "reuploaded": job.reuploaded, "prev_style": job.prev_style,
    }, ensure_ascii=False, separators=(",", ":")).encode()
    base = layouts[f"{Style.size:.1f}"]
    labels = [l for p in base["pages"] for l in p["labels"]]
    stats = {"labels": len(labels), "collisions": sum(l["collision"] for l in labels), "raw": len(raw)}
    return gzip.compress(raw, 6), stats


def is_scan(pdf, page_no: int) -> bool:
    """쪽의 80% 이상을 사진 한 장이 덮으면 스캔 악보로 본다 (이용 통계용)"""
    try:
        with pymupdf.open(pdf) as doc:
            page = doc[page_no - 1]
            return any(abs(pymupdf.Rect(i["bbox"]) & page.rect) > 0.8 * abs(page.rect) for i in page.get_image_info())
    except Exception:  # 통계 때문에 변환이 실패하면 안 된다
        return False


def process(job: Job):
    job.status = "processing"
    job.stage = "check"
    started = time.time()
    stat = {"failed": 1, "fail/기타": 1}  # 이용 통계에 더할 숫자. 성공하면 바꾼다
    log.info("[%s] 처리 시작 (대기 %.1f초)", job.short, started - job.created)
    try:
        pdf = job.dir / "original.pdf"

        # 진행 화면에서 지금 읽는 페이지를 보여주기 위한 페이지 이미지 (계이름 없는 원본)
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
        kind = "스캔 악보" if is_scan(pdf, pages[0]) else "컴퓨터 악보"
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
        job.skipped = [i + 1 for i, s in enumerate(sheets) if not (s and s.heads)]
        result, stats = build_result(job, sheets)

        log.info("[%s] 완료 %.1f초: 음표 %d개, 계이름 %d곳 (겹침 의심 %d곳), 건너뛴 페이지 %s, 결과 %dKB(압축 전 %dKB)",
                 job.short, time.time() - started, sum(len(s.heads) for s in sheets if s),
                 stats["labels"], stats["collisions"], job.skipped or "없음", len(result) // 1024, stats["raw"] // 1024)
        # 결과를 메모리에 만들었으니 디스크의 업로드 파일은 바로 지운다 (상태를 '완료'로 바꾸기 전에)
        wipe(job)
        job.result_gz = result
        job.finished = time.time()
        stat = {"done": 1, "pages": len(pages), "seconds": round(time.time() - started), f"kind/{kind}": 1}
        job.progress, job.stage, job.status = 1.0, "done", "done"
    except OmrTimeout as e:
        log.warning("[%s] 시간 초과: %s", job.short, e)
        job.status, job.error = "error", TOO_SLOW
        stat = {"failed": 1, "fail/시간 초과": 1}
    except OmrError as e:
        first, _, detail = str(e).partition("\n")
        log.warning("[%s] 실패: %s%s", job.short, first, f"\n{detail}" if detail else "")
        job.status, job.error = "error", first
        stat = {"failed": 1, "fail/악보를 못 찾음" if first == NOT_MUSIC else "fail/인식 실패": 1}
    except Exception as e:  # 예상하지 못한 오류도 사용자에게 알린다
        log.exception("[%s] 예상하지 못한 오류", job.short)
        job.status, job.error = "error", f"처리 중 오류가 났어요: {e}"
    finally:
        wipe(job)  # 성공이든 실패든 디스크에 남기지 않는다
        if job.status == "error":
            job.finished = time.time()
        store.record(stat)


def find_job(job_id: str) -> Job:
    job = jobs.get(job_id)
    if not job:
        raise HTTPException(404, "작업을 찾을 수 없어요. 악보를 다시 올려주세요.")
    return job


def require_done(job: Job):
    if job.status != "done":
        raise HTTPException(409, "아직 변환이 끝나지 않았어요.")


async def read_pdf_upload(file: UploadFile):
    """올라온 PDF를 검사해서 (바이트, 페이지 크기 목록)을 돌려준다. 업로드와 다운로드가 같이 쓴다."""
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
    return data, page_sizes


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
async def create_job(file: UploadFile, request: Request):
    data, page_sizes = await read_pdf_upload(file)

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
            log.info("계이름 악보로 보여서 거절 (레이어 없음, 계이름 %d곳)", n)
            raise HTTPException(422, ALREADY_LABELED)
    await run_in_threadpool(count_upload, client_ip(request))  # 거절한 파일은 세지 않는다

    job = Job(id=uuid.uuid4().hex, pages=len(page_sizes), page_sizes=page_sizes,
              reuploaded=layer_info["found"], prev_style=layer_info["style"])
    job.dir.mkdir(parents=True)
    (job.dir / "original.pdf").write_bytes(data)
    with jobs_lock:
        jobs[job.id] = job
    log.info("[%s] 업로드: %d페이지, %.1fMB (변환이 끝나면 바로 삭제)", job.short, job.pages, len(data) / 1024 / 1024)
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
    return Response(json.dumps({
        "id": job.id, "status": job.status, "progress": round(job.progress, 3),
        "stage": job.stage, "page_index": job.page_index, "music_pages": job.music_pages,
        "eta": remaining_seconds(job), "ahead": ahead, "pages": job.pages, "error": job.error,
    }), media_type="application/json", headers=NO_STORE)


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


@app.get("/api/jobs/{job_id}/hold")
async def hold(job_id: str):
    """변환이 끝날 때까지 끊지 않는 연결. 내용은 의미 없는 빈칸이다.

    Cloud Run은 처리 중인 요청이 있을 때만 CPU를 준다. 변환은 업로드 응답을 보낸 뒤에 돌기 때문에,
    화면이 이 연결을 열어두지 않으면 변환이 멈추다시피 느려진다. 항상 켜진 서버에서는 없어도 된다.
    """
    job = find_job(job_id)

    async def body():
        while job.status in ("queued", "processing"):
            yield b" "
            for _ in range(HOLD_SECONDS):
                if job.status not in ("queued", "processing"):
                    break
                await asyncio.sleep(1)

    return StreamingResponse(body(), media_type="text/plain", headers=NO_STORE)


@app.get("/api/jobs/{job_id}/pages/{n}")
def page_image(job_id: str, n: int):
    """변환하는 동안 진행 화면에 보여주는 원본 페이지. 변환이 끝나면 파일이 지워져서 더는 없다."""
    job = find_job(job_id)
    path = job.dir / f"page-{n}.png"
    if not 1 <= n <= job.pages or not path.exists():
        raise HTTPException(404, "페이지가 없어요.")
    return FileResponse(path, media_type="image/png", headers=NO_STORE)


@app.get("/api/jobs/{job_id}/result")
def job_result(job_id: str, background: BackgroundTasks):
    """변환 결과를 한 번만 내려준다. 보낸 뒤에는 서버 메모리에서도 지운다."""
    job = find_job(job_id)
    require_done(job)
    body = job.result_gz
    if body is None:
        raise HTTPException(410, "결과를 이미 가져갔어요. 악보를 다시 올려주세요.")
    log.info("[%s] 결과 전달: %dKB", job.short, len(body) // 1024)
    background.add_task(drop_job, job.id)
    return Response(body, media_type="application/json", headers={"Content-Encoding": "gzip", **NO_STORE})


LABEL_TEXT = re.compile(r"^[도레미파솔라시](##|#|♭♭|♭)?$")  # solfege.py가 만드는 계이름 모양


def _number(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def check_layout(layout, page_sizes):
    """다운로드 때 브라우저가 보낸 계이름 위치 데이터를 검사한다 (사용자가 보낸 값이라 믿지 않는다)."""
    def bad():
        raise HTTPException(400, "계이름 위치 데이터가 올바르지 않아요. 악보를 다시 올려주세요.")

    if not isinstance(layout, dict) or not isinstance(layout.get("pages"), list):
        bad()
    if len(layout["pages"]) != len(page_sizes) or not _number(layout.get("size")):
        bad()
    total = 0
    for page, (w, h) in zip(layout["pages"], page_sizes):
        labels = page.get("labels") if isinstance(page, dict) else None
        if not isinstance(labels, list):
            bad()
        total += len(labels)
        if total > MAX_LABELS:
            bad()
        for l in labels:
            if not isinstance(l, dict):
                bad()
            lines = l.get("lines")
            if not (isinstance(lines, list) and 1 <= len(lines) <= 8
                    and all(isinstance(t, str) and LABEL_TEXT.match(t) for t in lines)):
                bad()
            x, y, fs = l.get("x"), l.get("y"), l.get("font_size")
            if not (_number(x) and _number(y) and _number(fs)):
                bad()
            if not (-100 <= x <= w + 100 and -100 <= y <= h + 100 and 1 <= fs <= 100):
                bad()
            if l.get("hand", "right") not in ("right", "left"):
                bad()


@app.post("/api/render")
async def render(file: UploadFile, layout: UploadFile, font: str = Form(Style.font),
                 color: str = Form(Style.color), hands: str = Form(Style.hands)):
    """PDF를 만들어 돌려준다. 서버에 저장된 게 없으므로 브라우저가 원본 PDF와 계이름 위치를 다시 보낸다.

    받은 파일은 이 요청 안에서만 메모리에 있고, 응답을 보내면 버려진다 (디스크에 쓰지 않는다).
    """
    data, page_sizes = await read_pdf_upload(file)
    raw = await layout.read(MAX_LAYOUT_BYTES + 1)
    if len(raw) > MAX_LAYOUT_BYTES:
        raise HTTPException(413, "계이름 위치 데이터가 너무 커요.")
    try:
        lay = json.loads(raw)
    except ValueError:
        raise HTTPException(400, "계이름 위치 데이터를 읽을 수 없어요.")
    check_layout(lay, page_sizes)
    try:
        style = Style(font, color, float(lay["size"]), hands).validate()
    except ValueError as e:
        raise HTTPException(400, str(e))

    def make():
        clean, _ = strip_labels(data)  # 다시 올렸던 악보면 이전 계이름은 지우고 새로 단다
        return render_pdf(clean, lay, style)

    pdf = await run_in_threadpool(make)
    log.info("PDF 만들기: %s / %s / 크기 %.1f / %s (%dKB, 저장하지 않음)", style.font, style.color, style.size,
             HANDS[style.hands], len(pdf) // 1024)
    # 응답을 보낸 뒤에는 Cloud Run이 CPU를 거의 주지 않으므로 보내기 전에 센다
    await run_in_threadpool(store.record, {
        "downloads": 1, f"font/{style.font}": 1, f"hands/{HANDS[style.hands]}": 1,
        f"color/{style.color if style.color in COLORS else '직접 고른 색'}": 1})
    # 맥에서 올린 한글 파일 이름은 자모가 풀린 형태(NFD)일 수 있어서 합친 형태(NFC)로 맞춘다
    stem = unicodedata.normalize("NFC", Path(file.filename or "악보.pdf").stem)
    if stem.endswith("_계이름"):  # 다시 올린 파일이면 '_계이름_계이름'이 되지 않게
        stem = stem[: -len("_계이름")]
    name = f"{stem}_계이름.pdf"
    return Response(pdf, media_type="application/pdf", headers={
        "Content-Disposition": f"attachment; filename=\"solfege.pdf\"; filename*=UTF-8''{quote(name)}", **NO_STORE})


app.include_router(admin_router)   # 관리자용 통계 화면 (server/admin.py)
app.include_router(stats_router)   # 방문 통계 (server/stats.py)
app.include_router(report_router)  # 오류 신고 → 디스코드 (server/report.py)

# 폰트(미리보기 웹폰트)와 화면 파일. API 경로보다 뒤에 등록해야 API가 가려지지 않는다.
app.mount("/fonts", StaticFiles(directory=FONT_DIR), name="fonts")
app.mount("/", StaticFiles(directory=WEB_DIR, html=True), name="web")
