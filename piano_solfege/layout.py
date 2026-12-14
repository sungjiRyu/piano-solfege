"""3단계: 계이름을 어디에 놓을지 계산한다.

결과는 폰트, 색상과 무관한 데이터(PDF 좌표, pt)다.
- 미리보기 화면은 이 데이터로 계이름을 HTML 글자로 얹는다 → 폰트/색상 변경은 브라우저에서 즉시
- 최종 PDF도 이 데이터로 그린다 (render.py)
- 나중에 '사용자가 위치 직접 수정' 기능은 이 데이터를 고치는 방식으로 붙인다 (PLAN.md 8장)

배치 원칙 (PLAN.md 확정 사항)
- 양손 모두 계이름은 오선 아래. 화음은 높은 음이 위로 오게 세로로 쌓는다
- 빔, 기둥 같은 장애물과 겹치면 그 아래로 내린다. 단 바로 아래 오선은 넘지 않는다
  (넘어야 하면 원래 자리에 두고 collision=True로 표시)
"""
from collections import defaultdict
from dataclasses import dataclass, asdict
from functools import lru_cache

import pymupdf

from .styles import FONT_DIR, FONTS, FALLBACK_FONT

CHORD_X_GAP = 0.6       # 오선 간격 대비: 화음 정보가 없는 음표는 x가 이만큼 가까우면 같은 화음
BASE_FONT_RATIO = 0.95  # 크기 1.0일 때 글자 크기 = 오선 한 칸 높이 x 0.95


@dataclass
class Label:
    id: str               # 페이지 + 화음 id: 다시 계산해도 바뀌지 않는다
    staff: int            # 페이지 안에서 몇 번째 오선인지 (0부터)
    hand: str             # "right" (위 오선) / "left" (아래 오선). 사용자가 한 손만 고를 때 쓴다
    lines: list          # 위에서 아래 순서의 계이름. 예: ["솔", "미", "도"]
    x: float              # 가로 중심 (pt)
    y: float              # 첫 줄 글자 칸의 위쪽 (pt)
    font_size: float      # pt. 한 줄 높이도 이 값
    collision: bool       # 장애물을 피하지 못했는지
    manual: bool = False  # 사용자가 직접 고쳤는지 (향후 기능)


@lru_cache
def _reference_font():
    """배치 계산에 쓰는 기준 폰트. 실제 폰트와 폭이 조금 달라도 배치에는 영향이 작다."""
    return pymupdf.Font(fontfile=str(FONT_DIR / FONTS[FALLBACK_FONT]))


def text_width(text, font_size):
    return _reference_font().text_length(text, fontsize=font_size)


# ---------------------------------------------------------------------------
# 화음 묶기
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


# ---------------------------------------------------------------------------
# 위치 계산 (이미지 px 좌표)
# ---------------------------------------------------------------------------

def staff_bottom_lines(sheet):
    """오선마다 맨 아래 줄의 y 좌표.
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
    그 장애물 아래로 내린다. (새 top, 피했는지)를 돌려준다.
    limit을 넘어가야 하면 처음 자리로 돌아간다."""
    start = top
    for _ in range(20):
        hits = [o for o in obstacles
                if o[0] < x1 and o[2] > x0 and o[1] < top + height and o[3] > top]
        if not hits:
            return top, True
        top = max(o[3] for o in hits) + gap
        if top + height > limit:
            return start, False
    return start, False


# ---------------------------------------------------------------------------
# 페이지 배치
# ---------------------------------------------------------------------------

def layout_page(sheet, page_index, page_width, page_height, size=1.0):
    """한 페이지의 계이름 배치를 계산한다. 좌표는 PDF pt."""
    if sheet is None or not sheet.heads:
        return []
    sx = page_width / sheet.width
    sy = page_height / sheet.height
    il = sheet.interline
    font_size = il * sy * BASE_FONT_RATIO * size
    bottoms = staff_bottom_lines(sheet)
    limits = lower_limits(sheet, bottoms)
    staff_order = {s: i for i, s in enumerate(
        s for system in sheet.systems for s in system["staves"])}

    labels = []
    for chord in group_chords(sheet.heads, il * CHORD_X_GAP):
        chord.sort(key=lambda h: h.pitch)  # 높은 음이 위, 낮은 음이 아래
        lowest = chord[-1]
        lines = [h.label for h in chord]

        cx = (min(h.x for h in chord) + max(h.x + h.w for h in chord)) / 2  # 화음의 가로 중심
        half_w = max(text_width(t, font_size) for t in lines) / sx / 2
        block_h = len(lines) * font_size / sy

        # 오선 아래 바깥에서 시작. 덧줄로 더 내려간 음표가 있으면 그 아래에서 시작.
        top = max(bottoms[lowest.staff] + il * 0.6, lowest.y + lowest.h + il * 0.2)
        # 빔, 기둥 같은 장애물이 있으면 그 아래로 피한다 (다음 오선은 넘지 않음)
        top, ok = find_free_top(cx - half_w, cx + half_w, top, block_h,
                                limits[lowest.staff], sheet.obstacles, il * 0.25)

        chord_id = lowest.chord or lowest.id
        labels.append(Label(
            id=f"p{page_index + 1}-{chord_id}",
            staff=staff_order.get(lowest.staff, 0),
            hand=(sheet.hands or {}).get(lowest.staff, "right"),
            lines=lines,
            x=round(cx * sx, 2),
            y=round(top * sy, 2),
            font_size=round(font_size, 3),
            collision=not ok,
        ))
    labels.sort(key=lambda l: (l.staff, l.x))
    return labels


def layout_document(sheets, page_sizes, size=1.0):
    """문서 전체 배치. page_sizes: [(width, height), ...] (pt)

    돌려주는 값 (layout.json 형식):
    {"size": 1.0, "pages": [{"width": .., "height": .., "labels": [Label, ...]}, ...]}
    """
    pages = []
    for i, (sheet, (w, h)) in enumerate(zip(sheets, page_sizes)):
        labels = layout_page(sheet, i, w, h, size)
        pages.append({"width": w, "height": h, "recognized": sheet is not None,
                      "labels": [asdict(l) for l in labels]})
    return {"size": size, "pages": pages}
