// 店のページ：地図・ここから何分・近くの施設（OpenStreetMapから今読む）
(function () {
  const S = window.SHOP, EN = window.LANG === "en";
  const esc = (s) => String(s || "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
  function dist(a, b, c, d) { const dy = (a - c) * 111000, dx = (b - d) * 111000 * Math.cos(a * Math.PI / 180); return Math.hypot(dx, dy); }
  const fmt = (m) => m < 1000 ? `${Math.round(m / 10) * 10}m` : `${(m / 1000).toFixed(1)}km`;
  const wmin = (m) => Math.max(1, Math.round(m * 1.25 / 80));
  const walk = (la, lo) => `https://www.google.com/maps/dir/?api=1&destination=${la},${lo}&travelmode=walking`;
  let map;
  window.addEventListener("load", () => {
    if (!window.L) return;
    map = L.map("map").setView([S.lat, S.lng], 16);
    L.tileLayer("https://cyberjapandata.gsi.go.jp/xyz/pale/{z}/{x}/{y}.png", { maxZoom: 18, attribution: '<a href="https://maps.gsi.go.jp/development/ichiran.html" target="_blank">国土地理院</a>' }).addTo(map);
    L.circleMarker([S.lat, S.lng], { radius: 10, color: "#fff", weight: 3, fillColor: "#ff3d7f", fillOpacity: 1 }).addTo(map).bindPopup(esc(S.name)).openPopup();
    try { const me = JSON.parse(sessionStorage.getItem("me") || "null"); if (me) show(me); } catch (e) {}
  });
  function show(me) {
    const d = dist(me[0], me[1], S.lat, S.lng);
    document.getElementById("here").innerHTML = `📍 ${EN ? "From you:" : "今いる場所から"} <b>${EN ? wmin(d) + " min walk" : "徒歩約" + wmin(d) + "分"}</b>（${fmt(d)}）`;
    if (map) L.circleMarker(me, { radius: 8, color: "#fff", weight: 3, fillColor: "#11a39b", fillOpacity: 1 }).addTo(map);
  }
  window.here = function () {
    navigator.geolocation && navigator.geolocation.getCurrentPosition((p) => {
      const me = [p.coords.latitude, p.coords.longitude];
      try { sessionStorage.setItem("me", JSON.stringify(me)); } catch (e) {}
      show(me);
    }, () => { document.getElementById("here").textContent = EN ? "Could not get your location." : "現在地が取れませんでした。"; });
  };
})();
