# piano-solfege 작업 규칙

피아노 악보 PDF에 한글 계이름을 달아주는 웹 서비스. 기획과 결정 사항은 `PLAN.md`에 있다.

## 실행
```bash
.venv/bin/uvicorn server.app:app --port 8000        # 웹: http://127.0.0.1:8000, 로그: 터미널 + logs/server.log
.venv/bin/python -m piano_solfege.cli 원본.pdf 출력.pdf  # 명령어로 변환
```
Audiveris(`/Applications/Audiveris.app`)가 설치되어 있어야 한다.

## git 작업 흐름
1. **기능 하나 = 브랜치 하나.** `main`에서 새 브랜치를 만들어 작업한다.
   - 브랜치 이름: `종류/짧은-설명` (예: `feat/scan-support`, `fix/m21-overlap`, `docs/readme`)
   - 종류는 아래 커밋 종류와 같다.
2. **작게 커밋한다.** 한 커밋에는 한 가지 변경만 넣는다.
3. **다 되면 PR을 만들어 `main`에 합친다.** PR 본문에는 무엇을, 왜 바꿨는지와 어떻게 확인했는지를 쓴다.
4. **`main`은 항상 돌아가는 상태**로 유지한다. `main`에 직접 커밋하지 않는다.
5. **커밋 → 푸시 → PR 만들기는 Claude가, 합치기(merge)는 사용자가** 한다.
   - 작업이 끝나고 동작을 확인하면 Claude가 PR까지 만들고 링크를 알려준다.
   - 사용자가 PR을 읽고 GitHub에서 직접 Merge한다. Claude는 merge하지 않는다.
   - merge 뒤에는 로컬 `main`을 최신으로 맞추고(`git switch main && git pull`) 다 쓴 브랜치를 지운다.

## 커밋 메시지 규칙
```
종류: 무엇을 했는지 (한글, 한 줄, 50자 안쪽)

(필요하면) 왜 바꿨는지, 어떻게 확인했는지
```

| 종류 | 언제 | 예시 |
|---|---|---|
| `feat` | 새 기능 | `feat: 스캔 악보 업로드 지원` |
| `fix` | 버그 수정 | `fix: 21마디 계이름이 왼손 음표와 겹치는 문제` |
| `refactor` | 동작은 같고 코드 구조만 정리 | `refactor: 배치 계산을 layout.py로 분리` |
| `style` | 화면 디자인, CSS | `style: 업로드 버튼 색상 변경` |
| `test` | 테스트 추가, 수정 | `test: 악보 검사 테스트 케이스 추가` |
| `docs` | 문서 (PLAN.md, README 등) | `docs: README에 실행 방법 추가` |
| `chore` | 설정, 패키지, 기타 잡일 | `chore: numpy 패키지 추가` |

- 제목은 "~함", "~ 추가", "~ 수정"처럼 짧게 끝낸다. 마침표는 쓰지 않는다.
- 여러 종류가 섞이면 커밋을 나눈다.

## 저장소에 올리지 않는 것
- `samples/private/`: 저작권이 있을 수 있는 실제 악보
- `data/`, `logs/`, `samples/out/`: 업로드 파일, 서버 로그, 인식 결과
- 새 샘플 악보는 저작권이 없는 것(퍼블릭 도메인)만 `samples/public/`에 넣는다.
