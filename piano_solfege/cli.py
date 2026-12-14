"""명령어로 실행하기.

이미 인식한 결과(.omr)가 있을 때:
    python -m piano_solfege.cli 원본.pdf 출력.pdf --omr 결과.omr
악보 인식부터 할 때 (Audiveris 실행):
    python -m piano_solfege.cli 원본.pdf 출력.pdf
"""
import argparse
import json
import tempfile

import pymupdf

from .layout import layout_document
from .omr import read_omr, run_audiveris
from .precheck import music_pages
from .render import render_pdf
from .solfege import assign_labels
from .styles import COLORS, FONTS, HANDS, Style


def main():
    p = argparse.ArgumentParser(description="악보 PDF에 한글 계이름을 붙인다")
    p.add_argument("pdf", help="원본 악보 PDF")
    p.add_argument("out", help="출력 PDF")
    p.add_argument("--omr", help="Audiveris 결과 .omr (없으면 악보 인식부터 한다)")
    p.add_argument("--layout-json", help="배치 데이터를 JSON으로도 저장할 경로")
    p.add_argument("--font", default=Style.font, choices=FONTS)
    p.add_argument("--color", default=Style.color, help=f"{', '.join(COLORS)} 또는 #rrggbb")
    p.add_argument("--size", type=float, default=Style.size, help="글자 크기 배율 (기본 1.0)")
    p.add_argument("--hands", default=Style.hands, choices=HANDS,
                   help="계이름을 달 손: both(양손), right(오른손), left(왼손)")
    args = p.parse_args()
    style = Style(args.font, args.color, args.size, args.hands).validate()

    with pymupdf.open(args.pdf) as doc:
        page_sizes = [(p.rect.width, p.rect.height) for p in doc]

    omr = args.omr
    if not omr:
        pages, counts = music_pages(args.pdf)
        print(f"악보 페이지: {pages} (페이지별 오선 수 {counts})")
        if not pages:
            raise SystemExit("악보 페이지를 찾지 못했어요.")
        tmp = tempfile.mkdtemp(prefix="piano-solfege-")
        print("악보 인식 중...")
        omr = run_audiveris(args.pdf, tmp, pages,
                            lambda r, stage, i: print(f"\r  {r:4.0%} {i + 1}/{len(pages)}페이지", end="", flush=True))
        print()

    sheets = read_omr(omr, len(page_sizes))
    assign_labels(sheets)
    layout = layout_document(sheets, page_sizes, style.size)

    if args.layout_json:
        with open(args.layout_json, "w", encoding="utf-8") as f:
            json.dump(layout, f, ensure_ascii=False, indent=1)

    with open(args.out, "wb") as f:
        f.write(render_pdf(args.pdf, layout, style))

    n_labels = sum(len(p["labels"]) for p in layout["pages"])
    n_coll = sum(l["collision"] for p in layout["pages"] for l in p["labels"])
    n_heads = sum(len(s.heads) for s in sheets if s)
    print(f"저장 완료: {args.out} ({len(page_sizes)}페이지, 음표 {n_heads}개, 계이름 묶음 {n_labels}개, "
          f"겹침 의심 {n_coll}개, {style.font} / {style.color} / x{style.size} / {HANDS[style.hands]})")


if __name__ == "__main__":
    main()
