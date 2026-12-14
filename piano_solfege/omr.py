"""1단계: Audiveris로 악보를 인식하고, 결과(.omr)에서 필요한 정보를 읽는다."""
import os
import subprocess
import threading
import zipfile
import xml.etree.ElementTree as ET
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path

AUDIVERIS = os.environ.get("AUDIVERIS_PATH", "/Applications/Audiveris.app/Contents/MacOS/Audiveris")

# Audiveris는 페이지를 하나씩, 페이지마다 아래 20단계를 거치며 단계를 시작할 때 로그를 한 줄 남긴다.
# 단계마다 걸리는 시간이 크게 달라서 (BEAMS, HEADS가 절반 이상) 실제 시간 비중으로 진행률을 센다.
# 비중: 미뉴에트, test1, real1(5페이지) 로그에서 잰 평균 (합 1.0)
STEP_WEIGHTS = {
    "LOAD": 0.016, "BINARY": 0.026, "SCALE": 0.002, "GRID": 0.039, "HEADERS": 0.046,
    "STEM_SEEDS": 0.005, "BEAMS": 0.347, "LEDGERS": 0.011, "HEADS": 0.265, "STEMS": 0.025,
    "REDUCTION": 0.006, "CUE_BEAMS": 0.001, "TEXTS": 0.011, "MEASURES": 0.001, "CHORDS": 0.001,
    "CURVES": 0.083, "SYMBOLS": 0.019, "LINKS": 0.002, "RHYTHMS": 0.003, "PAGE": 0.092,
}
STEPS_PER_PAGE = len(STEP_WEIGHTS)
# 화면에 보여주는 단계: 이 단계부터 "음표 찾기" (그 전은 "오선 찾기")
NOTES_FROM = "STEM_SEEDS"
_ORDER = list(STEP_WEIGHTS)
# 단계를 시작했을 때 그 페이지에서 끝난 비중 (그 단계 앞까지의 합)
_DONE_BEFORE = {name: sum(STEP_WEIGHTS[n] for n in _ORDER[:i]) for i, name in enumerate(_ORDER)}

ALTER_VALUE = {"SHARP": 1, "FLAT": -1, "NATURAL": 0, "DOUBLE_SHARP": 2, "DOUBLE_FLAT": -2}

# 계이름과 겹치면 안 되는 악보 요소
OBSTACLE_TAGS = {"head", "stem", "beam", "beam-hook", "flag", "ledger", "rest",
                 "alter", "augmentation-dot", "dynamics", "fermata", "articulation"}


class OmrError(Exception):
    pass


class OmrTimeout(OmrError):
    pass


def run_audiveris(pdf_path, out_dir, pages, on_progress=None, timeout=None):
    """악보를 인식해서 .omr 파일 경로를 돌려준다.

    pages: 인식할 페이지 번호 목록(1부터). 악보가 아닌 페이지는 빼고 넘긴다.
    on_progress(진행률 0.0~1.0, 단계 "staff"|"notes", 지금 읽는 페이지 순서 0부터): 진행 알림
    timeout: 초. 넘으면 Audiveris를 멈추고 OmrTimeout
    """
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    # -export: 인식 후 MusicXML까지 내보낸다. 이 과정에서 .omr도 저장된다 (동작 확인된 옵션)
    # -sheets: 이 페이지들만 인식한다
    cmd = [AUDIVERIS, "-batch", "-export", "-output", str(out_dir),
           "-sheets", *map(str, pages), "--", str(pdf_path)]
    page_index = -1
    tail = []
    killed = threading.Event()
    with subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                          text=True, encoding="utf-8", errors="replace") as proc:

        def kill():
            killed.set()
            proc.kill()

        timer = threading.Timer(timeout, kill) if timeout else None
        if timer:
            timer.start()
        try:
            for line in proc.stdout:
                tail = (tail + [line.rstrip()])[-20:]
                if "StepMonitoring" in line:
                    step = line.split()[-1]
                    if step not in STEP_WEIGHTS:
                        continue
                    if step == _ORDER[0]:
                        page_index += 1
                    i = max(page_index, 0)
                    stage = "notes" if _ORDER.index(step) >= _ORDER.index(NOTES_FROM) else "staff"
                    if on_progress:
                        on_progress(min((i + _DONE_BEFORE[step]) / len(pages), 0.99), stage, i)
            proc.wait()
        finally:
            if timer:
                timer.cancel()

    # 예외 메시지 첫 줄은 사용자에게 보여주는 안내, 나머지는 로그용 상세 정보
    if killed.is_set():
        raise OmrTimeout(f"악보 인식이 {timeout:.0f}초 안에 끝나지 않아 멈췄습니다.")
    omr = out_dir / (Path(pdf_path).stem + ".omr")
    if proc.returncode != 0 or not omr.exists():
        raise OmrError("악보를 읽지 못했어요. 컴퓨터로 만든 깔끔한 피아노 악보 PDF로 다시 시도해주세요.\n"
                       f"Audiveris 종료 코드 {proc.returncode}\n" + "\n".join(tail))
    return omr


@dataclass
class Head:
    """음표 머리 하나. 좌표는 Audiveris가 인식에 쓴 이미지의 px."""
    id: str
    staff: str      # 페이지 안에서의 오선 id
    pitch: int      # 오선 위 칸 번호: 가운데 줄 = 0, 아래로 한 칸 갈 때마다 +1
    x: float
    y: float
    w: float
    h: float
    alter: int | None = None   # 음표에 직접 붙은 임시표 (없으면 None)
    chord: str | None = None   # 같은 화음(같은 기둥)에 속한 음표끼리 같은 값
    label: str = ""            # 2단계에서 채운다


@dataclass
class Sheet:
    """악보 한 페이지의 인식 결과."""
    width: float             # 인식에 쓴 이미지 크기 (px)
    height: float
    interline: float         # 오선 줄 간격 (px)
    systems: list            # [{"staves": [staff id, ...], "measures": [(left, right), ...]}]
    clefs: dict              # staff id -> [(x, "G"/"F"/"C")]
    keys: dict               # staff id -> [(x, fifths)]
    heads: list
    obstacles: list          # 계이름이 피해야 할 것들 [(x0, y0, x1, y1)]
    hands: dict = None       # staff id -> "right" / "left" (피아노: 위 오선 = 오른손, 아래 오선 = 왼손)


def _bounds(el):
    return {k: float(v) for k, v in el.find("bounds").attrib.items()}


def _read_sheet(xml_bytes):
    root = ET.fromstring(xml_bytes)
    pic = root.find("picture")
    interline = float(root.find("scale/interline").get("main"))

    systems = []
    hands = {}
    for system in root.iter("system"):
        staves = [s.get("id") for s in system.findall("part/staff")]
        measures = [(float(s.get("left")), float(s.get("right"))) for s in system.findall("stack")]
        systems.append({"staves": staves, "measures": measures})
        # 악기(part)마다 첫 오선 = 오른손, 나머지 = 왼손. 오선이 하나뿐인 악기는 오른손으로 본다
        for part in system.findall("part"):
            for i, s in enumerate(part.findall("staff")):
                hands[s.get("id")] = "right" if i == 0 else "left"

    clefs, keys = defaultdict(list), defaultdict(list)
    for c in root.iter("clef"):
        if c.get("shape"):  # 내용 없는 참조용 <clef>는 건너뜀
            clefs[c.get("staff")].append((_bounds(c)["x"], c.get("shape")[0]))
    for k in root.iter("key"):
        if k.get("fifths") is not None:
            keys[k.get("staff")].append((_bounds(k)["x"], int(k.get("fifths"))))
    for lst in (*clefs.values(), *keys.values()):
        lst.sort()

    alters = {a.get("id"): ALTER_VALUE[a.get("shape")]
              for a in root.iter("alter") if a.get("shape") in ALTER_VALUE}

    heads = {}
    for h in root.iter("head"):
        b = _bounds(h)
        heads[h.get("id")] = Head(h.get("id"), h.get("staff"), int(h.get("pitch")),
                                  b["x"], b["y"], b["w"], b["h"])

    chords = {c.get("id") for c in root.iter("head-chord") if c.get("id")}

    for rel in root.iter("relation"):
        src, dst = rel.get("source"), rel.get("target")
        # "이 임시표는 이 음표에 붙어 있다"
        if rel.find("alter-head") is not None and src in alters and dst in heads:
            heads[dst].alter = alters[src]
        # "이 음표는 이 화음에 속한다"
        if rel.find("containment") is not None and src in chords and dst in heads:
            heads[dst].chord = src

    obstacles = []
    for inters in root.iter("inters"):
        for el in inters:
            if el.tag in OBSTACLE_TAGS and el.find("bounds") is not None:
                b = _bounds(el)
                obstacles.append((b["x"], b["y"], b["x"] + b["w"], b["y"] + b["h"]))

    return Sheet(float(pic.get("width")), float(pic.get("height")), interline,
                 systems, clefs, keys, list(heads.values()), obstacles, hands)


def read_omr(omr_path, page_count):
    """.omr 파일에서 페이지별 인식 결과를 읽는다. 인식에 실패한 페이지는 None."""
    sheets = []
    with zipfile.ZipFile(omr_path) as z:
        names = set(z.namelist())
        for n in range(1, page_count + 1):
            name = f"sheet#{n}/sheet#{n}.xml"
            sheets.append(_read_sheet(z.read(name)) if name in names else None)
    return sheets
