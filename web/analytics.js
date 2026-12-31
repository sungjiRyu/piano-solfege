// 이용 통계 (Google Analytics). 사용자가 허용한 뒤에만 Google 코드를 불러온다.
// 악보 내용과 파일 이름은 보내지 않는다. track()에 파일 이름이나 오류 문구를 넣지 말 것.
// 서버에 GA_MEASUREMENT_ID가 없으면 (내 컴퓨터 등) 안내도 뜨지 않고 아무것도 보내지 않는다.
const Analytics = (() => {
  const KEY = "analytics";  // "yes" | "no"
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

  function choose(yes) {
    try { localStorage.setItem(KEY, yes ? "yes" : "no"); } catch { /* 저장이 막힌 브라우저면 이번에만 */ }
    document.querySelector("#consent").hidden = true;
    yes ? load() : stop();
  }

  return {
    init(measurementId) {
      if (!measurementId) return;
      id = measurementId;
      const bar = document.querySelector("#consent");
      document.querySelector("#consent-yes").addEventListener("click", () => choose(true));
      document.querySelector("#consent-no").addEventListener("click", () => choose(false));
      const settings = document.querySelector("#consent-open");
      settings.hidden = false;
      settings.addEventListener("click", () => { bar.hidden = false; document.querySelector("#consent-yes").focus(); });
      if (saved() === "yes") load();
      else if (saved() !== "no") bar.hidden = false;
    },
    track(name, params = {}) {
      if (loaded && !window[`ga-disable-${id}`]) gtag("event", name, params);
    },
  };
})();
