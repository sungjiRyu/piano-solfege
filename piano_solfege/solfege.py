"""2단계: 음표마다 한글 계이름(고정 도)을 계산한다."""
from collections import defaultdict

# 음 이름 인덱스: 0=도(C) 1=레(D) 2=미(E) 3=파(F) 4=솔(G) 5=라(A) 6=시(B)
NAMES = ["도", "레", "미", "파", "솔", "라", "시"]

# 음자리표별로 오선 가운데 줄이 어떤 음인지
MIDDLE_LINE = {"G": 6, "F": 1, "C": 0}  # 높은음자리표=시, 낮은음자리표=레, 가온음자리표=도

# 조표에 붙는 순서
SHARP_ORDER = [3, 0, 4, 1, 5, 2, 6]  # 파 도 솔 레 라 미 시
FLAT_ORDER = [6, 2, 5, 1, 4, 0, 3]   # 시 미 라 레 솔 도 파

ALTER_TEXT = {0: "", 1: "#", -1: "♭", 2: "##", -2: "♭♭"}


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
    """모든 페이지의 음표에 계이름(head.label)을 붙인다.

    - 음자리표와 조표는 위치 기준으로 적용한다 (줄 중간에 바뀌는 경우 포함)
    - 임시표는 같은 마디, 같은 높이에서 마디 끝까지 유지된다. 제자리표(♮)는 원래 음으로 되돌린다
    - 음자리표와 조표는 '줄 안에서 몇 번째 오선인지' 기준으로 다음 줄/페이지에 이어진다
    """
    carried_clef = {}  # 줄 안의 오선 순서(0=오른손, 1=왼손) -> 음자리표
    carried_key = {}   # 줄 안의 오선 순서 -> fifths

    for sheet in sheets:
        if sheet is None:
            continue
        heads_by_staff = defaultdict(list)
        for h in sheet.heads:
            heads_by_staff[h.staff].append(h)

        for system in sheet.systems:
            for pos, staff in enumerate(system["staves"]):
                clefs = sheet.clefs.get(staff, [])
                keys = sheet.keys.get(staff, [])
                start_clef = carried_clef.get(pos, "G" if pos == 0 else "F")
                start_key = carried_key.get(pos, 0)

                measure_alters = {}  # (마디 번호, pitch) -> 변화량

                for h in sorted(heads_by_staff[staff], key=lambda h: h.x):
                    cx = h.x + h.w / 2
                    clef = value_at(clefs, cx, start_clef)
                    fifths = value_at(keys, cx, start_key)
                    measure = next((i for i, (l, r) in enumerate(system["measures"])
                                    if l <= cx <= r), -1)

                    step = (MIDDLE_LINE.get(clef, MIDDLE_LINE["G"]) - h.pitch) % 7
                    if h.alter is not None:
                        measure_alters[(measure, h.pitch)] = h.alter
                    alter = measure_alters.get((measure, h.pitch),
                                               key_alters(fifths).get(step, 0))
                    h.label = NAMES[step] + ALTER_TEXT[alter]

                # 이 줄 끝의 상태를 다음 줄로 넘김
                carried_clef[pos] = value_at(clefs, float("inf"), start_clef)
                carried_key[pos] = value_at(keys, float("inf"), start_key)
