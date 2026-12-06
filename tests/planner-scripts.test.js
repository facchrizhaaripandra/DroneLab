// Cross-language check: the example answers of role B's planner (planning/docs/contoh_integrasi/*_response.json)
// must hold scripts the simulator's own DSL parser accepts. Skipped while planning/ is not in the checkout.
import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { parse } from '../src/dsl.js';

const DIR = path.resolve('planning/docs/contoh_integrasi');
const files = fs.existsSync(DIR) ? fs.readdirSync(DIR).filter((f) => f.endsWith('_response.json')) : [];

// The editor's goto range for a map: its largest extent, rounded up (same as the gateway's editor_bounds).
const editorBounds = (b) => (b ? Math.ceil(Math.max(...Object.values(b).map(Math.abs))) : 100);

test('planner example answers parse with src/dsl.js', { skip: files.length ? false : 'planning/ belum ada' }, () => {
  for (const f of files) {
    const reply = JSON.parse(fs.readFileSync(path.join(DIR, f), 'utf8'));
    const reqFile = path.join(DIR, f.replace('_response.json', '_request.json'));
    const req = fs.existsSync(reqFile) ? JSON.parse(fs.readFileSync(reqFile, 'utf8')) : null;
    const bounds = editorBounds(req?.params?.limits?.bounds);
    const scripts = [reply.script, ...(reply.scripts || []).map((s) => (typeof s === 'string' ? s : s.script))].filter(Boolean);
    assert.ok(scripts.length, `${f}: tidak ada skrip`);
    for (const [i, src] of scripts.entries()) {
      const r = parse(src, { bounds });
      assert.ok(r.ok, `${f} skrip ${i}: ${r.errors.map((e) => `baris ${e.line}: ${e.message}`).join('; ')}`);
    }
  }
});
