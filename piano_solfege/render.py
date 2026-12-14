"""4단계: 배치 데이터(layout)와 스타일로 원본 PDF 위에 계이름을 그린다."""
from functools import lru_cache

import pymupdf

from .layer import add_layer, write_marker
from .styles import FALLBACK_FONT, FONT_DIR, FONTS, hand_visible

BASELINE = 0.85  # 글자 칸 위쪽에서 기준선까지 (글자 크기 대비)


@lru_cache
def load_font(name):
    return pymupdf.Font(fontfile=str(FONT_DIR / FONTS[name]))


def split_by_font(text, font, fallback):
    """글자마다 그릴 폰트를 정한다. 고른 폰트에 없는 글자(예: ♭)는 대체 폰트로."""
    runs = []
    for ch in text:
        f = font if font.has_glyph(ord(ch)) else fallback
        if runs and runs[-1][1] is f:
            runs[-1][0] += ch
        else:
            runs.append([ch, f])
    return runs


def render_pdf(source, layout, style):
    """원본 PDF에 계이름을 그려서 PDF 바이트로 돌려준다. 원본 파일은 바꾸지 않는다.

    source: PDF 파일 경로, 또는 PDF 바이트 (웹 서버는 디스크에 쓰지 않고 바이트로 넘긴다)

    계이름은 "계이름" 레이어에만 그린다 (layer.py). 다시 올라오면 이 레이어만 지울 수 있다.
    """
    doc = (pymupdf.open(stream=source, filetype="pdf") if isinstance(source, (bytes, bytearray))
           else pymupdf.open(source))
    font, fallback = load_font(style.font), load_font(FALLBACK_FONT)
    color = style.rgb()
    layer = add_layer(doc)
    write_marker(doc, style)

    for page, page_layout in zip(doc, layout["pages"]):
        labels = [l for l in page_layout["labels"] if hand_visible(style.hands, l.get("hand", "right"))]
        if not labels:
            continue
        writer = pymupdf.TextWriter(page.rect)
        for label in labels:
            fs = label["font_size"]
            for i, line in enumerate(label["lines"]):
                runs = split_by_font(line, font, fallback)
                width = sum(f.text_length(t, fontsize=fs) for t, f in runs)
                x = label["x"] - width / 2
                baseline = label["y"] + (i + BASELINE) * fs
                for t, f in runs:
                    writer.append((x, baseline), t, font=f, fontsize=fs)
                    x += f.text_length(t, fontsize=fs)
        # 원본 PDF가 좌표 변환(확대/축소 등)을 걸어두고 되돌리지 않는 경우가 있다 (예: MuseScore).
        # 원본 내용을 감싸서 그 설정이 우리가 쓰는 글자에 영향을 주지 않게 한다.
        page.wrap_contents()
        writer.write_text(page, color=color, oc=layer)

    # 폰트 파일 전체 대신 실제로 쓴 글자만 넣는다 (예: 930KB → 109KB)
    doc.subset_fonts()
    data = doc.tobytes(garbage=3, deflate=True)
    doc.close()
    return data
