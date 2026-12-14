"""첫 화면 '전/후 비교 예시'에 쓰는 파일을 만든다.

- web/img/example-before.png   : 미뉴에트 첫 두 마디 (계이름 없는 원본)
- web/img/example-layout.json  : 그 부분의 크기별 계이름 배치 데이터

화면은 원본 이미지 위에 계이름을 HTML 글자로 얹는다 (결과 화면과 같은 방식).
그래서 사용자가 스타일 패널에서 글꼴, 색상, 크기를 바꾸면 예시에 바로 반영된다.
크기마다 배치(빔 피하기 등)가 달라서 모든 크기의 배치를 미리 계산해 둔다.

실행 (프로젝트 폴더에서, Audiveris 인식 결과가 있어야 함):
    .venv/bin/python scripts/make_example.py
"""
import json
import sys
from pathlib import Path

import pymupdf

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from piano_solfege.layout import layout_document  # noqa: E402
from piano_solfege.omr import read_omr  # noqa: E402
from piano_solfege.solfege import assign_labels  # noqa: E402
from piano_solfege.styles import SIZE_MAX, SIZE_MIN  # noqa: E402

PDF = ROOT / "samples/public/minuet-g.pdf"
OMR = ROOT / "samples/out/minuet-g.omr"   # 없으면: python -m piano_solfege.cli 로 한 번 변환
CLIP = pymupdf.Rect(46, 92, 296, 206)     # 첫 줄 두 마디 (pt). 크기 2.0의 화음 계이름까지 들어가는 높이
DPI = 200
OUT = ROOT / "web/img"


def main():
    with pymupdf.open(PDF) as doc:
        page = doc[0]
        # 아래 줄 악보의 중괄호 끝이 잘린 영역 왼쪽 아래에 살짝 걸려서 흰색으로 덮는다 (메모리에서만, 원본 파일은 그대로)
        page.wrap_contents()  # 원본의 좌표 변환이 새어 나와 흰 사각형 자리가 어긋나지 않도록 (render.py와 같은 이유)
        page.draw_rect(pymupdf.Rect(CLIP.x0 - 2, 199, CLIP.x0 + 20, CLIP.y1 + 2), color=None, fill=(1, 1, 1))
        page.get_pixmap(dpi=DPI, clip=CLIP).save(OUT / "example-before.png")
        page_sizes = [(p.rect.width, p.rect.height) for p in doc]

    sheets = read_omr(OMR, len(page_sizes))
    assign_labels(sheets)

    sizes = {}
    steps = round((SIZE_MAX - SIZE_MIN) * 10)
    for i in range(steps + 1):
        size = round(SIZE_MIN + i * 0.1, 1)
        labels = layout_document(sheets, page_sizes, size)["pages"][0]["labels"]
        sizes[f"{size:.1f}"] = [
            {"id": l["id"], "hand": l["hand"], "lines": l["lines"], "x": round(l["x"] - CLIP.x0, 2),
             "y": round(l["y"] - CLIP.y0, 2), "font_size": round(l["font_size"], 2)}
            for l in labels
            if CLIP.x0 <= l["x"] <= CLIP.x1 and CLIP.y0 <= l["y"] <= CLIP.y1
        ]

    data = {"width": CLIP.width, "height": CLIP.height, "sizes": sizes}
    (OUT / "example-layout.json").write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")))
    print(f"크기 {len(sizes)}개, 크기 1.0 계이름 {len(sizes['1.0'])}곳")


if __name__ == "__main__":
    main()
