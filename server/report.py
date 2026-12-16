"""오류 신고: 화면의 신고 창에서 받은 글을 운영자의 디스코드 채널로 넘긴다 (웹훅).

- 서버는 신고 내용을 저장하지 않는다. 받은 즉시 디스코드로 보내고 잊는다. 로그에도 내용은 남기지 않는다
- 웹훅 주소는 비밀번호처럼 다룬다. 이 주소를 알면 누구나 채널에 글을 쓸 수 있다
  → 코드와 저장소에 넣지 않고 환경변수 DISCORD_WEBHOOK_URL 또는 프로젝트 폴더의 .env 파일(저장소에 안 올라감)에 둔다
- 스팸 막기: IP마다 10분에 3번, 서버 전체 1시간에 30번까지. 로봇만 채우는 숨은 칸(website)이 차 있으면 조용히 버린다
- 신고 글에 @everyone 같은 멘션이 있어도 알림이 가지 않게 막는다 (allowed_mentions)
"""
import json
import logging
import os
import ssl
import threading
import time
import urllib.error
import urllib.request
from collections import deque
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

ROOT = Path(__file__).resolve().parent.parent
log = logging.getLogger("piano_solfege")
router = APIRouter()

PER_IP = (3, 10 * 60)        # IP 하나당 (횟수, 초)
GLOBAL = (30, 60 * 60)       # 서버 전체 (횟수, 초). 여러 IP로 몰려와도 채널이 도배되지 않게
SEND_TIMEOUT = 10            # 디스코드 응답을 기다리는 최대 시간 (초)
WEBHOOK_PREFIXES = ("https://discord.com/api/webhooks/", "https://discordapp.com/api/webhooks/")


def _load_dotenv():
    """프로젝트 폴더의 .env에서 KEY=VALUE를 읽는다. 이미 환경변수로 정한 값은 덮어쓰지 않는다."""
    path = ROOT / ".env"
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip("\"'"))


def webhook_url():
    url = os.environ.get("DISCORD_WEBHOOK_URL", "").strip()
    return url if url.startswith(WEBHOOK_PREFIXES) else ""


def _ssl_context():
    # python.org판 파이썬(맥)은 운영체제 인증서를 쓰지 않아서 HTTPS가 실패한다 → certifi 인증서 묶음을 쓴다
    try:
        import certifi
        return ssl.create_default_context(cafile=certifi.where())
    except ImportError:
        return ssl.create_default_context()


_load_dotenv()
_ssl = _ssl_context()
_hits: dict[str, deque] = {}
_all_hits: deque = deque()
_hits_lock = threading.Lock()


def _allow(ip: str) -> bool:
    """보낼 수 있으면 True (그리고 이번 신고를 센다)."""
    now = time.time()
    with _hits_lock:
        q = _hits.setdefault(ip, deque())
        for d, (_, window) in ((q, PER_IP), (_all_hits, GLOBAL)):
            while d and now - d[0] > window:
                d.popleft()
        # 오래 조용한 IP는 지워서 메모리가 쌓이지 않게
        for k in [k for k, d in _hits.items() if not d and k != ip]:
            del _hits[k]
        if len(q) >= PER_IP[0] or len(_all_hits) >= GLOBAL[0]:
            return False
        q.append(now)
        _all_hits.append(now)
        return True


class Report(BaseModel):
    message: str = Field(min_length=1, max_length=1000)   # 어떤 일이 있었는지
    contact: str = Field("", max_length=100)               # 답장 받을 연락처 (선택)
    error: str = Field("", max_length=300)                 # 화면에 마지막으로 뜬 오류 문구
    screen: str = Field("", max_length=20)                 # 업로드 / 변환 중 / 결과
    browser: str = Field("", max_length=300)               # 브라우저 정보 (User-Agent)
    website: str = Field("", max_length=200)               # 숨은 칸. 사람은 보지 못하고 로봇만 채운다


def _payload(r: Report) -> dict:
    fields = [{"name": "화면", "value": r.screen or "-", "inline": True},
              {"name": "답장 연락처", "value": r.contact or "(없음)", "inline": True}]
    if r.error:
        fields.append({"name": "화면에 뜬 오류", "value": r.error})
    fields.append({"name": "브라우저", "value": r.browser or "-"})
    return {
        "username": "계이름 악보 오류 신고",
        "allowed_mentions": {"parse": []},
        "embeds": [{
            "title": "새 오류 신고",
            "description": r.message,
            "color": 0x6B5CFF,
            "fields": fields,
            "timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        }],
    }


def _send(url: str, payload: dict):
    req = urllib.request.Request(url, data=json.dumps(payload).encode(), method="POST", headers={
        "Content-Type": "application/json",
        "User-Agent": "piano-solfege-report/1.0",
    })
    with urllib.request.urlopen(req, timeout=SEND_TIMEOUT, context=_ssl) as res:
        return res.status


@router.post("/api/report")
async def report(r: Report, request: Request):
    if r.website:  # 로봇: 성공한 척하고 버린다
        log.info("오류 신고: 숨은 칸이 채워져서 버림")
        return {"ok": True}
    if not r.message.strip():
        raise HTTPException(422, "어떤 일이 있었는지 적어주세요.")
    url = webhook_url()
    if not url:
        log.warning("오류 신고를 받았지만 DISCORD_WEBHOOK_URL이 없어서 보내지 못함")
        raise HTTPException(503, "지금은 신고를 받을 수 없어요. 잠시 후 다시 시도해주세요.")
    ip = request.client.host if request.client else "?"
    if not _allow(ip):
        raise HTTPException(429, "신고가 너무 많이 들어왔어요. 잠시 후 다시 보내주세요.")
    try:
        await run_in_threadpool(_send, url, _payload(r))
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        status = getattr(e, "code", None)
        log.warning("오류 신고를 디스코드로 보내지 못함 (%s)", status or type(e).__name__)
        raise HTTPException(502, "신고를 보내지 못했어요. 잠시 후 다시 시도해주세요.")
    log.info("오류 신고를 디스코드로 보냄 (%d자, 연락처 %s)", len(r.message), "있음" if r.contact else "없음")
    return {"ok": True}
