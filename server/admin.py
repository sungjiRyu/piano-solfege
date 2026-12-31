"""관리자용 이용 통계 화면: /admin (아이디는 아무거나, 비밀번호는 환경변수 ADMIN_PASSWORD)

ADMIN_PASSWORD가 없으면 페이지가 없는 것처럼 404를 돌려준다.
"""
import logging
import os
import secrets
import threading
import time
from collections import deque
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.security import HTTPBasic, HTTPBasicCredentials
from starlette.concurrency import run_in_threadpool

from server import limits, stats, store

log = logging.getLogger("piano_solfege")
router = APIRouter(prefix="/admin")

PASSWORD = os.environ.get("ADMIN_PASSWORD", "").strip()
MAX_FAILS, FAIL_WINDOW = 10, 10 * 60   # 한 IP가 10분에 10번 틀리면 잠시 막는다
PRIVATE = {"Cache-Control": "no-store", "X-Robots-Tag": "noindex", "X-Frame-Options": "DENY"}

_basic = HTTPBasic(auto_error=False)
_fails: dict[str, deque] = {}
_lock = threading.Lock()


def require_admin(request: Request, cred: HTTPBasicCredentials | None = Depends(_basic)):
    if not PASSWORD:
        raise HTTPException(404)
    ask = HTTPException(401, "비밀번호가 필요해요.", headers={"WWW-Authenticate": 'Basic realm="admin", charset="UTF-8"'})
    if not cred:
        raise ask
    ip, now = limits.client_ip(request), time.time()
    with _lock:
        for k in [k for k, q in _fails.items() if now - q[-1] > FAIL_WINDOW]:
            del _fails[k]
        q = _fails.get(ip, deque())
        while q and now - q[0] > FAIL_WINDOW:
            q.popleft()
        if len(q) >= MAX_FAILS:
            raise HTTPException(429, "비밀번호를 여러 번 틀렸어요. 10분 뒤에 다시 시도해주세요.")
        if not secrets.compare_digest(cred.password.encode(), PASSWORD.encode()):
            q.append(now)
            _fails[ip] = q
            log.warning("관리자 페이지: 비밀번호 틀림")
            raise ask


@router.get("", dependencies=[Depends(require_admin)])
def page():
    return FileResponse(Path(__file__).with_name("admin.html"), headers=PRIVATE)


@router.get("/stats", dependencies=[Depends(require_admin)])
async def numbers(request: Request, days: int = 7):
    if days not in (1, 7, 30):
        raise HTTPException(422, "기간은 1, 7, 30일 중 하나예요.")
    try:
        data = await run_in_threadpool(store.read, store.recent_days(days))
    except store.ERRORS as e:
        log.warning("이용 통계를 읽지 못함 (%s)", getattr(e, "code", None) or type(e).__name__)
        raise HTTPException(502, "통계를 불러오지 못했어요. 잠시 후 다시 시도해주세요.")
    from server.app import jobs  # app.py가 이 파일을 불러오므로 여기서 부른다
    return JSONResponse({
        "days": [{"date": d, "counts": data[d]} for d in reversed(list(data))],
        "open_screens": stats.open_screens(),
        "converting": sum(j.status in ("queued", "processing") for j in list(jobs.values())),
        "daily_total": limits.DAILY_TOTAL,
    }, headers=PRIVATE)
