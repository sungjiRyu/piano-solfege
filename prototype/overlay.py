"""방식 A 기술 검증용 프로토타입 (v2).

Audiveris 결과(.omr)에서 음표 좌표와 높이를 읽고,
원본 PDF의 음표 아래에 한글 계이름(고정 도)을 써넣는다.

v2에서 추가된 것
- 조표 (줄 중간에 조가 바뀌는 경우 포함)
- 임시표(#, ♭, ♮)가 같은 마디 끝까지 유지되는 규칙
- 여러 페이지, 음자리표와 조표 상태를 다음 줄/페이지로 이어받기

아직 처리하지 않은 것
- 붙임줄로 마디를 넘어가는 음의 임시표
- 계이름 배치 개선 (겹침)

사용법: python overlay.py <원본.pdf> <audiveris결과.omr> <출력.pdf>
          [--font 폰트이름] [--color 색이름 또는 #rrggbb] [--size 배율]
"""
import argparse
import zipfile
import xml.etree.ElementTree as ET
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path

import pymupdf

# 음 이름 인덱스: 0=도(C) 1=레(D) 2=미(E) 3=파(F) 4=솔(G) 5=라(A) 6=시(B)
NAMES = ["도", "레", "미", "파", "솔", "라", "시"]

# Audiveris의 pitch: 오선 가운데 줄 = 0, 아래로 한 칸(줄 또는 사이) 갈 때마다 +1.
# 음자리표별로 가운데 줄이 어떤 음인지
MIDDLE_LINE = {"G": 6, "F": 1, "C": 0}  # 높은음자리표=시, 낮은음자리표=레, 가온음자리표=도

# 조표에 붙는 순서
SHARP_ORDER = [3, 0, 4, 1, 5, 2, 6]  # 파 도 솔 레 라 미 시
FLAT_ORDER = [6, 2, 5, 1, 4, 0, 3]   # 시 미 라 레 솔 도 파

ALTER_VALUE = {"SHARP": 1, "FLAT": -1, "NATURAL": 0, "DOUBLE_SHARP": 2, "DOUBLE_FLAT": -2}
ALTER_TEXT = {0: "", 1: "#", -1: "♭", 2: "##", -2: "♭♭"}

CHORD_X_GAP = 0.6  # 오선 간격 대비: x가 이만큼 가까우면 같은 화음

# 고를 수 있는 폰트 (모두 OFL 라이선스, fonts/ 폴더)
FONT_DIR = Path(__file__).resolve().parent.parent / "fonts"
FONTS = {
    "나눔고딕": "NanumGothic-Bold.ttf",
    "도현": "DoHyeon-Regular.ttf",
    "주아": "Jua-Regular.ttf",
    "고운돋움": "GowunDodum-Regular.ttf",
    "나눔명조": "NanumMyeongjo-Bold.ttf",
    "나눔펜": "NanumPenScript-Regular.ttf",
}
FALLBACK_FONT = "나눔고딕"  # 고른 폰트에 없는 글자(예: ♭)를 그릴 폰트

# 고를 수 있는 색 (첫 번째가 기본값)
COLORS = {
    # 회색 계열
    "진회색": "#4b4b4b",
    "회색": "#6b6b6b",
    "연회색": "#8f8f8f",
    "푸른회색": "#5b6b7f",
    # 차분한 색
    "남색": "#1f3a5f",
    "차분한파랑": "#3d6a9e",
    "청록": "#2a7a78",
    "올리브": "#6b7a2e",
    "고동": "#7a5230",
    "벽돌": "#a4472f",
    "자두": "#7a3e6a",
    "차분한보라": "#5e4b8b",
    # 선명한 색
    "파랑": "#2563eb",
    "빨강": "#dc2626",
    "초록": "#16a34a",
    "주황": "#ea580c",
    "보라": "#7c3aed",
    "분홍": "#db2777",
    "검정": "#111111",
}


@dataclass
class Style:
    font: str = "나눔고딕"
    color: str = "진회색"   # COLORS의 이름 또는 #rrggbb
    size: float = 1.0      # 글자 크기 배율 (1.0 = 오선 한 칸 높이)

    def rgb(self):
        hex_ = COLORS.get(self.color, self.color).lstrip("#")
        return tuple(int(hex_[i:i + 2], 16) / 255 for i in (0, 2, 4))


# ---------------------------------------------------------------------------
# 1. Audiveris 결과 읽기
# ---------------------------------------------------------------------------

@dataclass
class Head:
    id: str
    staff: str      # 페이지 안에서의 오선 id
    pitch: int      # 오선 위 칸 번호
    x: float
    y: float
    w: float
    h: float
    alter: int | None = None   # 음표에 직접 붙은 임시표 (없으면 None)
    chord: str | None = None   # 같은 화음(같은 기둥)에 속한 음표끼리 같은 값
    label: str = ""


@dataclass
class Sheet:
    width: float
    height: float
    interline: float
    systems: list            # [{"staves": [staff id, ...], "measures": [(left, right), ...]}]
    clefs: dict              # staff id -> [(x, "G"/"F"/"C")]
    keys: dict               # staff id -> [(x, fifths)]
    heads: list
    obstacles: list          # 계이름이 피해야 할 것들의 사각형 [(x0, y0, x1, y1)] (이미지 px)


# 계이름과 겹치면 안 되는 악보 요소
OBSTACLE_TAGS = {"head", "stem", "beam", "beam-hook", "flag", "ledger", "rest",
                 "alter", "augmentation-dot", "dynamics", "fermata", "articulation"}


def _bounds(el):
    return {k: float(v) for k, v in el.find("bounds").attrib.items()}


def read_sheet(z, n):
    root = ET.fromstring(z.read(f"sheet#{n}/sheet#{n}.xml"))
    pic = root.find("picture")
    interline = float(root.find("scale/interline").get("main"))

    systems = []
    for system in root.iter("system"):
        staves = [s.get("id") for s in system.findall("part/staff")]
        measures = [(float(s.get("left")), float(s.get("right"))) for s in system.findall("stack")]
        systems.append({"staves": staves, "measures": measures})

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
                 systems, clefs, keys, list(heads.values()), obstacles)


# ---------------------------------------------------------------------------
# 2. 계이름 계산
# ---------------------------------------------------------------------------

def key_alters(fifths):
    """조표(fifths)가 음 이름별로 주는 변화. 예: -3 -> {시:-1, 미:-1, 라:-1}"""
    order = SHARP_ORDER if fifths > 0 else FLAT_ORDER
    sign = 1 if fifths > 0 else -1
    return {step: sign for step in order[:abs(fifths)]}


def value_at(items, x, default):
    """x 위치에서 유효한 값: x보다 왼쪽에 있는 것 중 가장 오른쪽 것."""
    value = default
    for ix, v in items:
        if ix <= x:
            value = v
    return value


def assign_labels(sheets):
    """모든 페이지의 음표에 계이름을 붙인다.
    음자리표와 조표는 '줄 안에서 몇 번째 오선인지' 기준으로 다음 줄/페이지에 이어진다."""
    carried_clef = {}  # 줄 안의 오선 순서(0=오른손, 1=왼손) -> 음자리표
    carried_key = {}   # 줄 안의 오선 순서 -> fifths

    for sheet in sheets:
        heads_by_staff = defaultdict(list)
        for h in sheet.heads:
            heads_by_staff[h.staff].append(h)

        for system in sheet.systems:
            for pos, staff in enumerate(system["staves"]):
                clefs = sheet.clefs.get(staff, [])
                keys = sheet.keys.get(staff, [])
                start_clef = carried_clef.get(pos, "G" if pos == 0 else "F")
                start_key = carried_key.get(pos, 0)

                # 마디 안에서 유지되는 임시표: (마디 번호, pitch) -> 변화량
                measure_alters = {}

                for h in sorted(heads_by_staff[staff], key=lambda h: h.x):
                    cx = h.x + h.w / 2
                    clef = value_at(clefs, cx, start_clef)
                    fifths = value_at(keys, cx, start_key)
                    measure = next((i for i, (l, r) in enumerate(system["measures"])
                                    if l <= cx <= r), -1)

                    step = (MIDDLE_LINE[clef] - h.pitch) % 7
                    if h.alter is not None:
                        measure_alters[(measure, h.pitch)] = h.alter
                    alter = measure_alters.get((measure, h.pitch),
                                               key_alters(fifths).get(step, 0))
                    h.label = NAMES[step] + ALTER_TEXT[alter]

                # 이 줄 끝의 상태를 다음 줄로 넘김
                carried_clef[pos] = value_at(clefs, float("inf"), start_clef)
                carried_key[pos] = value_at(keys, float("inf"), start_key)


# ---------------------------------------------------------------------------
# 3. PDF에 쓰기
# ---------------------------------------------------------------------------

def group_chords(heads, gap):
    """음표들을 화음 단위로 묶는다.
    Audiveris가 알려준 화음 정보를 우선 쓰고, 정보가 없는 음표는
    같은 오선에서 x가 거의 같은 것끼리 묶는다."""
    by_chord = defaultdict(list)
    by_staff = defaultdict(list)
    for h in heads:
        if h.chord:
            by_chord[h.chord].append(h)
        else:
            by_staff[h.staff].append(h)
    chords = list(by_chord.values())
    for staff_heads in by_staff.values():
        staff_heads.sort(key=lambda h: h.x)
        group = [staff_heads[0]]
        for h in staff_heads[1:]:
            if abs(h.x - group[-1].x) <= gap:
                group.append(h)
            else:
                chords.append(group)
                group = [h]
        chords.append(group)
    return merge_overlapping(chords)


def merge_overlapping(chords):
    """같은 오선에서 음표 머리가 가로로 실제로 겹치는 화음들을 하나로 합친다.
    예: 같은 박에 2분음표(한 성부)와 4분음표(다른 성부)가 같이 있으면
    Audiveris는 화음을 둘로 나누는데, 그대로 두면 계이름이 같은 자리에 겹쳐 찍힌다.
    (촘촘한 16분음표처럼 '가깝기만 한' 음표는 합치지 않도록 머리 폭의 1/4 이상 겹칠 때만)"""
    by_staff = defaultdict(list)
    for c in chords:
        by_staff[c[0].staff].append(c)
    merged = []
    for staff_chords in by_staff.values():
        staff_chords.sort(key=lambda c: min(h.x for h in c))
        current = list(staff_chords[0])
        for c in staff_chords[1:]:
            overlap = max(h.x + h.w for h in current) - min(h.x for h in c)
            if overlap > c[0].w * 0.25:
                current.extend(c)
            else:
                merged.append(current)
                current = list(c)
        merged.append(current)
    return merged


def staff_bottom_lines(sheet):
    """오선마다 맨 아래 줄의 y 좌표(이미지 px).
    음표 중심 y와 pitch로 가운데 줄 위치를 역산한다: 가운데 줄 = 중심 y - pitch * (칸 간격 / 2)"""
    estimates = defaultdict(list)
    for h in sheet.heads:
        estimates[h.staff].append(h.y + h.h / 2 - h.pitch * sheet.interline / 2)
    bottoms = {}
    for staff, ys in estimates.items():
        ys.sort()
        middle = ys[len(ys) // 2]  # 중앙값: 인식이 조금 어긋난 음표에 덜 흔들림
        bottoms[staff] = middle + 2 * sheet.interline
    return bottoms


def lower_limits(sheet, bottoms):
    """오선마다 계이름이 내려갈 수 있는 한계 y: 바로 아래 오선의 맨 윗줄.
    마지막 오선은 다음 줄(system)의 첫 오선, 그것도 없으면 페이지 끝."""
    order = [s for system in sheet.systems for s in system["staves"] if s in bottoms]
    limits = {}
    for i, staff in enumerate(order):
        nxt = order[i + 1] if i + 1 < len(order) else None
        limits[staff] = bottoms[nxt] - 4 * sheet.interline if nxt else sheet.height
    return limits


def find_free_top(x0, x1, top, height, limit, obstacles, gap):
    """[x0, x1] 폭, height 높이의 계이름 묶음을 top에 놓았을 때 장애물과 겹치면
    그 장애물 아래로 내린다. limit을 넘어가야 하면 처음 자리로 돌아간다."""
    start = top
    for _ in range(20):
        hits = [o for o in obstacles
                if o[0] < x1 and o[2] > x0 and o[1] < top + height and o[3] > top]
        if not hits:
            return top
        top = max(o[3] for o in hits) + gap
        if top + height > limit:
            return start
    return start


def load_font(name):
    return pymupdf.Font(fontfile=str(FONT_DIR / FONTS[name]))


def split_by_font(text, font, fallback):
    """글자마다 그릴 폰트를 정한다. 고른 폰트에 없는 글자는 대체 폰트로."""
    runs = []
    for ch in text:
        f = font if font.has_glyph(ord(ch)) else fallback
        if runs and runs[-1][1] is f:
            runs[-1][0] += ch
        else:
            runs.append([ch, f])
    return runs


def draw_labels(page, sheet, style):
    sx = page.rect.width / sheet.width
    sy = page.rect.height / sheet.height
    il = sheet.interline
    font_size = il * sy * 0.95 * style.size  # 기본: 오선 한 칸 높이 정도
    bottoms = staff_bottom_lines(sheet)
    limits = lower_limits(sheet, bottoms)
    font, fallback = load_font(style.font), load_font(FALLBACK_FONT)
    writer = pymupdf.TextWriter(page.rect)

    for chord in group_chords(sheet.heads, il * CHORD_X_GAP):
        chord.sort(key=lambda h: h.pitch)  # 높은 음이 위, 낮은 음이 아래
        lowest = chord[-1]
        runs_list = [split_by_font(h.label, font, fallback) for h in chord]
        widths = [sum(f.text_length(t, fontsize=font_size) for t, f in runs) for runs in runs_list]

        # 아래 계산은 이미지 px 좌표로 한다
        cx = (min(h.x for h in chord) + max(h.x + h.w for h in chord)) / 2  # 화음의 가로 중심
        half_w = max(widths) / sx / 2
        block_h = len(chord) * font_size / sy

        # 오선 아래 바깥에서 시작. 덧줄로 더 내려간 음표가 있으면 그 아래에서 시작.
        top = max(bottoms[lowest.staff] + il * 0.6, lowest.y + lowest.h + il * 0.2)
        # 빔, 기둥 같은 장애물이 있으면 그 아래로 피한다 (다음 오선은 넘지 않음)
        top = find_free_top(cx - half_w, cx + half_w, top, block_h,
                            limits[lowest.staff], sheet.obstacles, il * 0.25)

        for i, (runs, width) in enumerate(zip(runs_list, widths)):
            x = cx * sx - width / 2
            baseline = top * sy + (i + 0.85) * font_size
            for t, f in runs:
                writer.append((x, baseline), t, font=f, fontsize=font_size)
                x += f.text_length(t, fontsize=font_size)

    # 원본 PDF가 좌표 변환(확대/축소 등)을 걸어두고 되돌리지 않는 경우가 있다 (예: MuseScore).
    # 원본 내용을 감싸서 그 설정이 우리가 쓰는 글자에 영향을 주지 않게 한다.
    page.wrap_contents()
    writer.write_text(page, color=style.rgb())


def main():
    p = argparse.ArgumentParser(description="악보 PDF에 한글 계이름을 붙인다")
    p.add_argument("pdf", help="원본 악보 PDF")
    p.add_argument("omr", help="Audiveris 결과 .omr")
    p.add_argument("out", help="출력 PDF")
    p.add_argument("--font", default=Style.font, choices=FONTS)
    p.add_argument("--color", default=Style.color, help=f"{', '.join(COLORS)} 또는 #rrggbb")
    p.add_argument("--size", type=float, default=1.0, help="글자 크기 배율 (기본 1.0)")
    args = p.parse_args()
    style = Style(args.font, args.color, args.size)

    doc = pymupdf.open(args.pdf)
    with zipfile.ZipFile(args.omr) as z:
        sheets = [read_sheet(z, n) for n in range(1, doc.page_count + 1)]
    assign_labels(sheets)
    for page, sheet in zip(doc, sheets):
        draw_labels(page, sheet, style)
    doc.save(args.out)
    total = sum(len(s.heads) for s in sheets)
    print(f"저장 완료: {args.out} ({doc.page_count}페이지, 음표 {total}개, "
          f"{style.font} / {style.color} / x{style.size})")


if __name__ == "__main__":
    main()
