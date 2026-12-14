// Beban dan baterai lemah memotong laju dan kecepatan naik (murni; angkanya juga di backend/contracts/sim-params.json
// bagian "load", tes sim-params memastikan keduanya sama). Dipakai main.js dan headless.js setiap langkah fisika,
// sebelum Flight.step, jadi peramban dan runner headless terbang dengan aturan yang sama.
//
//   beban (kg)   = paket yang dibawa (M4) + air di tangki (M3, tangki penuh = water_kg_full)
//   faktor beban = 1 - speed_loss x min(1, beban / max_load_kg)       (naik: climb_loss)
//   faktor baterai = 1 di atas sag_from_pct, turun lurus sampai sag_min saat baterai 0 %
//   batas laju   = max_speed x faktor kerusakan x faktor beban x faktor baterai
export const LOAD = {
  water_kg_full: 2,     // kg air saat tangki M3 penuh
  max_load_kg: 2.5,     // beban rancangan drone
  speed_loss: 0.35,     // laju maksimum turun 35 % pada beban rancangan
  climb_loss: 0.4,      // kecepatan naik turun 40 % pada beban rancangan
  sag_from_pct: 30,     // di bawah persen baterai ini tegangan turun
  sag_min: 0.7,         // faktor pada baterai 0 %
};

const clamp01 = (v) => (v < 0 ? 0 : v > 1 ? 1 : v);

// Beban yang dibawa saat ini (kg): paket M4 dan air di tangki M3.
export function loadKg(run) {
  if (!run) return 0;
  let kg = run.payloadKg || 0;
  const a = run.agri;
  if (a && a.m.dose.capacity > 0) kg += LOAD.water_kg_full * clamp01(a.tank / a.m.dose.capacity);
  return kg;
}

export const batterySag = (level) => (level >= LOAD.sag_from_pct ? 1 : LOAD.sag_min + (1 - LOAD.sag_min) * clamp01(level / LOAD.sag_from_pct));

// Pengali laju dan naik dari beban (kg) dan baterai (%); `out` dipakai ulang supaya tidak ada alokasi di loop fisika.
export function loadFactors(kg, level, out = { speedScale: 1, climbScale: 1, kg: 0, sag: 1 }) {
  const share = clamp01(kg / LOAD.max_load_kg), sag = batterySag(level);
  out.kg = kg;
  out.sag = sag;
  out.speedScale = (1 - LOAD.speed_loss * share) * sag;
  out.climbScale = (1 - LOAD.climb_loss * share) * sag;
  return out;
}
