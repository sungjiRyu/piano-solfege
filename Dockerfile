# 계이름 악보 서버 이미지 (x86-64 전용: Audiveris 공식 리눅스 배포판이 x86만 있다)
#   만들기: docker build --platform linux/amd64 -t piano-solfege .
#   실행:   docker run --rm --platform linux/amd64 -m 4g -p 8080:8080 piano-solfege

# ---- Audiveris 내려받기 ----
FROM ubuntu:24.04 AS audiveris
ARG AUDIVERIS_VERSION=5.11.0
ARG AUDIVERIS_SHA256=f20113aaa33b3149ec8d6a09b2a7963360e65fafd92d69389987a85bbc3ec7a3
# 자바가 쓰는 최대 메모리. 원래 값 8G는 4GB 서버에서 컨테이너째 강제 종료될 수 있어서 낮춘다
ARG AUDIVERIS_XMX=2500m
RUN apt-get update && apt-get install -y --no-install-recommends ca-certificates curl
RUN curl -fsSL -o /tmp/a.deb "https://github.com/Audiveris/audiveris/releases/download/${AUDIVERIS_VERSION}/Audiveris-${AUDIVERIS_VERSION}-ubuntu24.04-x86_64.deb" \
 && echo "${AUDIVERIS_SHA256}  /tmp/a.deb" | sha256sum -c - \
 # 설치 스크립트는 바탕화면 메뉴 등록만 하므로 파일만 꺼낸다
 && dpkg-deb -x /tmp/a.deb /out \
 && sed -i "s/-Xmx8G/-Xmx${AUDIVERIS_XMX}/" /out/opt/audiveris/lib/app/Audiveris.cfg \
 && grep -q -- "-Xmx${AUDIVERIS_XMX}" /out/opt/audiveris/lib/app/Audiveris.cfg

# ---- 서버 ----
FROM ubuntu:24.04
# libgtk-3: Audiveris가 시작할 때 화면 배율을 물어보려고 불러온다. 화면 없이 써도 없으면 바로 종료된다 (deb의 필요 목록에는 빠져 있음)
RUN apt-get update && apt-get install -y --no-install-recommends \
      python3 python3-venv \
      fontconfig fonts-dejavu-core libfreetype6 \
      libgtk-3-0t64 libasound2t64 libbsd0 libmd0 libx11-6 libxau6 libxcb1 libxdmcp6 libxext6 libxi6 libxrender1 libxtst6 zlib1g \
 && rm -rf /var/lib/apt/lists/*
COPY --from=audiveris /out/opt/audiveris /opt/audiveris

WORKDIR /app
COPY requirements.txt .
RUN python3 -m venv /venv && /venv/bin/pip install --no-cache-dir -r requirements.txt
COPY LICENSE THIRD_PARTY_NOTICES.md ./
COPY fonts fonts
COPY piano_solfege piano_solfege
COPY server server
COPY web web

# 관리자 권한 없이 실행한다. data(업로드 임시 파일)와 logs만 쓸 수 있다
RUN useradd --create-home app && mkdir -p data logs && chown app data logs
USER app

ENV AUDIVERIS_PATH=/opt/audiveris/bin/Audiveris PYTHONUNBUFFERED=1 PORT=8080
# 요금을 지키는 하루 한도: 한 사람당 10곡, 전체 100곡 (0이면 제한 없음)
ENV DAILY_PER_IP=10 DAILY_TOTAL=100
EXPOSE 8080
# 작업 상태가 메모리에 있어서 작업자(worker)는 반드시 1개
CMD ["sh", "-c", "exec /venv/bin/uvicorn server.app:app --host 0.0.0.0 --port ${PORT}"]
