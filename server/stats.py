"""이용 통계: 방문을 종류별로 묶어서 센다. 쿠키를 쓰지 않고, 누구인지 구분하지 않는다.

화면이 열리면 /api/visit, 무료 악보를 받으면 /api/free-score를 한 번 부른다. 변환과 다운로드는 app.py가 센다.
"""
import re
import threading
import time
from urllib.parse import urlparse

from fastapi import APIRouter, Request, Response
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

from server import store
from server.limits import client_ip

router = APIRouter()

EVENTS_PER_IP = 200     # 한 사람(IP)이 하루에 셀 수 있는 횟수. 장난으로 숫자를 부풀리지 못하게
EVENTS_PER_DAY = 10000  # 전체 하루 횟수. Firestore 무료 한도(하루 쓰기 2만)를 넘지 않게
MAX_SOURCES = 40        # 하루에 새로 만들 수 있는 유입 경로 이름 수

SCREEN_TTL = 130        # 이 시간(초) 안에 신호를 보낸 화면을 '지금 열려 있음'으로 본다 (화면은 60초마다 보낸다)
MAX_SCREENS = 5000

REFERRERS = {"instagram.com": "인스타그램", "naver.com": "네이버", "google.com": "구글", "google.co.kr": "구글",
             "daum.net": "다음", "kakao.com": "카카오", "youtube.com": "유튜브", "facebook.com": "페이스북",
             "threads.net": "스레드", "threads.com": "스레드", "t.co": "X(트위터)", "x.com": "X(트위터)",
             "github.com": "GitHub", "bing.com": "빙", "tistory.com": "티스토리", "velog.io": "벨로그"}
# 앞에서부터 찾는다. 카카오톡이나 엣지도 "Chrome"이라고 적어 보내므로 순서가 중요하다
BROWSERS = [("KAKAOTALK", "카카오톡"), ("Instagram", "인스타그램"), ("NAVER(", "네이버 앱"), ("Whale", "웨일"),
            ("SamsungBrowser", "삼성 인터넷"), ("Edg", "엣지"), ("OPR", "오페라"), ("Firefox", "파이어폭스"),
            ("FxiOS", "파이어폭스"), ("CriOS", "크롬"), ("Chrome", "크롬"), ("Safari", "사파리")]
LANGUAGES = {"ko": "한국어", "en": "영어", "ja": "일본어", "zh": "중국어"}
BOT = re.compile(r"bot|crawl|spider|slurp|headless|preview|facebookexternalhit|curl|python", re.I)

_lock = threading.Lock()
_day = ""
_events: dict[str, int] = {}
_sources: set[str] = set()
_screens: dict[str, float] = {}   # 화면을 열 때마다 만드는 임시 번호 → 마지막 신호 시각. 저장하지 않는다


def _allow(ip: str) -> bool:
    global _day
    with _lock:
        if _day != store.today():
            _day = store.today()
            _events.clear()
            _sources.clear()
        if _events.get(ip, 0) >= EVENTS_PER_IP or sum(_events.values()) >= EVENTS_PER_DAY:
            return False
        _events[ip] = _events.get(ip, 0) + 1
        return True


def source_name(referrer: str, utm: str, own_host: str) -> str:
    """어디서 왔는지. 홍보 링크의 ?utm_source= 가 있으면 그것을 먼저 쓴다."""
    utm = utm.strip().lower()
    if re.fullmatch(r"[a-z0-9가-힣_.-]{1,30}", utm):
        name = f"링크: {utm}"
        with _lock:  # 아무 이름이나 끝없이 만들지 못하게
            if name in _sources or len(_sources) < MAX_SOURCES:
                _sources.add(name)
                return name
        return "기타"
    host = (urlparse(referrer).hostname or "") if referrer.startswith(("http://", "https://")) else ""
    if not host or host == own_host:
        return "직접 접속"
    for domain, name in REFERRERS.items():
        if host == domain or host.endswith("." + domain):
            return name
    return "기타"


def device_name(ua: str) -> str:
    if "iPad" in ua or "Tablet" in ua or ("Android" in ua and "Mobile" not in ua):
        return "태블릿"
    return "휴대폰" if "Mobi" in ua else "PC"


def browser_name(ua: str) -> str:
    return next((name for key, name in BROWSERS if key in ua), "기타")


class Visit(BaseModel):
    referrer: str = Field("", max_length=2000)
    utm: str = Field("", max_length=200)


class Ping(BaseModel):
    id: str = Field(pattern=r"^[0-9a-f-]{8,40}$")


def open_screens() -> int:
    """지금 열려 있는 화면 수. 오래된 것은 지운다."""
    with _lock:
        old = time.time() - SCREEN_TTL
        for k in [k for k, t in _screens.items() if t < old]:
            del _screens[k]
        return len(_screens)


class FreeScore(BaseModel):
    file: str = Field(pattern=r"^[a-z0-9-]{1,60}$")


@router.post("/api/visit", status_code=204)
async def visit(v: Visit, request: Request):
    ua = request.headers.get("user-agent", "")
    if ua and not BOT.search(ua) and _allow(client_ip(request)):
        lang = request.headers.get("accept-language", "")[:2].lower()
        await run_in_threadpool(store.record, {
            "visits": 1,
            "source/" + source_name(v.referrer, v.utm, request.url.hostname or ""): 1,
            "device/" + device_name(ua): 1,
            "browser/" + browser_name(ua): 1,
            "language/" + LANGUAGES.get(lang, "기타"): 1,
        })
    return Response(status_code=204)


@router.post("/api/ping", status_code=204)
def ping(p: Ping):
    """화면이 열려 있다는 신호"""
    if p.id in _screens or open_screens() < MAX_SCREENS:
        with _lock:
            _screens[p.id] = time.time()
    return Response(status_code=204)


@router.post("/api/free-score", status_code=204)
async def free_score(f: FreeScore, request: Request):
    from server.app import WEB_DIR
    if (WEB_DIR / "scores" / f"{f.file}.pdf").is_file() and _allow(client_ip(request)):
        await run_in_threadpool(store.record, {"free_scores": 1, f"free_score/{f.file}": 1})
    return Response(status_code=204)
