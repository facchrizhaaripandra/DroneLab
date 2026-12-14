// Command editor panel (DOM only). Tabs: Skrip, Bahasa natural. The panel does not run anything itself:
// it calls the handlers from main.js and shows the log and the active statement.
import { esc } from './ui.js';
import { SAMPLE_SCRIPT } from './dsl.js';
import { commandParts } from './gateway.js';

export function createEditor(root, h) {
  const el = document.createElement('div');
  el.id = 'editor';
  el.className = 'panel';
  el.innerHTML = `
    <div class="tabs"><button data-tab="script" class="on">Skrip</button><button data-tab="nl">Bahasa natural</button><span class="sp"></span><button data-act="close" title="Tutup (Esc)">✕</button></div>
    <div class="pane" data-pane="script">
      <textarea id="ed-src" spellcheck="false" rows="6"></textarea>
      <pre id="ed-view"></pre>
    </div>
    <div class="pane" data-pane="nl" style="display:none">
      <div class="nlrow"><input id="ed-nl" type="text" placeholder="contoh: naik 5 meter lalu foto" /><button data-act="send">Kirim</button></div>
      <p class="muted">Perintah umum diterjemahkan lokal. Sisanya dikirim ke server AI (jika ada). Hasilnya masuk ke tab Skrip untuk diperiksa sebelum dijalankan.</p>
    </div>
    <div class="btns"><button data-act="run">Jalankan</button><button data-act="step">Langkah</button><button data-act="stop">Hentikan</button><button data-act="sample">Contoh</button><button data-act="plan" title="Minta rute dari planner lewat gateway">Rencanakan jalur</button><button data-act="patch" title="Minta lajur tambalan untuk sel yang dosisnya masih kurang (dari semprotan yang sudah jatuh)" style="display:none">Tambal</button><span id="ed-parts" style="display:none"><button data-act="prev" title="Bagian sebelumnya">◀</button><span id="ed-part"></span><button data-act="next" title="Bagian berikutnya">▶</button></span></div>
    <pre id="ed-log"></pre>`;
  el.style.display = 'none';
  root.appendChild(el);
  const q = (s) => el.querySelector(s);
  const src = q('#ed-src'), view = q('#ed-view'), logEl = q('#ed-log'), nl = q('#ed-nl');
  src.value = SAMPLE_SCRIPT;
  const partsEl = q('#ed-parts'), partEl = q('#ed-part');
  const patchBtn = q('[data-act="patch"]');
  const patchTitle = patchBtn.title;
  let shownState = '', shownActive = null, open = false;
  let parts = [], part = 0; // a planned route in parts of at most 60 statements

  function showPart(i) {
    part = Math.max(0, Math.min(parts.length - 1, i));
    src.value = parts[part];
    partEl.textContent = ` Bagian ${part + 1}/${parts.length} `;
  }

  function tab(name) {
    el.querySelectorAll('.tabs [data-tab]').forEach((b) => b.classList.toggle('on', b.dataset.tab === name));
    el.querySelectorAll('.pane').forEach((p) => { p.style.display = p.dataset.pane === name ? 'block' : 'none'; });
    (name === 'nl' ? nl : src).focus();
  }

  const api = {
    get isOpen() { return open; },
    open() { open = true; el.style.display = 'block'; h.onOpen(); src.focus(); },
    close() { open = false; el.style.display = 'none'; src.blur(); nl.blur(); h.onClose(); },
    log(entry) {
      const d = document.createElement('div');
      d.className = entry.kind;
      d.textContent = entry.text;
      logEl.appendChild(d);
      while (logEl.childNodes.length > 60) logEl.removeChild(logEl.firstChild);
      logEl.scrollTop = logEl.scrollHeight;
    },
    logText(text, kind = 'info') { api.log({ text, kind }); },
    setScript(text) { src.value = text; api.setParts([]); },
    // Loads a planned route: one script, or several parts the player runs one after another.
    setParts(list) {
      parts = list.slice();
      partsEl.style.display = parts.length > 1 ? 'inline' : 'none';
      if (parts.length) { showPart(0); tab('script'); }
    },
    // Planned parts loaded in the editor (0 = none), the one shown, and whether the player changed its text.
    get partCount() { return parts.length; },
    get part() { return part; },
    get partSource() { return parts[part] || ''; },
    get partEdited() { return !parts.length || src.value !== parts[part]; },
    selectPart(i) { if (parts.length) showPart(i); },
    // Replan from the real state: "Tambal" in M3 (the dose already on the field), "Rencanakan ulang" in M4/M5
    // (contract v0.3). Hidden in missions without a replan.
    setPatchable(on, label = 'Tambal', title = patchTitle) {
      patchBtn.style.display = on ? '' : 'none';
      patchBtn.textContent = label;
      patchBtn.title = title;
    },
    // Called ~10 times per second: writes the DOM only when something changed.
    sync(state, active) {
      if (state === shownState && active === shownActive) return;
      shownState = state; shownActive = active;
      const live = state === 'running' || state === 'paused';
      src.style.display = live ? 'none' : 'block';
      view.style.display = live ? 'block' : 'none';
      if (live) {
        const t = src.value, a = active;
        view.innerHTML = a ? `${esc(t.slice(0, a.start))}<mark>${esc(t.slice(a.start, a.end))}</mark>${esc(t.slice(a.end))}` : esc(t);
      }
    },
  };

  el.addEventListener('click', (e) => {
    const b = e.target.closest('button');
    if (!b) return;
    if (b.dataset.tab) tab(b.dataset.tab);
    else if (b.dataset.act === 'close') api.close();
    else if (b.dataset.act === 'run') h.onRun(src.value);
    else if (b.dataset.act === 'step') h.onStep(src.value);
    else if (b.dataset.act === 'stop') h.onStop();
    else if (b.dataset.act === 'sample') api.setScript(SAMPLE_SCRIPT);
    else if (b.dataset.act === 'plan') h.onPlan();
    else if (b.dataset.act === 'patch') h.onPatch();
    else if (b.dataset.act === 'prev') showPart(part - 1);
    else if (b.dataset.act === 'next') showPart(part + 1);
    else if (b.dataset.act === 'send') sendNatural();
  });
  async function sendNatural() {
    const text = nl.value.trim();
    if (!text) return;
    const parts = commandParts(await h.onNatural(text));
    if (parts.length > 1) { // a planned route in parts, loaded like the "Rencanakan jalur" button
      api.setParts(parts);
      api.logText(`Rute ${parts.length} bagian. Bagian 1 dimuat. Jalankan: bagian berikutnya menyusul otomatis setelah bagian sebelumnya selesai (◀ ▶ untuk memilih sendiri).`);
    } else if (parts.length) { api.setScript(parts[0]); tab('script'); }
  }
  el.addEventListener('keydown', (e) => {
    e.stopPropagation(); // typing here must never reach the flight keys
    if (e.key === 'Escape') { e.preventDefault(); api.close(); }
    else if (e.key === 'Enter' && e.ctrlKey) { e.preventDefault(); h.onRun(src.value); }
    else if (e.key === 'Enter' && e.target === nl) { e.preventDefault(); sendNatural(); }
  });
  return api;
}
