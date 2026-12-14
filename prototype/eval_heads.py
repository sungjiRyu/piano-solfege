"""Audiveris 음표 인식률 평가.

MuseScore로 만든 PDF에는 음표 머리가 악보 글꼴(SMuFL)의 글자로 들어 있다.
그 위치를 정답으로 삼아, Audiveris가 찾은 음표 머리와 짝을 지어 비교한다.

사용법: python eval_heads.py <원본.pdf> <audiveris결과.omr>
"""
import sys
import zipfile
import xml.etree.ElementTree as ET

import pymupdf

# SMuFL 음표 머리: 온음표, 2분음표, 4분음표(검은 머리)
NOTEHEADS = {"": "whole", "": "half", "": "black"}
TOLERANCE = 2.0  # pt: 중심이 이 거리 안이면 같은 음표로 본다


def truth_heads(page):
    heads = []
    for b in page.get_text("rawdict")["blocks"]:
        for line in b.get("lines", []):
            for span in line["spans"]:
                for ch in span["chars"]:
                    if ch["c"] in NOTEHEADS:
                        x0, _, x1, _ = ch["bbox"]
                        # SMuFL 음표 머리는 기준선(origin y)이 세로 중심
                        heads.append(((x0 + x1) / 2, ch["origin"][1]))
    return heads


def detected_heads(z, n, page):
    root = ET.fromstring(z.read(f"sheet#{n}/sheet#{n}.xml"))
    pic = root.find(".//picture")
    sx = page.rect.width / float(pic.get("width"))
    sy = page.rect.height / float(pic.get("height"))
    heads = []
    for h in root.iter("head"):
        b = {k: float(v) for k, v in h.find("bounds").attrib.items()}
        heads.append(((b["x"] + b["w"] / 2) * sx, (b["y"] + b["h"] / 2) * sy))
    return heads


def match(truth, found):
    """가까운 것끼리 1:1로 짝짓기. 맞힌 개수, 놓친 음표, 잘못 찾은 음표를 돌려준다."""
    pairs = sorted(
        (abs(t[0] - f[0]) + abs(t[1] - f[1]), i, j)
        for i, t in enumerate(truth) for j, f in enumerate(found)
        if abs(t[0] - f[0]) < TOLERANCE and abs(t[1] - f[1]) < TOLERANCE
    )
    used_t, used_f = set(), set()
    for _, i, j in pairs:
        if i not in used_t and j not in used_f:
            used_t.add(i)
            used_f.add(j)
    missed = [truth[i] for i in range(len(truth)) if i not in used_t]
    extra = [found[j] for j in range(len(found)) if j not in used_f]
    return len(used_t), missed, extra


def main(pdf_path, omr_path):
    doc = pymupdf.open(pdf_path)
    total = {"truth": 0, "found": 0, "ok": 0}
    with zipfile.ZipFile(omr_path) as z:
        print(f"{'페이지':<4} {'정답':>5} {'인식':>5} {'맞힘':>5} {'놓침':>5} {'오인식':>5} {'재현율':>7}")
        for n, page in enumerate(doc, start=1):
            truth = truth_heads(page)
            found = detected_heads(z, n, page)
            ok, missed, extra = match(truth, found)
            print(f"{n:<6} {len(truth):>5} {len(found):>5} {ok:>5} {len(missed):>5} "
                  f"{len(extra):>5} {ok / len(truth):>7.1%}")
            total["truth"] += len(truth)
            total["found"] += len(found)
            total["ok"] += ok
    t = total
    print(f"{'합계':<5} {t['truth']:>5} {t['found']:>5} {t['ok']:>5} "
          f"{t['truth'] - t['ok']:>5} {t['found'] - t['ok']:>5} {t['ok'] / t['truth']:>7.1%}")
    print(f"\n재현율(정답 중 찾은 비율): {t['ok'] / t['truth']:.1%}")
    print(f"정밀도(찾은 것 중 맞은 비율): {t['ok'] / t['found']:.1%}")


if __name__ == "__main__":
    main(*sys.argv[1:3])
