# 제3자 구성요소와 라이선스

이 프로젝트의 코드는 **GNU AGPL-3.0**으로 공개한다 ([LICENSE](LICENSE)).
PyMuPDF(AGPL-3.0)를 직접 불러 쓰기 때문에, 이 프로젝트를 웹 서비스로 제공하면 사용자에게 소스 코드를 제공해야 한다.
소스 코드: https://github.com/sungjiRyu/piano-solfege (화면 맨 아래에 링크가 있다)

아래는 이 프로젝트에 들어 있거나 함께 쓰는 것들의 출처와 라이선스다.

## 1. 글꼴 (`fonts/`) · SIL Open Font License 1.1

계이름 글꼴로 웹 화면과 PDF에 쓴다. 파일은 아래 공식 저장소의 것과 **바이트 단위로 같다** (수정하지 않았다).
공식 저장소: https://github.com/google/fonts/tree/main/ofl

| 글꼴 | 저작권 | 라이선스 문서 |
|---|---|---|
| 나눔고딕 Bold | Copyright (c) 2010, NHN Corporation | [`fonts/licenses/OFL-nanumgothic.txt`](fonts/licenses/OFL-nanumgothic.txt) |
| 나눔명조 Bold | Copyright (c) 2010, NHN Corporation | [`fonts/licenses/OFL-nanummyeongjo.txt`](fonts/licenses/OFL-nanummyeongjo.txt) |
| 나눔펜 (Nanum Pen Script) | Copyright (c) 2010, NHN Corporation | [`fonts/licenses/OFL-nanumpenscript.txt`](fonts/licenses/OFL-nanumpenscript.txt) |
| 도현 (Do Hyeon) | Copyright 2018 The Do Hyeon Project Authors | [`fonts/licenses/OFL-dohyeon.txt`](fonts/licenses/OFL-dohyeon.txt) |
| 주아 (Jua) | Copyright 2018 The Jua Project Authors | [`fonts/licenses/OFL-jua.txt`](fonts/licenses/OFL-jua.txt) |
| 고운돋움 (Gowun Dodum) | Copyright 2021 The Gowun Dodum Project Authors | [`fonts/licenses/OFL-gowundodum.txt`](fonts/licenses/OFL-gowundodum.txt) |

- 나눔 글꼴은 Reserved Font Name(`Nanum`, `NanumGothic`, `NanumMyeongjo`, `NanumPen` 등)이 지정돼 있다. 글꼴을 가공(용량 줄이기 등)해서 내보낼 때는 파일 안의 글꼴 이름을 바꿔야 한다.
- 서버는 이 폴더를 `/fonts/`로 내려준다. 라이선스 문서도 `/fonts/licenses/`에서 함께 받을 수 있다.
- 사용자가 받는 PDF에는 실제로 쓴 글자만 일부 들어간다.
- 글꼴 파일을 단독으로 판매하지 않는다.

## 2. 무료 악보 (`web/scores/`, `samples/public/`) · Public Domain

[Mutopia Project](https://www.mutopiaproject.org/)에서 받은 곡이다. 작곡가의 저작권이 끝났고, 악보를 정리한 사람(조판자)도 퍼블릭 도메인으로 공개했다.
각 PDF 안에 "placed in the public domain by the typesetter"가 적혀 있다. **PDF 맨 아래의 Mutopia 표기는 지우지 않는다.**

| 곡 | 작곡가 | 조판 (Mutopia) | 곡 정보 |
|---|---|---|---|
| 미뉴에트 G장조 (BWV Anh. 114) | J. S. Bach (1685–1750) | Allen Garvin, 2017 | [id 75](https://www.mutopiaproject.org/cgibin/piece-info.cgi?id=75) |
| 미뉴에트 가단조 (BWV Anh. 120) | J. S. Bach (1685–1750) | Steven McDougall, 2009 | [id 1612](https://www.mutopiaproject.org/cgibin/piece-info.cgi?id=1612) |
| 미뉴에트 내림나장조 (BWV Anh. 118) | J. S. Bach (1685–1750) | Steven McDougall, 2007 | [id 1014](https://www.mutopiaproject.org/cgibin/piece-info.cgi?id=1014) |
| 순진한 마음 (Op. 100 No. 1) | J. F. F. Burgmüller (1806–1874) | Bas Wassink, 2013 | [id 202](https://www.mutopiaproject.org/cgibin/piece-info.cgi?id=202) |
| 아라베스크 (Op. 100 No. 2) | J. F. F. Burgmüller (1806–1874) | Bas Wassink, 2013 | [id 203](https://www.mutopiaproject.org/cgibin/piece-info.cgi?id=203) |
| 소나티네 Op. 36 No. 1 | M. Clementi (1752–1832) | Brian D. Rude, 2016 | [id 804](https://www.mutopiaproject.org/cgibin/piece-info.cgi?id=804) |
| 엘리제를 위하여 (WoO 59) | L. van Beethoven (1770–1827) | Stelios Samelis, 2015 | [id 931](https://www.mutopiaproject.org/cgibin/piece-info.cgi?id=931) |
| 낯선 나라와 사람들 (어린이 정경 Op. 15 No. 1) | R. Schumann (1810–1856) | Ying-Chun Liu, 2006 | [id 354](https://www.mutopiaproject.org/cgibin/piece-info.cgi?id=354) |

- `web/img/example-before.png`와 첫 화면의 예시는 「미뉴에트 G장조」의 첫 두 마디다.
- BWV Anh.(부록) 번호 곡은 작곡가에 대해 의문이 제기된 곡이다.
- 곡을 추가할 때는 Mutopia 곡 정보 페이지와 PDF 안의 문구에서 라이선스를 곡마다 확인한다 (Mutopia에는 CC-BY 등 다른 라이선스의 곡도 있다).
- `samples/test1.ly`, `samples/test1.pdf`, `samples/preview.png`는 이 프로젝트에서 직접 만든 테스트 악보다.
- `samples/public/clementi-op36-1-scan.pdf`는 스캔 악보 시험용이다. 클레멘티 「소나티네 Op.36 No.1」 1904년판(Schirmer's Library) 스캔의 5~7쪽으로, [Internet Archive](https://archive.org/details/clementiop36sixs811unse)에 Public Domain Mark 1.0으로 공개되어 있다. 전 주인이 남긴 연필·펜 표시가 그대로 있다.

## 3. 악보 인식 · Audiveris (AGPL-3.0)

- https://github.com/Audiveris/audiveris
- 이 저장소에 **포함하지 않는다.** 별도로 설치해서, 수정하지 않은 채 명령어로만 실행한다.
- Audiveris를 수정하거나 이 프로젝트와 함께 배포(예: 공개 Docker 이미지)하게 되면, 그 소스와 라이선스를 AGPL-3.0에 맞게 제공해야 한다.

## 4. Python 패키지 (`requirements.txt`)

| 패키지 | 라이선스 |
|---|---|
| [PyMuPDF](https://github.com/pymupdf/PyMuPDF) 1.28.2 | **AGPL-3.0** (또는 Artifex 상용 라이선스). 이 때문에 이 프로젝트도 AGPL-3.0이다 |
| [FastAPI](https://github.com/fastapi/fastapi) 0.168.0 | MIT |
| [Uvicorn](https://github.com/encode/uvicorn) 0.56.0 | BSD-3-Clause |
| [python-multipart](https://github.com/Kludex/python-multipart) 0.0.34 | Apache-2.0 |
| [NumPy](https://numpy.org/) 2.5.5 | BSD-3-Clause 등 |

이 패키지들이 설치하는 다른 패키지(Starlette, Pydantic, AnyIO, Click, h11 등)도 MIT, BSD 계열이다.
설치된 패키지의 라이선스는 `pip show 패키지이름`으로 확인할 수 있다.

## 5. 개발에만 쓰는 도구 (저장소에 포함하지 않음)

- [LilyPond](https://lilypond.org/): `samples/test1.ly`로 테스트 악보를 만들 때 썼다.

## 6. 화면 요소

- 이모지(🎹 💡 🎁 등)는 사용자 기기의 글꼴로 보인다. 이 프로젝트에 이모지 파일은 없다.
- 로고와 해/달 아이콘은 이 프로젝트에서 작성한 간단한 SVG 도형이다.
