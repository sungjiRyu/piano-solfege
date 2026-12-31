"""날짜별 이용 건수 저장. 누구인지 알 수 없는 숫자만 더한다. (Firestore의 daily/2026-12-31 문서)

악보, 파일 이름, IP는 저장하지 않는다. Cloud Run에서는 Firestore에, 내 컴퓨터에서는 메모리에만 둔다.
항목 이름은 "done"처럼 쓰거나, 종류별로 나눌 때 "font/주아"처럼 쓴다.
"""
import json
import logging
import os
import ssl
import threading
import time
import urllib.error
import urllib.request
from collections import Counter

import certifi

log = logging.getLogger("piano_solfege")

ON_CLOUD_RUN = bool(os.environ.get("K_SERVICE"))  # Cloud Run이 자동으로 넣어주는 값
KST = 9 * 3600
TIMEOUT = 5
METADATA = "http://metadata.google.internal/computeMetadata/v1/"
FIRESTORE = "https://firestore.googleapis.com/v1/"
ERRORS = (urllib.error.URLError, OSError, ValueError, KeyError, IndexError)

_ssl = ssl.create_default_context(cafile=certifi.where())  # 컨테이너에는 시스템 인증서가 없다
_lock = threading.Lock()
_local: dict[str, Counter] = {}       # 내 컴퓨터에서 쓰는 저장소
_auth = {"token": "", "project": "", "until": 0.0}


def now_kst() -> time.struct_time:
    return time.gmtime(time.time() + KST)


def today() -> str:
    """한국 시간 날짜"""
    return time.strftime("%Y-%m-%d", now_kst())


def recent_days(n: int) -> list[str]:
    """오늘부터 거꾸로 n일"""
    return [time.strftime("%Y-%m-%d", time.gmtime(time.time() + KST - 86400 * i)) for i in range(n)]


def _open(url, headers, data=None) -> bytes:
    req = urllib.request.Request(url, headers=headers, data=data)
    with urllib.request.urlopen(req, timeout=TIMEOUT, context=_ssl) as res:
        return res.read()


def _firestore(method: str, make_body):
    """Firestore를 부른다. make_body(문서 경로 앞부분)로 보낼 내용을 만든다."""
    with _lock:
        if time.time() > _auth["until"]:
            google = {"Metadata-Flavor": "Google"}
            t = json.loads(_open(METADATA + "instance/service-accounts/default/token", google))
            _auth["project"] = _open(METADATA + "project/project-id", google).decode()
            _auth["token"], _auth["until"] = t["access_token"], time.time() + t.get("expires_in", 0) - 60
        token, project = _auth["token"], _auth["project"]
    docs = f"projects/{project}/databases/(default)/documents"
    return json.loads(_open(f"{FIRESTORE}{docs}:{method}",
                            {"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
                            json.dumps(make_body(docs)).encode()))


def _path(key: str) -> str:
    """"font/주아" → `font`.`주아` (한글이나 숫자로 시작하는 이름은 역따옴표로 감싸야 한다)"""
    return ".".join("`" + p.replace("\\", "").replace("`", "") + "`" for p in key.split("/", 1))


def add(day: str, counts: dict[str, int]) -> dict[str, int]:
    """그날의 숫자들을 올리고, 올린 뒤의 값을 돌려준다. 실패하면 ERRORS 중 하나를 낸다."""
    if not ON_CLOUD_RUN:
        with _lock:
            c = _local.setdefault(day, Counter())
            c.update(counts)
            return {k: c[k] for k in counts}
    out = _firestore("commit", lambda docs: {"writes": [{"transform": {
        "document": f"{docs}/daily/{day}",
        "fieldTransforms": [{"fieldPath": _path(k), "increment": {"integerValue": str(n)}}
                            for k, n in counts.items()]}}]})
    values = out["writeResults"][0]["transformResults"]
    return {k: int(v["integerValue"]) for k, v in zip(counts, values)}


def record(counts: dict[str, int]):
    """이용 건수를 기록한다. 기록하지 못해도 서비스는 계속한다."""
    try:
        add(today(), counts)
    except ERRORS as e:
        log.warning("이용 건수를 저장하지 못함 (%s)", getattr(e, "code", None) or type(e).__name__)


def read(days: list[str]) -> dict[str, dict[str, int]]:
    """날짜별 숫자를 읽는다. 기록이 없는 날은 빈 값"""
    result = {d: {} for d in days}
    if not ON_CLOUD_RUN:
        with _lock:
            return {d: dict(_local.get(d, {})) for d in days}
    out = _firestore("batchGet", lambda docs: {"documents": [f"{docs}/daily/{d}" for d in days]})
    for item in out:
        doc = item.get("found")
        if not doc:
            continue
        flat = result[doc["name"].rsplit("/", 1)[1]]
        for k, v in doc.get("fields", {}).items():
            if "integerValue" in v:
                flat[k] = int(v["integerValue"])
            for name, n in v.get("mapValue", {}).get("fields", {}).items():
                flat[f"{k}/{name}"] = int(n["integerValue"])
    return result
