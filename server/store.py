"""하루 이용 건수를 Firestore에 숫자로만 저장한다. (daily/2026-12-31 문서 하나에 항목별 합계)

악보, 파일 이름, IP는 저장하지 않는다. Cloud Run에서만 저장하고 내 컴퓨터에서는 아무것도 하지 않는다.
  uploads 변환 시작, done 변환 완료, failed 변환 실패, pages 변환한 쪽수, downloads PDF 다운로드
"""
import json
import logging
import os
import ssl
import time
import urllib.error
import urllib.request

import certifi

log = logging.getLogger("piano_solfege")

ON_CLOUD_RUN = bool(os.environ.get("K_SERVICE"))  # Cloud Run이 자동으로 넣어주는 값
KST = 9 * 3600
TIMEOUT = 5
METADATA = "http://metadata.google.internal/computeMetadata/v1/"
FIRESTORE = "https://firestore.googleapis.com/v1/"
ERRORS = (urllib.error.URLError, OSError, ValueError, KeyError, IndexError)

_ssl = ssl.create_default_context(cafile=certifi.where())  # 컨테이너에는 시스템 인증서가 없다


def today() -> str:
    """한국 시간 날짜"""
    return time.strftime("%Y-%m-%d", time.gmtime(time.time() + KST))


def _open(url, headers, data=None) -> bytes:
    req = urllib.request.Request(url, headers=headers, data=data)
    with urllib.request.urlopen(req, timeout=TIMEOUT, context=_ssl) as res:
        return res.read()


def add(day: str, **counts: int) -> dict[str, int]:
    """그날 문서의 숫자들을 올리고, 올린 뒤의 값을 돌려준다. 실패하면 ERRORS 중 하나를 낸다."""
    google = {"Metadata-Flavor": "Google"}
    token = json.loads(_open(METADATA + "instance/service-accounts/default/token", google))["access_token"]
    project = _open(METADATA + "project/project-id", google).decode()
    docs = f"projects/{project}/databases/(default)/documents"
    body = {"writes": [{"transform": {
        "document": f"{docs}/daily/{day}",
        "fieldTransforms": [{"fieldPath": k, "increment": {"integerValue": str(n)}} for k, n in counts.items()]}}]}
    out = json.loads(_open(f"{FIRESTORE}{docs}:commit",
                           {"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
                           json.dumps(body).encode()))
    values = out["writeResults"][0]["transformResults"]
    return {k: int(v["integerValue"]) for k, v in zip(counts, values)}


def record(**counts: int):
    """이용 건수를 기록한다. 기록하지 못해도 서비스는 계속한다."""
    if not ON_CLOUD_RUN:
        return
    try:
        add(today(), **counts)
    except ERRORS as e:
        log.warning("이용 건수를 저장하지 못함 %s (%s)", counts, getattr(e, "code", None) or type(e).__name__)
