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
  const CATS = [
    ["🚉 駅", "Station", '[railway=station]', 900], ["🏪 コンビニ", "Convenience store", '[shop=convenience]', 400],
    ["🏨 ホテル・宿", "Hotel", '[tourism~"^(hotel|guest_house|hostel|motel)$"]', 700], ["🍜 シメのラーメン", "Ramen", '[amenity~"^(restaurant|fast_food)$"][cuisine~"ramen|noodle"]', 500],
    ["🏧 ATM・銀行", "ATM / bank", '[amenity~"^(atm|bank)$"]', 500], ["🚕 タクシー乗り場", "Taxi stand", '[amenity=taxi]', 700],
    ["🎤 カラオケボックス", "Karaoke box", '[amenity=karaoke_box]', 500], ["♨ 銭湯・温泉", "Bathhouse", '[amenity=public_bath]', 900],
    ["👮 交番", "Police box", '[amenity=police]', 700], ["🅿 駐車場", "Parking", '[amenity=parking][name]', 400],
  ];
  const q = "[out:json][timeout:25];(" + CATS.map((c, i) => `nwr(around:${c[3]},${S.lat},${S.lng})${c[2]};`).join("") + ");out center tags 300;";
  // Overpass はサーバーが落ちていることがあるので、順に試す
  const EPS = ["https://overpass.kumi.systems/api/interpreter", "https://overpass-api.de/api/interpreter", "https://overpass.private.coffee/api/interpreter"];
  async function ask() {
    for (const u of EPS) {
      try {
        const r = await fetch(u + "?data=" + encodeURIComponent(q));
        if (r.ok) return await r.json();
      } catch (e) {}
    }
    throw new Error("overpass");
  }
  ask().then((j) => {
      const box = document.getElementById("near");
      const by = CATS.map(() => []);
      for (const el of j.elements || []) {
        const la = el.lat || (el.center && el.center.lat), lo = el.lon || (el.center && el.center.lon), t = el.tags || {};
        if (!la) continue;
        const i = CATS.findIndex((c) => {
          if (c[2].includes("railway=station")) return t.railway === "station";
          if (c[2].includes("convenience")) return t.shop === "convenience";
          if (c[2].includes("tourism")) return /^(hotel|guest_house|hostel|motel)$/.test(t.tourism || "");
          if (c[2].includes("ramen")) return /ramen|noodle/.test(t.cuisine || "");
          if (c[2].includes("atm")) return /^(atm|bank)$/.test(t.amenity || "");
          if (c[2].includes("taxi")) return t.amenity === "taxi";
          if (c[2].includes("karaoke_box")) return t.amenity === "karaoke_box";
          if (c[2].includes("public_bath")) return t.amenity === "public_bath";
          if (c[2].includes("police")) return t.amenity === "police";
          if (c[2].includes("parking")) return t.amenity === "parking";
          return false;
        });
        if (i < 0) continue;
        const name = (EN && t["name:en"]) || t.name || t.brand || t.operator || (EN ? CATS[i][1] : CATS[i][0].slice(2));
        by[i].push([dist(S.lat, S.lng, la, lo), name, la, lo]);
      }
      const html = CATS.map((c, i) => {
        const l = by[i].sort((a, b) => a[0] - b[0]).filter((x, k, arr) => k === 0 || x[1] !== arr[k - 1][1]).slice(0, 3);
        if (!l.length) return "";
        return `<div class="near-cat"><b>${EN ? c[0].slice(0, 2) + " " + c[1] : c[0]}</b><ul>` + l.map((x) =>
          `<li><a target="_blank" rel="noopener" href="${walk(x[2], x[3])}">${esc(x[1])}</a><span>${EN ? wmin(x[0]) + " min" : "徒歩" + wmin(x[0]) + "分"}</span></li>`).join("") + "</ul></div>";
      }).join("");
      box.innerHTML = html || `<p class="muted">${EN ? "No data nearby." : "近くの施設の情報がありませんでした。"}</p>`;
    }).catch(() => { document.getElementById("near").innerHTML = `<p class="muted">${EN ? "Could not load right now." : "今は読み込めませんでした。少しあとで開き直してください。"}</p>`; });
})();
