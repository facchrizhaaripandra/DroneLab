// Default bindings and on-screen hint data. The user can change the keys in Settings (settings.js).

// action -> KeyboardEvent.code. Konsep B: satu tombol aksi misi (F) dan aksi kedua (R) yang artinya
// mengikuti misi (lihat MISSION_ACTIONS), putar drone di panah kiri/kanan, kamera di panah atas/bawah.
export const DEFAULT_KEYS = {
  forward: 'KeyW', back: 'KeyS', left: 'KeyA', right: 'KeyD',
  up: 'Space', down: 'ShiftLeft', yawLeft: 'ArrowLeft', yawRight: 'ArrowRight',
  takeoffLand: 'KeyX',   // hold
  home: 'KeyH',
  action: 'KeyF', action2: 'KeyR', // aksi misi dan aksi kedua, artinya per misi
  thermal: 'KeyT',
  command: 'Enter', panelAI: 'Tab', addObject: 'KeyB', camera: 'KeyV', pause: 'Escape',
  zoomIn: 'Equal', zoomOut: 'Minus', // juga roda mouse
  gimbalUp: 'ArrowUp', gimbalDown: 'ArrowDown', gimbalRollLeft: 'BracketLeft', gimbalRollRight: 'BracketRight', gimbalReset: 'Home', // arah kamera, drone tetap diam
};

// Saved key sets from before Konsep B (Q/E putar, F foto, G semprot, ...) are reset once to the new defaults.
export const KEY_SCHEME = 2;

// One-shot actions fired on key press (name is what the rest of the app listens for).
export const KEY_IMPULSES = {
  home: 'home', thermal: 'thermal', command: 'command', panelAI: 'panel_ai', addObject: 'add_object',
  camera: 'camera_next', pause: 'pause', zoomIn: 'zoom_in', zoomOut: 'zoom_out', gimbalReset: 'gimbal_reset',
};

// What the mission action (F / X) and the second action (R / Y) do per hint context.
// hold: true = sent as { on: true } on press and { on: false } on release (spraying).
export const MISSION_ACTIONS = {
  agri: [{ name: 'spray', label: 'Semprot (tahan)', hold: true }, null],
  delivery: [{ name: 'pickup_drop', label: 'Ambil/Lepas' }, null],
  inspeksi: [{ name: 'photo', label: 'Foto' }, { name: 'mark', label: 'Tandai' }],
  sar: [{ name: 'mark', label: 'Tandai' }, { name: 'photo', label: 'Foto' }],
  foto: [{ name: 'photo', label: 'Foto' }, { name: 'record', label: 'Rekam' }],
  freeroam: [{ name: 'photo', label: 'Foto' }, { name: 'record', label: 'Rekam' }],
  latihan: [{ name: 'photo', label: 'Foto' }, null],
};
export function missionAction(context, slot) {
  const list = MISSION_ACTIONS[context] || MISSION_ACTIONS.latihan;
  return list[slot] || null;
}

// Standard-mapping gamepad button indices.
export const PAD = {
  A: 0, B: 1, X: 2, Y: 3, LB: 4, RB: 5, LT: 6, RT: 7, BACK: 8, START: 9,
  DUP: 12, DDOWN: 13, DLEFT: 14, DRIGHT: 15,
};

// Gamepad impulses: button index -> action name. X and Y are the mission actions, LB is held as a
// camera modifier (LB + stick kanan = arah kamera, LB + stick kiri atas/bawah = zoom), see input.js.
export const PAD_IMPULSES = {
  [PAD.B]: 'home', [PAD.RB]: 'camera_next', [PAD.DLEFT]: 'camera_prev', [PAD.DRIGHT]: 'camera_next',
  [PAD.DUP]: 'gimbal_reset', [PAD.DDOWN]: 'thermal', [PAD.START]: 'pause', [PAD.BACK]: 'zoom_cycle',
};

// Button names per layout. The position is the same on both (standard mapping), only the name differs.
export const PAD_LABELS = {
  xbox: { A: 'A', B: 'B', X: 'X', Y: 'Y', LB: 'LB', RB: 'RB', LT: 'LT', RT: 'RT', START: 'Menu', BACK: 'View' },
  ps: { A: '✕', B: '○', X: '□', Y: '△', LB: 'L1', RB: 'R1', LT: 'L2', RT: 'R2', START: 'Options', BACK: 'Create' },
};
export const LAYOUTS = ['auto', 'xbox', 'ps'];
export const LAYOUT_NAMES = { auto: 'Otomatis', xbox: 'Xbox', ps: 'PlayStation' };
// Name of a pad button for the given type; text that is not a button name is returned unchanged.
export function padLabel(name, type = 'xbox') {
  const t = PAD_LABELS[type] || PAD_LABELS.xbox;
  return t[name] || name;
}

// Short on-screen label for a KeyboardEvent.code.
const NAMED = { Space: 'Spasi', Escape: 'Esc', Enter: 'Enter', Tab: 'Tab', ArrowUp: '↑', ArrowDown: '↓', ArrowLeft: '←', ArrowRight: '→', ShiftLeft: 'Shift', ShiftRight: 'Shift', ControlLeft: 'Ctrl', ControlRight: 'Ctrl', Backspace: 'Backspace', BracketLeft: '[', BracketRight: ']', Equal: '=', Minus: '-', Home: 'Home', Backquote: '`' };
export function keyLabel(code) {
  if (NAMED[code]) return NAMED[code];
  if (/^Key[A-Z]$/.test(code)) return code.slice(3);
  if (/^Digit\d$/.test(code)) return code.slice(5);
  if (/^Numpad/.test(code)) return `Num ${code.slice(6)}`;
  return code;
}

// Hints per context and device: left = terbang, right = aksi misi lalu kamera dan jeda.
// Labels are short so they fit in the 1152 px bar. Key names follow the bindings.
function kbBase(b) {
  const L = (a) => keyLabel(b[a]);
  const move = [b.forward, b.left, b.back, b.right].join() === 'KeyW,KeyA,KeyS,KeyD' ? 'WASD' : [L('forward'), L('left'), L('back'), L('right')].join(' ');
  return [[move, 'Gerak'], [[L('up'), L('down')], 'Naik/Turun'], [[L('yawLeft'), L('yawRight')], 'Putar'], [L('takeoffLand'), 'Takeoff/Land (tahan)'], [L('home'), 'Home']];
}
const PAD_BASE = [['Stick kanan', 'Gerak'], ['Stick kiri', 'Naik/Putar'], ['A', 'Takeoff/Land (tahan)'], ['B', 'Home']];
const KB_EXTRA = { freeroam: [['addObject', 'Objek'], ['panelAI', 'Panel']], sar: [['thermal', 'Panas']] };
const PAD_EXTRA = { sar: [['D-pad ▼', 'Panas']] };

// Returns { left, right } for the given device; pad button names follow the controller type.
export function buildHints(context, device, type = 'xbox', bindings = DEFAULT_KEYS) {
  const ctx = MISSION_ACTIONS[context] ? context : 'latihan';
  const acts = [missionAction(ctx, 0), missionAction(ctx, 1)];
  if (device === 'gamepad') {
    const P = (n) => padLabel(n, type);
    const right = [];
    acts.forEach((a, i) => { if (a) right.push([P(i ? 'Y' : 'X'), a.label]); });
    for (const [k, l] of PAD_EXTRA[ctx] || []) right.push([k, l]);
    right.push([`${P('LB')} + stick`, 'Kamera/Zoom']);
    if (!PAD_EXTRA[ctx]) right.push([P('RB'), 'Pandangan']);
    return { left: PAD_BASE.map(([k, l]) => [P(k), l]), right };
  }
  const L = (a) => keyLabel(bindings[a]);
  const right = [];
  acts.forEach((a, i) => { if (a) right.push([L(i ? 'action2' : 'action'), a.label]); });
  for (const [k, l] of KB_EXTRA[ctx] || []) right.push([L(k), l]);
  if (!KB_EXTRA[ctx]) right.push([L('camera'), 'Pandangan']); // camera aim and zoom are listed in Bantuan
  right.push([L('pause'), 'Jeda']);
  return { left: kbBase(bindings), right };
}
