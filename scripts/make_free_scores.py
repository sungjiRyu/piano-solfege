"""첫 화면 '무료 악보'에 쓰는 파일을 만든다.

- web/scores/<id>.pdf   : 악보 원본 (Mutopia Project, 퍼블릭 도메인)
- web/scores/<id>.png   : 카드에 보여줄 첫 페이지 윗부분
- web/scores/scores.json: 곡 목록 (화면이 읽는다)

곡을 고른 기준
- Mutopia 곡 정보 페이지의 Copyright가 "Public Domain"인 것만 (2026-12-14 확인)
- 초보자가 칠 만한 곡, 우리 서비스로 변환이 잘 되는 것 (전부 직접 변환해서 확인)

실행 (프로젝트 폴더에서): .venv/bin/python scripts/make_free_scores.py
"""
import json
import subprocess
from pathlib import Path

import pymupdf

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "web/scores"
MUTOPIA = "https://www.mutopiaproject.org"

SCORES = [
    # id, 제목, 작곡가, 난이도, 원본 PDF, Mutopia 곡 정보 번호
    ("minuet-g", "미뉴에트 G장조", "바흐 · BWV Anh. 114", "입문",
     "/ftp/BachJS/BWVAnh114/anna-magdalena-04/anna-magdalena-04-a4.pdf", 75),
    ("minuet-a-minor", "미뉴에트 가단조", "바흐 · BWV Anh. 120", "입문",
     "/ftp/BachJS/BWVAnh120/BWV-120/BWV-120-a4.pdf", 1612),
    ("minuet-b-flat", "미뉴에트 내림나장조", "바흐 · BWV Anh. 118", "초급",
     "/ftp/BachJS/BWVAnh118/BWV-118/BWV-118-a4.pdf", 1014),
    ("burgmuller-candeur", "순진한 마음 (La Candeur)", "부르크뮐러 · Op. 100 No. 1", "초급",
     "/ftp/BurgmullerJFF/O100/25EF-01/25EF-01-a4.pdf", 202),
    ("burgmuller-arabesque", "아라베스크", "부르크뮐러 · Op. 100 No. 2", "초급",
     "/ftp/BurgmullerJFF/O100/25EF-02/25EF-02-a4.pdf", 203),
    ("clementi-sonatina", "소나티네 Op. 36 No. 1", "클레멘티", "초중급",
     "/ftp/ClementiM/O36/sonatina-1/sonatina-1-a4.pdf", 804),
    ("fur-elise", "엘리제를 위하여", "베토벤 · WoO 59", "초중급",
     "/ftp/BeethovenLv/WoO59/fur_Elise_WoO59/fur_Elise_WoO59-a4.pdf", 931),
    ("schumann-fremden", "낯선 나라와 사람들", "슈만 · Op. 15 No. 1", "초중급",
     "/ftp/SchumannR/O15/SchumannOp15No01/SchumannOp15No01-a4.pdf", 354),
]


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    items = []
    for sid, title, composer, level, path, info in SCORES:
        pdf = OUT / f"{sid}.pdf"
        if not pdf.exists():
            # curl은 운영체제의 인증서를 써서 python.org판 파이썬의 인증서 문제를 피한다
            data = subprocess.run(["curl", "-sfL", MUTOPIA + path], check=True, capture_output=True).stdout
            if not data.startswith(b"%PDF"):
                raise SystemExit(f"PDF가 아닙니다: {path}")
            pdf.write_bytes(data)
        with pymupdf.open(pdf) as doc:
            page = doc[0]
            r = page.rect
            # 제목과 첫 두세 줄이 보이도록 위쪽 45%만
            page.get_pixmap(dpi=60, clip=pymupdf.Rect(0, 0, r.width, r.height * 0.45)).save(OUT / f"{sid}.png")
            pages = len(doc)
        items.append({
            "id": sid, "title": title, "composer": composer, "level": level, "pages": pages,
            "pdf": f"scores/{sid}.pdf", "thumb": f"scores/{sid}.png",
            "source": f"{MUTOPIA}/cgibin/piece-info.cgi?id={info}" if info else MUTOPIA,
            "license": "Public Domain",
        })
        print(f"{sid}: {pages}페이지, {pdf.stat().st_size // 1024}KB")
    (OUT / "scores.json").write_text(json.dumps(items, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
