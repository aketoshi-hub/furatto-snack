// 探すページ：現在地・絞り込み・地図
(function () {
  const EN = window.LANG === "en";
  const T = EN ? {
    loading: "Loading bars…", found: (n) => `${n} bars`, near: (n, r) => `${n} bars within ${r}`, noloc: "Could not get your location. Pick a prefecture or type a city.",
    asking: "Getting your location…", walk: "🚶 Walk there", det: "Details", min: (m, d) => `${m} min walk (${d})`, none: "No bars match. Try a wider distance or fewer filters.",
    pick: "Pick a prefecture, type a city, or use your location.", karaoke: "🎤 Karaoke", en: "🌏 English OK", late: "🌙 Late", card: "💳 Cards"
  } : {
    loading: "読み込み中…", found: (n) => `${n}軒`, near: (n, r) => `${r}以内に${n}軒`, noloc: "現在地が取れませんでした。都道府県や街の名前で探してください。",
    asking: "現在地を確かめています…", walk: "🚶 歩いて行く", det: "くわしく", min: (m, d) => `徒歩約${m}分（${d}）`, none: "条件に合う店がありません。距離を広げるか、条件を減らしてください。",
    pick: "現在地ボタンを押すか、都道府県・街の名前を選んでください。", karaoke: "🎤 カラオケ", en: "🌏 英語OK", late: "🌙 深夜", card: "💳 カード"
  };
  const $ = (id) => document.getElementById(id);
  let rows = [], me = null, shown = 60, map, layer, meMark;
  const P = new URLSearchParams(location.search);
  if (P.get("q")) $("q").value = P.get("q");
  if (P.get("pref")) $("pref").value = P.get("pref");
  if (P.get("q") || P.get("pref")) $("radius").value = "0";
  if (P.get("c")) {
    me = P.get("c").split(",").map(Number);
    const r = P.get("r") || "1000", sel = $("radius");
    if (![...sel.options].some((o) => o.value === r)) sel.add(new Option(EN ? `within ${(+r / 1000).toFixed(1)} km` : `${(+r / 1000).toFixed(1)}km以内`, r));
    sel.value = r;
  }

  function dist(a, b, c, d) {
    const dy = (a - c) * 111000, dx = (b - d) * 111000 * Math.cos(a * Math.PI / 180);
    return Math.hypot(dx, dy);
  }
  const fmt = (m) => m < 1000 ? `${Math.round(m / 10) * 10}m` : `${(m / 1000).toFixed(1)}km`;
  const esc = (s) => String(s || "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));

  function filtered() {
    const q = $("q").value.trim().toLowerCase(), pref = +$("pref").value, r = +$("radius").value, price = +$("price").value;
    let need = 0;
    document.querySelectorAll("input[data-f]").forEach((c) => { if (c.checked) need |= +c.dataset.f; });
    const out = [];
    for (const s of rows) {
      if (pref && s[4] !== pref) continue;
      if (q && !(`${s[1]} ${s[5]} ${s[9]} ${s[11]} ${window.PREFS[s[4] - 1] || ""}`.toLowerCase().includes(q))) continue;
      if ((s[7] & need) !== need) continue;
      if (price && !(s[6] && s[6] <= price)) continue;
      let d = null;
      if (me) { d = dist(me[0], me[1], s[2], s[3]); if (r && d > r) continue; }
      out.push([d, s]);
    }
    if (me) out.sort((a, b) => a[0] - b[0]);
    else out.sort((a, b) => (b[1][8] ? 1 : 0) - (a[1][8] ? 1 : 0));
    return out;
  }

  function chips(s) {
    const c = [];
    if (s[10]) c.push(`<span class="chip p">💰 ${esc(s[10])}</span>`);
    if (s[7] & 1) c.push(`<span class="chip">${T.karaoke}</span>`);
    if (s[7] & 2) c.push(`<span class="chip">${T.en}</span>`);
    if (s[7] & 128) c.push(`<span class="chip">${T.late}</span>`);
    if (s[7] & 4) c.push(`<span class="chip">${T.card}</span>`);
    return c.join("");
  }

  function render() {
    const list = filtered();
    const pref = +$("pref").value, q = $("q").value.trim();
    if (!me && !pref && !q) {
      $("status").textContent = T.pick; $("list").innerHTML = ""; $("more").hidden = true; drawMap([]); return;
    }
    $("status").textContent = list.length ? (me && +$("radius").value ? T.near(list.length, fmt(+$("radius").value)) : T.found(list.length)) : T.none;
    const part = list.slice(0, shown);
    $("list").innerHTML = part.map(([d, s]) => {
      const url = EN && (s[7] & 1024) ? `/en/s/${s[0]}/` : `/s/${s[0]}/`;
      const ph = s[8] ? `<img src="${esc(s[8])}" alt="" loading="lazy">` : "🍸";
      const where = (EN ? (window.PREFS[s[4] - 1] || "") + (s[5] ? " · " + s[5] : "") : (s[5] || window.PREFS[s[4] - 1] || "")) + (s[9] ? " ・ " + s[9] : "");
      const dd = d != null ? `<div class="meta dist">${T.min(Math.max(1, Math.round(d * 1.25 / 80)), fmt(d))}</div>` : "";
      return `<div class="card"><a class="ph" href="${url}">${ph}</a><div class="bd"><h3><a href="${url}">${esc(s[1])}</a></h3>
${EN && s[11] ? `<div class="meta">${esc(s[11])}</div>` : ""}${dd}<div class="meta">${esc(where)}</div><div class="chips">${chips(s)}</div>
<div class="btns"><a class="btn" href="${url}">${T.det}</a><a class="btn walk" target="_blank" rel="noopener" href="https://www.google.com/maps/dir/?api=1&destination=${s[2]},${s[3]}&travelmode=walking">${T.walk}</a></div></div></div>`;
    }).join("");
    $("more").hidden = list.length <= shown;
    const g = document.getElementById("gmore");
    if (g) {
      const gq = me ? `https://www.google.com/maps/search/${encodeURIComponent("スナック")}/@${me[0]},${me[1]},16z`
        : `https://www.google.com/maps/search/${encodeURIComponent("スナック " + (window.PREFS[pref - 1] || "") + " " + q)}`;
      g.href = gq; g.hidden = false;
    }
    drawMap(list.slice(0, 500));
  }

  function drawMap(list) {
    if (!window.L) return;
    if (!map) {
      map = L.map("map").setView([36.2, 138.2], 5);
      L.tileLayer("https://cyberjapandata.gsi.go.jp/xyz/pale/{z}/{x}/{y}.png", { maxZoom: 18, attribution: '<a href="https://maps.gsi.go.jp/development/ichiran.html" target="_blank">国土地理院</a>' }).addTo(map);
      layer = L.layerGroup().addTo(map);
    }
    layer.clearLayers();
    const pts = [];
    for (const [, s] of list) {
      const m = L.circleMarker([s[2], s[3]], { radius: 7, color: "#fff", weight: 2, fillColor: s[7] & 1 ? "#ff3d7f" : "#6a4cc2", fillOpacity: .95 });
      m.bindPopup(`<b><a href="${EN && (s[7] & 1024) ? "/en/s/" : "/s/"}${s[0]}/">${esc(s[1])}</a></b><br>${esc(s[10] || "")}<br><a target="_blank" rel="noopener" href="https://www.google.com/maps/dir/?api=1&destination=${s[2]},${s[3]}&travelmode=walking">${T.walk}</a>`);
      layer.addLayer(m); pts.push([s[2], s[3]]);
    }
    if (me) {
      if (meMark) meMark.remove();
      meMark = L.circleMarker(me, { radius: 9, color: "#fff", weight: 3, fillColor: "#11a39b", fillOpacity: 1 }).addTo(map);
      pts.push(me);
    }
    if (pts.length) map.fitBounds(pts, { padding: [24, 24], maxZoom: 17 });
  }

  function locate() {
    if (!navigator.geolocation) { $("status").textContent = T.noloc; return; }
    $("status").textContent = T.asking;
    navigator.geolocation.getCurrentPosition((p) => {
      me = [p.coords.latitude, p.coords.longitude];
      try { sessionStorage.setItem("me", JSON.stringify(me)); } catch (e) {}
      $("pref").value = ""; $("q").value = ""; if (!+$("radius").value) $("radius").value = "1000";
      shown = 60; render();
    }, () => { $("status").textContent = T.noloc; }, { enableHighAccuracy: true, timeout: 15000, maximumAge: 60000 });
  }

  $("locate").onclick = locate;
  ["q", "pref", "radius", "price"].forEach((id) => $(id).addEventListener("input", () => { shown = 60; render(); }));
  document.querySelectorAll("input[data-f]").forEach((c) => c.addEventListener("change", () => { shown = 60; render(); }));
  $("more").onclick = () => { shown += 60; render(); };
  $("status").textContent = T.loading;
  fetch("/data/s.json").then((r) => r.json()).then((d) => {
    rows = d;
    if (!P.get("q") && !P.get("pref") && !P.get("c")) locate(); else render();
  });
})();
