// Fixed HUD (basis 1280x720). DOM is built once; update() only changes text and a few styles.
// Positions are identical for keyboard and controller; only the hint bar changes.

// Rect (stage px) where the drone camera is rendered under the transparent PIP panel.
import { createMinimap } from './minimap.js';
import { HOT_S } from './parcelpick.js';
import { PHYS } from './config.js';
import { esc } from './ui.js';
import { homeReserve, flightLeftS, rotorPanel, loadPanel, speedCapText, mmss } from './dronepanel.js';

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
    <div id="telem" class="panel"><h2>Drone</h2>
      <div class="dp">
        <div class="dp-rot"><svg viewBox="0 0 100 100" aria-label="Baling-baling">
          <line x1="24" y1="24" x2="76" y2="76" class="arm"/><line x1="76" y1="24" x2="24" y2="76" class="arm"/>
          <rect x="39" y="38" width="22" height="26" rx="5" class="body"/><polygon points="50,30 44,39 56,39" class="nose"/>
          ${[[24, 24], [76, 24], [24, 76], [76, 76]].map(([x, y], i) => `<g id="rt${i}"><circle cx="${x}" cy="${y}" r="20" class="ring"/><path d="M${x - 9} ${y - 9}L${x + 9} ${y + 9}M${x + 9} ${y - 9}L${x - 9} ${y + 9}" class="x"/><text x="${x}" y="${y + 4}">100</text></g>`).join('')}
          <path id="rt-pull" d="" class="pull"/></svg></div>
        <div class="dp-r">
          <div class="dp-l">Baterai</div>
          <svg viewBox="0 0 124 26" class="bat"><rect x="1" y="1" width="114" height="24" rx="4" class="shell"/><rect x="116" y="8" width="6" height="10" rx="1" class="tip"/>
            <rect id="bat-fill" x="4" y="4" width="108" height="18" rx="2"/><line id="bat-res" x1="0" y1="-2" x2="0" y2="28"/></svg>
          <div class="row"><b id="t-bat"></b><small id="t-batleft"></small></div>
          <div class="dp-l">Kecepatan</div>
          <svg viewBox="0 0 124 50" class="spd"><path d="M10 46 A52 52 0 0 1 114 46" pathLength="100" class="track"/>
            <path id="spd-lock" d="M10 46 A52 52 0 0 1 114 46" pathLength="100" class="lock"/><path id="spd-arc" d="M10 46 A52 52 0 0 1 114 46" pathLength="100" class="val"/>
            <text id="t-spd" x="62" y="44"></text></svg>
          <div id="t-cap" class="dp-sub"></div>
        </div>
      </div>
      <div id="t-lift" class="dp-sub"></div>
      <div class="dp-foot"><span>ALT <b id="t-alt"></b></span><span>ANGIN <b id="t-wa" class="warrow">↑</b> <b id="t-wind"></b></span></div></div>
    <div id="loadp" class="panel"></div>
    <div id="rotorwarn" class="panel"></div>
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
    alt: $('t-alt'), spd: $('t-spd'), bat: $('t-bat'), batLeft: $('t-batleft'), batFill: $('bat-fill'), batRes: $('bat-res'), spdArc: $('spd-arc'), spdLock: $('spd-lock'), cap: $('t-cap'), lift: $('t-lift'), pull: $('rt-pull'), rotors: [0, 1, 2, 3].map((i) => $('rt' + i)), loadp: $('loadp'), rotorwarn: $('rotorwarn'), wind: $('t-wind'), warrow: $('t-wa'), main: $('g-main'), bar: $('g-bar'),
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
  let lastDmg = '', lastLoad = '', lastRotorWarn = '', lastBat = '', lastSpd = '';
  let lastBadges = '';

  // Panel drone (dronepanel.js menghitung angkanya): baling-baling dari atas, sel baterai dengan garis batas pulang,
  // busur kecepatan dengan bagian yang terkunci oleh kerusakan; lalu panel beban misi dan peringatan baling patah.
  function drawDrone(s, t) {
    const rp = s.damage ? rotorPanel(s.damage) : null;
    if (rp) {
      const key = rp.health.map((h) => Math.round(h * 100)).join() + rp.pull;
      if (key !== lastDmg) {
        lastDmg = key;
        rp.states.forEach((st, i) => {
          const g = el.rotors[i];
          g.setAttribute('class', 'rot ' + st);
          g.querySelector('text').textContent = st === 'broken' ? '' : String(Math.round(rp.health[i] * 100));
        });
        const dir = { kanan: 'M62 51 H94', kiri: 'M38 51 H6', depan: 'M50 30 V4', belakang: 'M50 64 V96' }[rp.pull];
        el.pull.setAttribute('d', dir ? dir + (rp.pull === 'kanan' ? 'M88 46 L94 51 L88 56' : rp.pull === 'kiri' ? 'M12 46 L6 51 L12 56' : rp.pull === 'depan' ? 'M45 10 L50 4 L55 10' : 'M45 90 L50 96 L55 90') : '');
        el.lift.textContent = `angkat ${Math.round(rp.lift * 100)}%` + (rp.pull ? ` · tertarik ke ${rp.pull}` : '') + (rp.spin ? ' · berputar' : '');
        el.lift.className = 'dp-sub ' + rp.level;
        const w = rp.broken ? `Baling-baling patah (${rp.broken}): daya angkat ${Math.round(rp.lift * 100)}%. Segera mendarat` : '';
        if (w !== lastRotorWarn) { lastRotorWarn = w; el.rotorwarn.textContent = w; el.rotorwarn.style.display = w ? 'block' : 'none'; }
      }
    }
    const sc = speedCapText(s.damage ? s.damage.fx.speedScale : 1, s.load), cap = sc.cap;
    const pos = t.pos || [0, 0, 0], payload = s.payloadKg || 0, mul = s.damage ? s.damage.fx.drainMul : 1;
    const reserve = homeReserve(pos, s.batteryCfg, payload, mul, cap);
    const level = s.battery, bk = `${Math.round(level)}|${Math.round(reserve)}|${payload}|${mul}`;
    if (bk !== lastBat) {
      lastBat = bk;
      const cls = level <= reserve ? 'crit' : level < Math.max(30, reserve + 10) ? 'low' : 'ok';
      el.batFill.setAttribute('width', String(Math.max(0, Math.min(1, level / 100)) * 108));
      el.batFill.setAttribute('class', cls);
      const rx = 4 + 108 * reserve / 100;
      el.batRes.setAttribute('x1', rx.toFixed(1)); el.batRes.setAttribute('x2', rx.toFixed(1));
      el.bat.textContent = `${Math.round(level)}%`;
      el.bat.className = cls;
      el.batLeft.textContent = cls === 'crit' ? 'pulang sekarang' : `~${mmss(flightLeftS(level, s.batteryCfg, payload, mul))} lagi`;
      el.batLeft.className = cls;
    }
    const sk = `${t.speed.toFixed(1)}|${cap.toFixed(1)}|${sc.why.join()}`;
    if (sk !== lastSpd) {
      lastSpd = sk;
      const v = Math.min(1, t.speed / PHYS.maxSpeed) * 100, c = Math.min(1, cap / PHYS.maxSpeed) * 100;
      el.spdArc.style.strokeDasharray = `${v.toFixed(1)} 100`;
      el.spdLock.style.strokeDasharray = `${(100 - c).toFixed(1)} 100`;
      el.spdLock.style.strokeDashoffset = `${(-c).toFixed(1)}`;
      el.spd.textContent = t.speed.toFixed(1);
      el.cap.textContent = sc.why.length ? `m/s · batas ${cap.toFixed(1)} (${sc.why.join(', ')})` : `m/s · batas ${PHYS.maxSpeed}`;
      el.cap.className = 'dp-sub' + (sc.why.includes('baling rusak') || sc.why.includes('baterai lemah') ? ' warn' : '');
    }
    drawLoad(loadPanel(s.run, pos, t.speed, s.yawRate || 0), s);
  }

  function drawLoad(p, s) {
    let key = '', html = '';
    if (p && p.kind === 'tank') {
      key = `t${Math.round(p.liters)}|${p.spraying}|${p.pad}|${s.load ? s.load.kg.toFixed(1) : 0}`;
      const lvl = Math.round(p.share * 40);
      html = `<h2>Tangki air</h2><div class="lp"><svg viewBox="0 0 40 52" class="tank"><rect x="1" y="1" width="38" height="50" rx="7" class="shell"/>
        <rect x="4" y="${48 - lvl}" width="32" height="${lvl}" rx="4" class="water${p.share < 0.15 ? ' low' : ''}"/></svg>
        <div><b>${Math.round(p.liters)} L</b><small>dari ${p.capacity} L · ${(s.load ? s.load.kg : 0).toFixed(1)} kg</small>
        <small class="${p.spraying ? 'on' : ''}">${p.pad ? p.pad + ' di H…' : p.spraying ? `menyemprot ${p.flow} L/s` : `cukup ~${Math.floor(p.sprayLeftS)} s semprot`}</small></div></div>`;
    } else if (p && p.kind === 'parcel') {
      key = `p${p.states.join()}|${p.kg}`;
      html = `<h2>Paket</h2><div class="lp"><svg viewBox="0 0 40 52" class="crate"><rect x="8" y="1" width="24" height="6" rx="2" class="hook"/>
        ${p.carrying ? '<line x1="20" y1="7" x2="20" y2="20" class="rope"/><rect x="7" y="20" width="26" height="24" rx="2" class="box"/><rect x="18" y="20" width="4" height="24" class="tape"/>' : '<line x1="20" y1="7" x2="20" y2="14" class="rope"/>'}</svg>
        <div><b>${p.carrying ? `${p.kg} kg` : 'kait kosong'}</b><small>${p.carrying ? `paket ${p.index + 1} · ke ${esc(p.dropName)}` : p.states.every((x) => x === 'done') ? 'semua terkirim' : `ambil paket ${p.index + 1}`}</small>
        <span class="pk">${p.states.map((x) => `<i class="${x}"></i>`).join('')}</span></div></div>`;
    } else if (p && p.kind === 'facade') {
      const d = Math.min(15, p.dist), pos = (d / 15) * 100;
      key = `f${p.dist.toFixed(1)}|${p.sharp}`;
      html = `<h2>Jarak ke fasad</h2><div class="fb"><span class="band" style="left:${(p.min / 15) * 100}%;width:${((p.max - p.min) / 15) * 100}%"></span><span class="mk" style="left:${pos.toFixed(1)}%"></span></div>
        <div class="fl"><span>0</span><span>${p.min}–${p.max} m aman</span><span>15+</span></div>
        <div class="row"><b class="${p.band}">${p.dist > 99 ? '>99' : p.dist.toFixed(1)} m</b><small class="${p.sharp ? 'ok' : 'low'}">${p.sharp ? 'kamera tajam' : 'kamera goyang'}</small></div>`;
    }
    if (key === lastLoad) return;
    lastLoad = key;
    el.loadp.style.display = html ? 'block' : 'none';
    el.loadp.innerHTML = html;
  }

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
      // Angin: kecepatan saat ini (dengan hembusan); panah = arah tiupan relatif terhadap hidung drone (↑ = searah maju).
      const wv = s.windVel ? Math.hypot(s.windVel[0], s.windVel[1]) : 0;
      put(el.wind, s.wind && s.wind.speed >= 0.3 ? `${wv.toFixed(1)} m/s` : 'tenang');
      const rel = s.wind ? Math.round((((s.wind.dir - t.yaw) % 360) + 360) % 360 / 5) * 5 : 0;
      if (rel !== lastWindRel) { lastWindRel = rel; el.warrow.style.transform = `rotate(${rel}deg)`; }
      el.wind.classList.toggle('low', !!s.wind && s.wind.speed >= 8);
      drawDrone(s, t);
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
