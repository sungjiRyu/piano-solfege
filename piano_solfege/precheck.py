"""0단계: 악보 인식 전에 각 페이지가 악보인지 빠르게 검사한다 (페이지당 수십 ms).

왜 필요한가
- Audiveris는 악보가 아닌 페이지도 끝까지 분석하려 한다. 특히 표가 많은 문서는
  표의 가로줄을 오선으로 착각해서 페이지마다 몇 분씩 붙잡고 있는다 (실제로 겪은 문제).
- 그러면 대기열이 막혀 다른 사용자가 변환을 못 한다.

방법: 오선 = "같은 간격으로 놓인 가로줄 5개"
1. 페이지를 흑백 이미지로 만들고 세로로 COLUMNS개 조각으로 나눈다.
   잉크 기준(DARK)은 종이 밝기에 맞춘다. 누렇게 바랜 스캔은 종이 자체가 DARK보다 어두워서
   (실제 1904년판 스캔: 종이 밝기 약 170) 페이지 전체가 잉크로 보이고 오선을 하나도 못 찾았다.
   조각이 좁으면 스캔이 기울어도 선이 몇 행 안에 들어온다.
2. 위아래 DILATE 픽셀까지 같은 줄로 본다 (기울어진 선이 행마다 끊겨 보이는 것 보정).
3. 조각마다, 조각 폭의 LINE_FILL 이상이 검은 행을 가로선으로 보고, 붙은 행은 하나로 합친다.
   합친 선이 MAX_LINE_PT보다 두꺼우면 버린다. 오선은 가늘고, 글자 줄은 글자 높이만큼 두껍다.
   (이 조건이 없으면 글자가 빽빽한 문서의 '글자 줄'이 같은 간격으로 반복돼서 오선처럼 보인다)
4. 조각마다 간격이 거의 같은 5개 연속 가로선을 찾는다. 위아래가 충분히 비어 있어야(ISOLATION) 오선.
   (빽빽한 표의 칸 선은 간격과 두께가 오선과 비슷하지만, 같은 간격으로 더 이어지거나 묶음 사이가 가깝다)
5. 오선이 MIN_COLUMNS개 이상의 조각에서 보이고, 그 수가 MIN_STAVES(피아노 = 2) 이상이면 악보 페이지.

가장 중요한 원칙: 진짜 악보를 거절하면 안 된다.
그래서 기준을 느슨하게 잡는다. 악보가 아닌데 통과한 파일은 Audiveris 시간 제한이 막는다.
테스트: 기울어진 스캔(±3도), 저해상도 스캔, 큰/작은 악보, 표 문서 (PLAN.md 참고)
"""
import numpy as np
import pymupdf

DPI = 150
DARK = 200                 # 흰 종이에서 이보다 어두우면 검은 픽셀 (0~255). 흐린 스캔의 회색 선도 포함
PAPER_PERCENTILE = 90      # 페이지에서 이만큼 밝은 쪽 픽셀의 밝기를 종이 밝기로 본다
DILATE = 1                 # 위아래 이 픽셀까지 같은 줄로 본다
COLUMNS = 24               # 페이지를 세로로 나누는 조각 수
LINE_FILL = 0.55           # 조각 폭 대비 이 비율 이상 검으면 가로선
MAX_LINE_PT = 3.0          # 이보다 두꺼운 선은 오선이 아님 (위아래 늘린 DILATE 포함한 두께)
SPACING_PT = (2.5, 14.0)   # 오선 줄 간격 범위 (pt). 보통 4~8pt, 큰 글씨 악보까지 여유
SPACING_TOLERANCE = 0.25   # 줄 간격이 이 비율 이내로 같아야 같은 오선
ISOLATION = 2.5            # 5줄 묶음 위아래 간격이 줄 간격의 이 배수 이상이어야 오선
                           # (실제 악보는 4배 이상, 빽빽한 표는 1.7배 정도였음)
MIN_COLUMNS = 2            # 오선이 이만큼의 조각에서 보여야 인정
MIN_STAVES = 2             # 피아노 악보는 오른손/왼손 오선이 한 쌍이므로 2개 이상이면 악보 페이지


def _merge_rows(rows, max_thickness):
    """붙어 있는 행을 하나의 선으로 합쳐 중심 위치를 돌려준다. 너무 두꺼운 선(글자 줄 등)은 버린다."""
    centers, group = [], []

    def flush():
        if group and len(group) <= max_thickness:
            centers.append(sum(group) / len(group))

    for y in rows:
        if group and y > group[-1] + 1:
            flush()
            group = []
        group.append(int(y))
    flush()
    return centers


def _isolated(lines, i, mean):
    """i번째부터 5줄 묶음의 위아래가 충분히 비어 있는지.
    오선은 정확히 5줄이고 다음 오선과 멀리 떨어져 있다. 빽빽한 표의 칸 선은 같은 간격으로
    더 이어지거나 묶음 사이가 가깝다 (실제 문서에서 줄 간격의 1.7배 정도)."""
    before = lines[i] - lines[i - 1] if i > 0 else float("inf")
    after = lines[i + 5] - lines[i + 4] if i + 5 < len(lines) else float("inf")
    return before >= mean * ISOLATION and after >= mean * ISOLATION


def _count_patterns(lines, lo, hi):
    """선 목록에서 '간격이 같고 위아래가 비어 있는 5줄' 묶음 수."""
    count, i = 0, 0
    while i + 4 < len(lines):
        gaps = [lines[i + k + 1] - lines[i + k] for k in range(4)]
        mean = sum(gaps) / 4
        if (lo <= mean <= hi and all(abs(g - mean) <= mean * SPACING_TOLERANCE for g in gaps)
                and _isolated(lines, i, mean)):
            count += 1
            i += 5
        else:
            i += 1
    return count


def count_staves(page):
    """페이지에서 찾은 오선 수 (조각들 중 가장 많이 보인 수).
    MIN_COLUMNS개 조각 미만에서만 보이면 0."""
    pix = page.get_pixmap(dpi=DPI, colorspace=pymupdf.csGRAY, alpha=False)
    img = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.stride)[:, :pix.width]
    # 종이가 흰색(255)이면 기준은 DARK 그대로, 누런 종이면 그만큼 낮춘다 (종이보다 255 - DARK 더 어두워야 잉크)
    paper = np.percentile(img, PAPER_PERCENTILE)
    dark = img < min(DARK, paper - (255 - DARK))

    # 위아래 DILATE 픽셀까지 같은 줄로 본다
    d = dark.copy()
    for k in range(1, DILATE + 1):
        d[k:] |= dark[:-k]
        d[:-k] |= dark[k:]

    px_per_pt = DPI / 72
    lo, hi = SPACING_PT[0] * px_per_pt, SPACING_PT[1] * px_per_pt
    max_thickness = MAX_LINE_PT * px_per_pt
    col_w = pix.width // COLUMNS

    per_col = []
    for c in range(COLUMNS):
        fill = d[:, c * col_w:(c + 1) * col_w].mean(axis=1)
        rows = np.nonzero(fill >= LINE_FILL)[0]
        per_col.append(_count_patterns(_merge_rows(rows, max_thickness), lo, hi))

    found = [n for n in per_col if n > 0]
    return max(found) if len(found) >= MIN_COLUMNS else 0


def music_pages(pdf_path):
    """(악보로 보이는 페이지 번호 목록(1부터), 페이지별 오선 수)"""
    with pymupdf.open(pdf_path) as doc:
        counts = [count_staves(p) for p in doc]
    return [i + 1 for i, c in enumerate(counts) if c >= MIN_STAVES], counts
