// Fixed HUD (basis 1280x720). DOM is built once; update() only changes text and a few styles.
// Positions are identical for keyboard and controller; only the hint bar changes.

// Rect (stage px) where the drone camera is rendered under the transparent PIP panel.
import { createMinimap } from './minimap.js';
import { HOT_S } from './parcelpick.js';

export const PIP_VIEW = { x: 954, y: 468, w: 254, h: 140 };

const ACTION_LABELS = {
  photo: 'Foto', record: 'Rekam', mark: 'Tandai', pickup_drop: 'Ambil / lepas', thermal: 'Mode panas',
  gimbal_reset: 'Kamera lurus', gimbal_cycle: 'Sudut kamera', zoom_in: 'Zoom masuk', zoom_out: 'Zoom keluar', zoom_cycle: 'Zoom', camera_next: 'Kamera berikutnya', camera_prev: 'Kamera sebelumnya', command: 'Perintah teks',
  panel_ai: 'Panel AI', add_object: 'Tambah objek', pause: 'Jeda', spray: 'Semprot',
};
export const actionLabel = (name) => ACTION_LABELS[name] || name;

// Flight modes as the pilot reads them (the sim keeps its English ids).
const MODE_LABEL = { landed: 'Di darat', takeoff: 'Lepas landas', flying: 'Terbang', landing: 'Mendarat', crashed: 'Jatuh' };

function fmtTime(sec) {
  const s = Math.floor(sec);
  return `${String(Math.floor(s / 60)).padStart(2, '0')}:${String(s % 60).padStart(2, '0')}`;
}

export function createHud(root, config) {
  const put = (node, text) => { if (node.textContent !== text) node.textContent = text; };
  root.innerHTML = `
    <div id="telem" class="panel"><h2>Telemetri</h2>
      <div class="row mono"><span>ALT</span><span id="t-alt"></span></div>
      <div class="row mono"><span>SPD</span><span id="t-spd"></span></div>
      <div class="row mono"><span>BAT</span><span id="t-bat"></span></div>
      <div class="row mono"><span>ANGIN</span><span><b id="t-wa" class="warrow">↑</b> <span id="t-wind"></span></span></div>
      <div class="row"><span>Baling</span><span id="t-dmg" class="dmg"></span></div></div>
    <div id="goal" class="panel"><h1 id="g-title">Latihan terbang</h1>
      <div class="big" id="g-main"></div><div class="bar"><i id="g-bar"></i></div>
      <div id="g-cd" class="cd mono" hidden><span id="g-cd-l"></span><b id="g-cd-t"></b></div>
      <div class="meta mono"><span id="g-time"></span><span id="g-hit"></span><span id="g-mode"></span></div></div>
    <div id="status" class="panel"><h2>Status</h2>
      <div class="row"><span>Gateway</span><span id="s-gw" class="muted">...</span></div>
      <div class="row"><span>AI</span><span id="s-ai" class="muted">...</span></div>
      <div class="row"><span>Kontrol</span><span id="s-ctl"></span></div>
      <div class="row"><span>FPS</span><span class="mono" id="s-fps"></span></div></div>
    <div id="minimap" class="panel"><canvas id="mm" width="296" height="296"></canvas></div>
    <div id="pip" class="panel"><div class="hole"><div id="det-pip" class="det"></div></div><div class="tag">Kamera drone<span id="zoomtag"></span></div></div>
    <div id="det-fs" class="det"></div>
    <div id="zoomfs" class="panel"></div>
    <div id="side" class="panel"><h2>Asisten AI</h2><div id="side-rows"></div><p class="muted">Belum terhubung ke server AI (Fase 4). Tombol 1-4 mengganti pilihan.</p></div>
    <div id="hint" class="panel"></div>
    <div id="altwarn" class="panel"></div>
    <div id="firewarn" class="panel"></div>
    <div id="waterwarn" class="panel"></div>
    <div id="badges"></div>
    <div id="flash"></div>
    <div id="toast" class="panel"></div>
    <div id="hold"><b>Tahan</b></div>
    <pre id="dbg" class="panel mono"></pre>`;
  const $ = (id) => root.querySelector('#' + id);
  const el = {
    alt: $('t-alt'), spd: $('t-spd'), bat: $('t-bat'), wind: $('t-wind'), warrow: $('t-wa'), dmg: $('t-dmg'), main: $('g-main'), bar: $('g-bar'),
    time: $('g-time'), cd: $('g-cd'), cdL: $('g-cd-l'), cdT: $('g-cd-t'), hit: $('g-hit'), mode: $('g-mode'), ctl: $('s-ctl'), fps: $('s-fps'),
    title: $('g-title'), gw: $('s-gw'), ai: $('s-ai'), side: $('side'), sideRows: $('side-rows'),
    hint: $('hint'), toast: $('toast'), hold: $('hold'), dbg: $('dbg'), badges: $('badges'), zoomtag: $('zoomtag'), zoomfs: $('zoomfs'), altwarn: $('altwarn'), firewarn: $('firewarn'), waterwarn: $('waterwarn'), flash: $('flash'),
  };

  // Minimap (minimap.js): north up, route to the next goal, redrawn in update().
  const minimap = createMinimap($('mm'));
  minimap.setWorld(config);

  let toastUntil = 0;
  let lastAlt = '', lastFire = '', lastWater = '', lastWindRel = -1;
  let pipOn = true;
  let lastZoom = '', lastZoomFull = null;
  const pipEl = root.querySelector('#pip');
  const detLayers = { pip: $('det-pip'), fs: $('det-fs') };
  let detTimer = 0;
  let lastHold = -1;
  let lastMode = '';
  let lastDmg = '';
  let lastBadges = '';

  function setHints(h) {
    const item = ([k, l]) => {
      const ks = (Array.isArray(k) ? k : [k]).map((x) => `<span class="key">${x}</span>`).join('');
      return `<span class="item">${ks}<span>${l}</span></span>`;
    };
    el.hint.innerHTML = h.left.map(item).join('') + '<span class="sp"></span>' + h.right.map(item).join('');
  }

  return {
    setHints,
    // New world (mission start): redraw the static minimap layer.
    setWorld: minimap.setWorld,
    addMapBox: minimap.addMapBox,
    // Badges (REC, thermal, spraying) and the photo flash.
    setBadges(b) {
      const key = `${b.rec ? 1 : 0}${b.thermal ? 1 : 0}${b.spray ? 1 : 0}`;
      if (key === lastBadges) return;
      lastBadges = key;
      el.badges.innerHTML = (b.rec ? '<b class="rec">● REC</b>' : '') + (b.thermal ? '<b class="thermal">MODE PANAS</b>' : '') + (b.spray ? '<b class="spray">MENYEMPROT</b>' : '');
    },
    // Peringatan batas ketinggian: null = aman; {t, grace, fail} = detik di atas batas.
    setAltWarn(w) {
      let key = '';
      if (w) key = w.t <= w.grace ? `w${Math.ceil(w.grace - w.t)}` : `d${Math.floor(w.fail - w.t)}`;
      if (key === lastAlt) return;
      lastAlt = key;
      el.altwarn.style.display = w ? 'block' : 'none';
      if (!w) return;
      const danger = w.t > w.grace;
      el.altwarn.classList.toggle('danger', danger);
      el.altwarn.textContent = danger
        ? `Motor dan baterai rusak. Turun sekarang! Drone gagal dalam ${Math.max(0, Math.floor(w.fail - w.t))} detik`
        : `Di atas batas ketinggian. Turun dalam ${Math.ceil(w.grace - w.t)} detik`;
    },
    // Peringatan api: null = aman; {near, level} = jarak ke inti api (m) dan tingkat panas 0..1.
    setFireWarn(w) {
      const key = !w ? '' : w.level > 0 ? 'hot' : `n${Math.ceil(w.near)}`;
      if (key === lastFire) return;
      lastFire = key;
      el.firewarn.style.display = w ? 'block' : 'none';
      if (!w) return;
      const hot = w.level > 0;
      el.firewarn.classList.toggle('danger', hot);
      el.firewarn.textContent = hot ? 'Terkena panas api! Drone rusak. Menjauh sekarang' : `Terlalu dekat api (${Math.ceil(w.near)} m). Menjauh`;
    },
    // Air: w = null | { h: tinggi di atas air (m), wet: bagian terendam ('baling-baling', 'kamera') atau '' }.
    setWaterWarn(w) {
      const key = !w ? '' : w.wet ? `w${w.wet}` : `h${Math.ceil(w.h)}`;
      if (key === lastWater) return;
      lastWater = key;
      el.waterwarn.style.display = w ? 'block' : 'none';
      if (!w) return;
      el.waterwarn.classList.toggle('danger', !!w.wet);
      el.waterwarn.textContent = w.wet ? `${w.wet} kena air! Naik sekarang` : `Di atas air (${Math.ceil(w.h)} m). Jangan turun lebih rendah`;
    },
    // Sudut gimbal dan zoom kamera drone: di label popup, dan di atas layar saat layar penuh (mode kamera depan).
    setZoom(z, full, pitch = -10, roll = 0) {
      const zt = z > 1.02 ? `${z.toFixed(1).replace(/\.0$/, '')}x` : '';
      const pt = `${Math.round(pitch)}°`.replace('-', '−');
      const rt = Math.round(roll) ? ` · ${Math.round(roll) > 0 ? '↻' : '↺'}${Math.abs(Math.round(roll))}°` : '';
      const t = `${pt}${rt}${zt ? ` · ${zt}` : ''}`;
      if (t === lastZoom && full === lastZoomFull) return;
      lastZoom = t; lastZoomFull = full;
      el.zoomtag.textContent = ` · ${t}`;
      el.zoomfs.textContent = `Kamera ${t}`;
      el.zoomfs.style.display = full ? 'block' : 'none';
    },
    // Popup kamera drone disembunyikan di mode kamera depan (layar penuh sudah gambar kamera itu).
    setPipVisible(on) {
      if (on === pipOn) return;
      pipOn = on;
      pipEl.style.visibility = on ? '' : 'hidden';
    },
    // Kotak dari detektor peran C (detector.js detectBoxes) di atas gambar kamera drone: di popup, atau di layar
    // penuh saat mode kamera depan. Hilang sendiri setelah ms. Label dari server ditulis sebagai teks, bukan HTML.
    showDetections(boxes, full, ms) {
      clearTimeout(detTimer);
      for (const k of ['pip', 'fs']) detLayers[k].replaceChildren();
      const layer = full ? detLayers.fs : detLayers.pip;
      for (const b of boxes) {
        const box = document.createElement('i');
        box.style.cssText = `left:${b.left}%;top:${b.top}%;width:${b.width}%;height:${b.height}%`;
        const tag = document.createElement('b');
        tag.textContent = `${b.label} ${Math.round(b.score * 100)}%`;
        box.append(tag);
        layer.append(box);
      }
      if (boxes.length) detTimer = setTimeout(() => layer.replaceChildren(), ms);
    },
    flash() { el.flash.classList.remove('go'); void el.flash.offsetWidth; el.flash.classList.add('go'); },
    // HUD size (graphics setting): shrinks the whole layer toward the center, so it never leaves the screen.
    setScale(s) { root.style.transform = `scale(${s})`; root.style.transformOrigin = 'center'; },
    setVisible(on) { root.style.visibility = on ? 'visible' : 'hidden'; },
    setTitle(t) { el.title.textContent = t; },
    setGateway(text) { el.gw.textContent = text; },
    setAi(text) { el.ai.textContent = text; },
    // Side panel (Tab). items: [{label, on}] -> rows "1 Label  ON/OFF"
    setPanel(open, items) {
      el.side.style.display = open ? 'block' : 'none';
      if (!open) return;
      el.sideRows.innerHTML = items.map((it, i) =>
        `<div class="row"><span><span class="key">${i + 1}</span> ${it.label}</span><b>${it.on ? 'ON' : 'OFF'}</b></div>`).join('');
    },
    setDebug(text) {
      el.dbg.style.display = text ? 'block' : 'none';
      if (text) el.dbg.textContent = text;
    },
    toast(text, now) {
      el.toast.textContent = text;
      el.toast.style.opacity = '1';
      toastUntil = now + 1800;
    },
    // cheap: runs every frame, writes the DOM only when the value changes
    setHold(p) {
      const q = Math.round(p * 20);
      if (q === lastHold) return;
      lastHold = q;
      el.hold.style.display = q > 0 ? 'flex' : 'none';
      el.hold.style.background = `conic-gradient(#ff8a1f ${p * 100}%, rgba(255,255,255,0.2) 0)`;
    },
    // runs ~10 times per second
    // `put` writes a text only when it changed, so the browser does not redo layout 10 times a second for nothing.
    update(s, now) {
      const t = s.tel;
      put(el.alt, `${t.alt.toFixed(1)} m`);
      put(el.spd, `${t.speed.toFixed(1)} m/s`);
      // Angin: kecepatan saat ini (dengan hembusan); panah = arah tiupan relatif terhadap hidung drone (↑ = searah maju).
      const wv = s.windVel ? Math.hypot(s.windVel[0], s.windVel[1]) : 0;
      put(el.wind, s.wind && s.wind.speed >= 0.3 ? `${wv.toFixed(1)} m/s` : 'tenang');
      const rel = s.wind ? Math.round((((s.wind.dir - t.yaw) % 360) + 360) % 360 / 5) * 5 : 0;
      if (rel !== lastWindRel) { lastWindRel = rel; el.warrow.style.transform = `rotate(${rel}deg)`; }
      el.wind.classList.toggle('low', !!s.wind && s.wind.speed >= 8);
      put(el.bat, `${Math.round(s.battery)}%`);
      const bc = s.battery < 15 ? 'crit' : s.battery < 30 ? 'low' : '';
      if (el.bat.className !== bc) el.bat.className = bc;
      if (s.rotors) { // 4 squares (FL FR / RL RR), colour by health; rewritten only when a value changed
        const key = s.rotors.map((h) => Math.round(h * 10)).join();
        if (key !== lastDmg) {
          lastDmg = key;
          el.dmg.innerHTML = s.rotors.map((h) => `<i style="background:${h > 0.65 ? '#3ccf8e' : h > 0.05 ? '#ffc247' : '#ff5a4e'}" title="${Math.round(h * 100)}%"></i>`).join('');
        }
      }
      put(el.main, s.goalText);
      el.main.style.fontSize = s.goalText.length > 70 ? '15px' : s.goalText.length > 40 ? '18px' : '';
      el.bar.style.width = `${s.progress * 100}%`;
      put(el.time, `Waktu ${fmtTime(s.flightTime)}`);
      // M4 countdown of the current leg: red in the last 10 s, then counts up how late it is.
      const leg = s.run && s.run.leg;
      el.cd.hidden = !leg;
      if (leg) {
        const late = leg.left_s < 0, sec = late ? Math.floor(-leg.left_s) : Math.ceil(leg.left_s);
        put(el.cdL, late ? 'Terlambat' : leg.kind === 'pickup' ? 'Sisa waktu ke titik ambil' : 'Sisa waktu ke zona antar');
        put(el.cdT, `${late ? '+' : ''}${fmtTime(Math.max(0, sec))}`);
        const c = late ? 'cd mono late' : leg.left_s <= HOT_S ? 'cd mono hot' : 'cd mono';
        if (el.cd.className !== c) el.cd.className = c;
      }
      put(el.hit, `Tabrakan ${s.collisions}`);
      if (t.mode !== lastMode) { lastMode = t.mode; el.mode.textContent = MODE_LABEL[t.mode] || t.mode; }
      put(el.ctl, s.deviceLabel);
      put(el.fps, `${s.fps.toFixed(0)} (${s.ms.toFixed(1)} ms)${s.quality ? ` · ${s.quality}` : ''}`);
      if (now > toastUntil) el.toast.style.opacity = '0';

      minimap.update(s);
    },
  };
}
