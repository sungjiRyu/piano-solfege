// 이용 통계 (Google Analytics). 화면 맨 아래의 '통계 끄기'를 누른 사람에게는 Google 코드를 불러오지 않는다.
// 악보 내용과 파일 이름은 보내지 않는다. track()에 파일 이름이나 오류 문구를 넣지 말 것.
// 서버에 GA_MEASUREMENT_ID가 없으면 (내 컴퓨터 등) 안내도 나오지 않고 아무것도 보내지 않는다.
const Analytics = (() => {
  const KEY = "analytics";  // "no"면 끈 것
  let id = "";
  let loaded = false;

  const saved = () => { try { return localStorage.getItem(KEY); } catch { return null; } };
  function gtag() { window.dataLayer.push(arguments); }  // Google 코드는 배열이 아니라 arguments를 받아야 한다

  function load() {
    window[`ga-disable-${id}`] = false;
    if (loaded) return;
    loaded = true;
    window.dataLayer = window.dataLayer || [];
    gtag("consent", "default", {
      ad_storage: "denied", ad_user_data: "denied", ad_personalization: "denied", analytics_storage: "granted",
    });
    gtag("js", new Date());
    // 탭 제목은 변환 중에 바뀌므로 고정된 이름을 보낸다
    gtag("config", id, { page_title: "계이름 악보", allow_google_signals: false, allow_ad_personalization_signals: false });
    const s = document.createElement("script");
    s.async = true;
    s.src = `https://www.googletagmanager.com/gtag/js?id=${id}`;
    document.head.appendChild(s);
  }

  function stop() {
    window[`ga-disable-${id}`] = true;
    for (const c of document.cookie.split(";")) {
      const name = c.split("=")[0].trim();
      if (!name.startsWith("_ga")) continue;
      const parts = location.hostname.split(".");
      document.cookie = `${name}=; Max-Age=0; path=/`;
      for (let i = 0; i < parts.length - 1; i++) document.cookie = `${name}=; Max-Age=0; path=/; domain=.${parts.slice(i).join(".")}`;
    }
  }

  function setOff(off) {
    try { off ? localStorage.setItem(KEY, "no") : localStorage.removeItem(KEY); } catch { /* 저장이 막힌 브라우저면 이번에만 */ }
    off ? stop() : load();
  }

  return {
    init(measurementId) {
      if (!measurementId) return;
      id = measurementId;
      let off = saved() === "no";
      const toggle = document.querySelector("#analytics-toggle");
      const paint = () => { toggle.textContent = off ? "통계 켜기" : "통계 끄기"; };
      document.querySelector("#analytics-note").hidden = false;
      toggle.addEventListener("click", () => { off = !off; setOff(off); paint(); });
      paint();
      if (!off) load();
    },
    track(name, params = {}) {
      if (loaded && !window[`ga-disable-${id}`]) gtag("event", name, params);
    },
  };
})();
