"""사용자 구분(IP)과 하루 업로드 횟수 제한.

- 한 사람(IP)당 횟수는 서버 메모리에만 센다. IP는 어디에도 저장하지 않는다. (서버가 꺼지면 0부터 다시 센다)
- 전체 횟수는 요금을 지키는 한도라서 서버가 꺼져도 남도록 Firestore에 날짜와 숫자만 저장한다.
- 하루는 한국 시간 자정에 바뀐다.

환경변수: DAILY_PER_IP, DAILY_TOTAL (0이면 제한 없음, 내 컴퓨터에서는 기본 0. Dockerfile에서 켠다)
"""
import ipaddress
import json
import logging
import os
import ssl
import threading
import time
import urllib.error
import urllib.request

import certifi
from fastapi import HTTPException, Request

log = logging.getLogger("piano_solfege")

DAILY_PER_IP = int(os.environ.get("DAILY_PER_IP", 0))
DAILY_TOTAL = int(os.environ.get("DAILY_TOTAL", 0))
ON_CLOUD_RUN = bool(os.environ.get("K_SERVICE"))  # Cloud Run이 자동으로 넣어주는 값

KST = 9 * 3600
TIMEOUT = 5
METADATA = "http://metadata.google.internal/computeMetadata/v1/"
FIRESTORE = "https://firestore.googleapis.com/v1/"

_ssl = ssl.create_default_context(cafile=certifi.where())  # 컨테이너에는 시스템 인증서가 없다
_lock = threading.Lock()
_day = ""
_per_ip: dict[str, int] = {}
_total = 0


def client_ip(request: Request) -> str:
    """요청한 사람의 IP.

    Cloud Run에서는 접속 상대가 항상 Google 중계 서버라서 X-Forwarded-For를 봐야 한다.
    앞쪽 값은 사용자가 지어낼 수 있고, 맨 끝 값만 Google이 붙인 것이라 믿을 수 있다.
    """
    ip = request.client.host if request.client else "?"
    if ON_CLOUD_RUN:
        # 헤더를 여러 줄로 나눠 보낼 수도 있어서 모두 이어 붙인 다음 맨 끝을 본다
        ip = ",".join(request.headers.getlist("x-forwarded-for")).split(",")[-1].strip() or ip
    try:
        addr = ipaddress.ip_address(ip)
    except ValueError:
        return ip
    # IPv6는 한 집이 주소를 아주 많이 갖고 있어서 앞 64비트(한 집)를 한 사람으로 본다
    return str(ipaddress.ip_network((addr, 64), strict=False)) if addr.version == 6 else ip


def _today() -> str:
    return time.strftime("%Y-%m-%d", time.gmtime(time.time() + KST))


def _get_json(url, headers, data=None):
    req = urllib.request.Request(url, headers=headers, data=data)
    with urllib.request.urlopen(req, timeout=TIMEOUT, context=_ssl) as res:
        return json.load(res)


def _add_stored_total(day: str) -> int:
    """Firestore의 오늘 횟수를 1 올리고, 올린 뒤의 값을 돌려준다."""
    google = {"Metadata-Flavor": "Google"}
    token = _get_json(METADATA + "instance/service-accounts/default/token", google)["access_token"]
    req = urllib.request.Request(METADATA + "project/project-id", headers=google)
    with urllib.request.urlopen(req, timeout=TIMEOUT, context=_ssl) as res:
        project = res.read().decode()
    docs = f"projects/{project}/databases/(default)/documents"
    body = {"writes": [{"transform": {
        "document": f"{docs}/daily/{day}",
        "fieldTransforms": [{"fieldPath": "uploads", "increment": {"integerValue": "1"}}]}}]}
    out = _get_json(f"{FIRESTORE}{docs}:commit",
                    {"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
                    json.dumps(body).encode())
    return int(out["writeResults"][0]["transformResults"][0]["integerValue"])


def count_upload(ip: str):
    """업로드 한 번을 센다. 한도를 넘으면 429 오류를 낸다. (Firestore를 기다리므로 스레드에서 부른다)"""
    global _day, _total
    with _lock:
        day = _today()
        if day != _day:
            _day, _total = day, 0
            _per_ip.clear()
        if DAILY_PER_IP and _per_ip.get(ip, 0) >= DAILY_PER_IP:
            log.info("업로드 제한: 한 사람 하루 %d곡을 넘음", DAILY_PER_IP)
            raise HTTPException(429, f"하루에 {DAILY_PER_IP}곡까지 변환할 수 있어요. 내일 다시 이용해주세요.")
        if DAILY_TOTAL and _total < DAILY_TOTAL:
            _total += 1
            if ON_CLOUD_RUN:
                try:
                    _total = max(_total, _add_stored_total(day))
                except (urllib.error.URLError, OSError, ValueError, KeyError, IndexError) as e:
                    # 저장소가 잠깐 안 되더라도 서비스는 계속한다. 이 서버가 센 횟수로 제한한다
                    log.warning("오늘 전체 횟수를 저장하지 못함 (%s) → 메모리 값 %d로 제한",
                                getattr(e, "code", None) or type(e).__name__, _total)
            over = _total > DAILY_TOTAL
        else:
            over = bool(DAILY_TOTAL)
        if over:
            log.warning("업로드 제한: 오늘 전체 %d곡을 넘음", DAILY_TOTAL)
            raise HTTPException(429, "오늘은 준비한 변환 횟수를 모두 썼어요. 내일 다시 이용해주세요.")
        _per_ip[ip] = _per_ip.get(ip, 0) + 1
