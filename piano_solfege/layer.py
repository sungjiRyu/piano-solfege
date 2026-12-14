"""계이름 레이어: 우리가 단 계이름을 PDF 안에서 따로 관리한다.

왜 필요한가
- 계이름을 단 PDF를 사용자가 다시 올리면 계이름이 두 겹으로 찍힌다.
- 그래서 계이름은 "계이름"이라는 레이어(PDF 표준: Optional Content)에만 그리고,
  다시 올라오면 그 레이어의 내용만 지워서 원본 악보로 되돌린 뒤 새로 단다.

PDF 안에서는 이렇게 생겼다
- 레이어 정의: /OCG 객체 (이름 "계이름", 기본으로 켜짐)
- 페이지 리소스: /Properties << /MC0 레이어객체 >>
- 내용: /OC /MC0 BDC ...계이름 글자... EMC
- 문서 정보(Info)의 /PianoSolfege: 만들 때 고른 스타일 (JSON). 다시 올리면 이 스타일을 이어받는다

화면으로 보거나 인쇄하면 레이어가 없을 때와 똑같이 보인다.
Acrobat 같은 프로그램에서는 레이어 목록에 "계이름"이 보이고 껐다 켤 수 있다.
"""
import json
import re

import pymupdf

LAYER_NAME = "계이름"
INFO_KEY = "PianoSolfege"
# 우리가 넣는 폰트 이름 (띄어쓰기 뺀 형태). PDF 안에서는 "ABCDEF+Do Hyeon Regular"처럼 들어간다
_OUR_FONTS = ("NanumGothic", "DoHyeon", "Jua", "GowunDodum", "NanumMyeongjo", "NanumPen")
_FONT_USE = re.compile(rb"/([^\s/<>\[\]()]+)\s+[-\d.]+\s+Tf")  # 내용에서 "/F0 12 Tf" (폰트 사용)


# ---------------------------------------------------------------------------
# 만들 때
# ---------------------------------------------------------------------------

def add_layer(doc):
    """계이름 레이어를 만들고 xref를 돌려준다. TextWriter.write_text(oc=xref)에 넘긴다."""
    return doc.add_ocg(LAYER_NAME, on=True)


def write_marker(doc, style):
    """문서 정보에 '계이름 악보로 만든 파일' 표시와 고른 스타일을 남긴다."""
    info = _info_xref(doc, create=True)
    data = {"v": 1, "font": style.font, "color": style.color, "size": style.size, "hands": style.hands}
    doc.xref_set_key(info, INFO_KEY, pymupdf.get_pdf_str(json.dumps(data, ensure_ascii=False)))


# ---------------------------------------------------------------------------
# 다시 올라왔을 때
# ---------------------------------------------------------------------------

def read_marker(doc):
    """만들 때 남긴 스타일 (없으면 None)"""
    info = _info_xref(doc)
    if not info:
        return None
    kind, value = doc.xref_get_key(info, INFO_KEY)
    if kind != "string":
        return None
    try:
        return json.loads(value)
    except ValueError:
        return None


def strip_labels(pdf_bytes):
    """계이름 레이어를 지운 PDF를 돌려준다.

    돌려주는 값: (pdf 바이트, 정보)
      정보 = {"found": 계이름 레이어가 있었는지, "removed": 지운 계이름 묶음 수, "style": 이전 스타일 또는 None}
    레이어가 없으면 받은 바이트를 그대로 돌려준다.
    """
    doc = pymupdf.open(stream=pdf_bytes, filetype="pdf")
    ours = {x for x, o in doc.get_ocgs().items() if o.get("name") == LAYER_NAME}
    style = read_marker(doc)
    if not ours:
        doc.close()
        return pdf_bytes, {"found": False, "removed": 0, "style": None}

    # 1) 페이지마다 우리 레이어를 가리키는 이름을 먼저 모두 찾는다.
    #    여러 페이지가 리소스를 같이 쓰는 PDF(예: MuseScore)가 있어서, 찾으면서 지우면 뒤 페이지에서 못 찾는다.
    page_names = [(page, _property_names(doc, page, ours)) for page in doc]

    # 2) /OC /이름 BDC ... EMC 를 통째로 지운다 (우리 계이름은 안에 다른 표시 구역을 넣지 않는다)
    removed = 0
    done = set()  # 여러 페이지가 같은 내용 스트림을 쓰는 경우 한 번만
    for page, names in page_names:
        if not names:
            continue
        pattern = re.compile(rb"/OC\s*/(?:" + b"|".join(re.escape(n.encode()) for n in names)
                             + rb")\s+BDC\b.*?\bEMC", re.S)
        for xref in page.get_contents():
            if xref in done:
                continue
            done.add(xref)
            new, n = pattern.subn(b"", doc.xref_stream(xref))
            if n:
                removed += n
                doc.update_stream(xref, new)

    # 3) 리소스에서 레이어 이름을 뺀다
    for page, names in page_names:
        for n in names:
            doc.xref_set_key(page.xref, f"Resources/Properties/{n}", "null")

    # 4) 지운 계이름에 쓰인 폰트도 뺀다 (안 빼면 다시 올릴 때마다 파일이 커진다)
    #    안전하게: 우리 폰트(나눔고딕, 도현 등)이면서 남은 내용 어디에서도 쓰지 않는 것만 지운다
    still_used = set()
    for page in doc:
        for xref in page.get_contents():
            still_used |= set(_FONT_USE.findall(doc.xref_stream(xref)))
    for page in doc:
        kind, value = doc.xref_get_key(page.xref, "Resources/Font")
        if kind == "xref":
            value = doc.xref_object(int(value.split()[0]))
        elif kind != "dict":
            continue
        for name, fx in re.findall(r"/([^\s/<>\[\]()]+)\s+(\d+)\s+0\s+R", value):
            if name.encode() in still_used:
                continue
            base = doc.xref_get_key(int(fx), "BaseFont")[1].replace(" ", "").replace("#20", "")
            if any(f in base for f in _OUR_FONTS):
                doc.xref_set_key(page.xref, f"Resources/Font/{name}", "null")

    _remove_ocgs(doc, ours)
    info = _info_xref(doc)
    if info:
        doc.xref_set_key(info, INFO_KEY, "null")
    data = doc.tobytes(garbage=3, deflate=True)
    doc.close()
    return data, {"found": True, "removed": removed, "style": style}


# ---------------------------------------------------------------------------
# 내부 도구
# ---------------------------------------------------------------------------

def _info_xref(doc, create=False):
    kind, value = doc.xref_get_key(-1, "Info")
    if kind == "xref":
        return int(value.split()[0])
    if not create:
        return None
    xref = doc.get_new_xref()
    doc.update_object(xref, "<<>>")
    doc.xref_set_key(-1, "Info", f"{xref} 0 R")
    return xref


def _property_names(doc, page, ocg_xrefs):
    """이 페이지에서 우리 레이어를 가리키는 /Properties 이름들 (예: MC0)"""
    kind, value = doc.xref_get_key(page.xref, "Resources/Properties")
    if kind == "xref":  # 리소스가 다른 객체에 따로 있는 경우
        value = doc.xref_object(int(value.split()[0]))
    elif kind != "dict":
        return []
    return [name for name, xref in re.findall(r"/([^\s/<>\[\]()]+)\s+(\d+)\s+0\s+R", value)
            if int(xref) in ocg_xrefs]


def _remove_ocgs(doc, ocg_xrefs):
    """문서의 레이어 목록(/OCProperties)에서 우리 레이어를 뺀다. 다른 레이어는 그대로 둔다."""
    cat = doc.pdf_catalog()
    kind, _ = doc.xref_get_key(cat, "OCProperties")
    if kind == "null":
        return
    ref = re.compile(r"\b(" + "|".join(str(x) for x in ocg_xrefs) + r")\s+0\s+R")
    for key in ("OCProperties/OCGs", "OCProperties/D/ON", "OCProperties/D/OFF", "OCProperties/D/Order"):
        k, v = doc.xref_get_key(cat, key)
        if k == "array":
            doc.xref_set_key(cat, key, ref.sub("", v))
    # 남은 레이어가 없으면 레이어 정보 자체를 지운다
    k, v = doc.xref_get_key(cat, "OCProperties/OCGs")
    if k != "array" or not re.search(r"\d+\s+0\s+R", v):
        doc.xref_set_key(cat, "OCProperties", "null")


# ---------------------------------------------------------------------------
# 레이어가 사라진 계이름 악보 알아보기
# ---------------------------------------------------------------------------
# 맥 미리보기 등에서 저장하면 내용이 한 덩어리로 합쳐지고 레이어 정보가 사라져서 지울 수 없다.
# (레이어 기능 전에 만든 PDF도 마찬가지)
# 남는 흔적은 "우리 폰트로 쓴 계이름 한 글자짜리 글자들"뿐이라 그것으로 알아보고, 원본을 올려달라고 안내한다.

_SOLFEGE_TEXT = re.compile(r"^[도레미파솔라시][#♭]?$")
LABELED_MIN = 8  # 이만큼 이상 보이면 계이름 악보로 본다 (악보 제목 등에 우연히 섞인 글자와 구분)


def looks_labeled(pdf_bytes):
    """레이어 없이 계이름이 이미 그려져 있는 것 같은지. (찾은 계이름 수)를 돌려준다. 0이면 아님"""
    count = 0
    with pymupdf.open(stream=pdf_bytes, filetype="pdf") as doc:
        for page in doc:
            for block in page.get_text("dict")["blocks"]:
                for line in block.get("lines", []):
                    for span in line["spans"]:
                        font = span["font"].replace(" ", "")
                        if any(f in font for f in _OUR_FONTS) and _SOLFEGE_TEXT.match(span["text"].strip()):
                            count += 1
    return count if count >= LABELED_MIN else 0
