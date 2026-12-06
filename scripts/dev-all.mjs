#!/usr/bin/env node
// Starts every service of the three cases in one terminal and waits until each answers:
//   gateway 8000 (backend/), planner 8001 (planning/), AI service 8002 (llm/), simulator 5173 (Vite).
// Ollama (11434) is only checked, never started. Ctrl+C stops everything this script started.
//   npm run dev:all                    start what is there, skip what is missing
//   npm run dev:all -- --setup         first create the Python environments and install packages
//   npm run dev:all -- --check         only report which services answer, start nothing
//   npm run dev:all -- --skip ai,planner
// Windows: scripts\dev-all.ps1 does the same.
import { spawn, spawnSync } from "node:child_process";
import fs from "node:fs";
import net from "node:net";
import path from "node:path";
import { fileURLToPath } from "node:url";

export const ROOT = path.resolve(
  path.dirname(fileURLToPath(import.meta.url)),
  "..",
);
export const PORTS = {
  gateway: 8000,
  planner: 8001,
  ai: 8002,
  vite: 5173,
  ollama: 11434,
};
const HOST = "127.0.0.1"; // not "localhost": on Windows it may try IPv6 first and miss a 0.5 s health check

// The Python of a service folder: its own environment first (.venv or venv), else none.
export function pythonOf(dir, exists = fs.existsSync) {
  const win = process.platform === "win32";
  for (const env of [".venv", "venv"]) {
    const p = path.join(
      dir,
      env,
      win ? "Scripts" : "bin",
      win ? "python.exe" : "python",
    );
    if (exists(p)) return p;
  }
  return null;
}

// What to run. A service whose folder is missing is listed with `missing` and is not started.
export function services(root = ROOT, exists = fs.existsSync) {
  const url = (port) => `http://${HOST}:${port}`;
  const dir = (d) => path.join(root, d);
  const list = [
    {
      name: "gateway",
      port: PORTS.gateway,
      cwd: dir("backend"),
      health: `${url(PORTS.gateway)}/health`,
      python: true,
      args: [
        "-m",
        "dronelab_planner.integration.server",
        "--port",
        String(PORTS.planner),
      ],
      env: { PLANNER_URL: url(PORTS.planner), DETECTOR_URL: url(PORTS.ai) },
      requirements: "requirements.txt",
    },
    {
      name: "planner",
      port: PORTS.planner,
      cwd: dir("planning"),
      health: `${url(PORTS.planner)}/health`,
      python: true,
      args: ["-m", "integration.server", "--port", String(PORTS.planner)], // B's server takes no --host
      env: {},
      requirements: "requirements.txt",
    },
    {
      name: "ai",
      port: PORTS.ai,
      cwd: dir("llm"),
      health: `${url(PORTS.ai)}/health`,
      python: true,
      args: [
        "-m",
        "uvicorn",
        "main:app",
        "--host",
        HOST,
        "--port",
        String(PORTS.ai),
      ],
      // the adapter looks for the worlds and scenes next to itself unless told where they are
      env: {
        DRONELAB_WORLDS: dir("backend/worlds"),
        DRONELAB_SCENES: dir("public/scenes"),
      },
      requirements: "requirements.txt",
    },
    {
      name: "vite",
      port: PORTS.vite,
      cwd: root,
      health: `http://localhost:${PORTS.vite}/`,
      python: false,
      command: process.execPath,
      args: [
        path.join(root, "node_modules", "vite", "bin", "vite.js"),
        "--port",
        String(PORTS.vite),
        "--strictPort",
      ],
      env: { VITE_GATEWAY_URL: url(PORTS.gateway) },
    },
  ];
  for (const s of list) {
    if (!exists(s.cwd))
      s.missing = `folder ${path.relative(root, s.cwd)}/ belum ada`;
    else if (s.python) {
      s.command = pythonOf(s.cwd, exists);
      if (!s.command)
        s.missing = `lingkungan Python di ${path.relative(root, s.cwd)}/ belum dibuat (jalankan dengan --setup)`;
    } else if (!exists(s.args[0]))
      s.missing = "paket npm belum dipasang (jalankan dengan --setup)";
  }
  return list;
}

// true when something already listens on the port.
export function portInUse(port, host = HOST) {
  return new Promise((resolve) => {
    const sock = net.connect({ port, host });
    sock.setTimeout(400);
    sock.once("connect", () => {
      sock.destroy();
      resolve(true);
    });
    sock.once("timeout", () => {
      sock.destroy();
      resolve(false);
    });
    sock.once("error", () => resolve(false));
  });
}

// { ok, status, detail } for a health URL. Never throws.
export async function health(url, timeoutMs = 1500) {
  const ctl = new AbortController();
  const timer = setTimeout(() => ctl.abort(), timeoutMs);
  try {
    const res = await fetch(url, { signal: ctl.signal });
    let detail = "";
    try {
      const body = await res.json();
      detail = body && typeof body === "object" ? JSON.stringify(body) : "";
    } catch {
      /* page, not JSON */
    }
    return { ok: res.ok, status: res.status, detail };
  } catch {
    return { ok: false, status: 0, detail: "" };
  } finally {
    clearTimeout(timer);
  }
}

// Waits until the server answers at all: the AI service says 503 while Ollama is off, and that is still "up".
async function waitHealthy(url, seconds) {
  const end = Date.now() + seconds * 1000;
  let last = { ok: false, status: 0 };
  while (Date.now() < end) {
    last = await health(url);
    if (last.status) return last;
    await new Promise((r) => setTimeout(r, 700));
  }
  return last;
}

function systemPython() {
  for (const cmd of process.platform === "win32"
    ? ["py", "python"]
    : ["python3", "python"]) {
    const r = spawnSync(
      cmd,
      ["-c", "import sys; assert sys.version_info >= (3, 10)"],
      { stdio: "ignore" },
    );
    if (r.status === 0) return cmd;
  }
  return null;
}

// Creates the missing environments and installs the packages. Returns false when something failed.
function setup(list, log) {
  let ok = true;
  if (!fs.existsSync(path.join(ROOT, "node_modules", "vite"))) {
    log("setup", "npm install ...");
    ok =
      spawnSync("npm", ["install"], {
        cwd: ROOT,
        stdio: "inherit",
        shell: true,
      }).status === 0 && ok;
  }
  const py = systemPython();
  for (const s of list.filter((x) => x.python && fs.existsSync(x.cwd))) {
    if (!pythonOf(s.cwd)) {
      if (!py) {
        log(
          "setup",
          "Python 3.10+ tidak ditemukan; pasang dulu dari python.org",
        );
        return false;
      }
      log("setup", `${s.name}: membuat .venv ...`);
      if (
        spawnSync(py, ["-m", "venv", ".venv"], { cwd: s.cwd, stdio: "inherit" })
          .status !== 0
      ) {
        ok = false;
        continue;
      }
    }
    const req = path.join(s.cwd, s.requirements);
    if (fs.existsSync(req)) {
      log("setup", `${s.name}: pip install -r ${s.requirements} ...`);
      ok =
        spawnSync(
          pythonOf(s.cwd),
          ["-m", "pip", "install", "-r", s.requirements],
          { cwd: s.cwd, stdio: "inherit" },
        ).status === 0 && ok;
    }
  }
  return ok;
}

function parseArgs(argv) {
  const opt = { setup: false, check: false, skip: new Set(), wait: 60 };
  for (let i = 0; i < argv.length; i++) {
    if (argv[i] === "--setup") opt.setup = true;
    else if (argv[i] === "--check") opt.check = true;
    else if (argv[i] === "--skip")
      for (const n of (argv[++i] || "").split(",")) opt.skip.add(n.trim());
    else if (argv[i] === "--wait") opt.wait = Number(argv[++i]) || 60;
  }
  return opt;
}

async function main(argv) {
  const opt = parseArgs(argv);
  const log = (who, text) => console.log(`[${who.padEnd(7)}] ${text}`);
  let list = services();
  if (opt.setup) {
    if (!setup(list, log))
      log("setup", "ada langkah yang gagal, lihat pesan di atas");
    list = services();
  }
  const ollama = await health(`http://${HOST}:${PORTS.ollama}/api/tags`);
  log(
    "ollama",
    ollama.ok
      ? "aktif di 11434"
      : 'tidak aktif di 11434: layanan AI akan melaporkan "AI offline" (jalankan Ollama sendiri)',
  );

  const children = [];
  if (!opt.check) {
    for (const s of list) {
      if (opt.skip.has(s.name)) {
        log(s.name, "dilewati (--skip)");
        continue;
      }
      if (s.missing) {
        log(s.name, `tidak dijalankan: ${s.missing}`);
        continue;
      }
      if (await portInUse(s.port)) {
        log(
          s.name,
          `port ${s.port} sudah dipakai: tidak dijalankan lagi (sudah hidup?)`,
        );
        continue;
      }
      const child = spawn(s.command, s.args, {
        cwd: s.cwd,
        env: { ...process.env, ...s.env, PYTHONUNBUFFERED: "1" },
      });
      const prefix = (chunk) =>
        String(chunk)
          .split(/\r?\n/)
          .filter(Boolean)
          .forEach((l) => log(s.name, l));
      child.stdout.on("data", prefix);
      child.stderr.on("data", prefix);
      child.on("exit", (code) => log(s.name, `berhenti (kode ${code})`));
      children.push(child);
      s.started = true;
      log(s.name, `dijalankan di port ${s.port}`);
    }
  }
  const stopAll = () => {
    for (const c of children) if (c.exitCode === null) c.kill();
  };
  for (const sig of ["SIGINT", "SIGTERM", "SIGHUP"])
    process.on(sig, () => {
      stopAll();
      process.exit(130);
    });
  process.on("exit", stopAll);

  // only what this script started gets time to come up; the rest is asked once (it may run elsewhere)
  const rows = await Promise.all(
    list.map(async (s) => ({
      s,
      r: s.started
        ? await waitHealthy(s.health, opt.wait)
        : await health(s.health),
    })),
  );
  console.log("");
  console.log("Layanan   Port   Status");
  for (const { s, r } of rows) {
    const status = r.ok
      ? "hidup"
      : s.missing && !r.status
        ? `tidak ada (${s.missing})`
        : r.status
          ? `hidup, menjawab HTTP ${r.status}`
          : "tidak menjawab";
    console.log(
      `${s.name.padEnd(9)} ${String(s.port).padEnd(6)} ${status}${r.detail ? `  ${r.detail.slice(0, 90)}` : ""}`,
    );
  }
  console.log(
    `ollama    ${String(PORTS.ollama).padEnd(6)} ${ollama.ok ? "hidup" : "tidak aktif"}`,
  );
  if (opt.check || !children.length)
    return rows.every(({ s, r }) => r.status || s.missing) ? 0 : 1;
  console.log(
    `\nSimulator: http://localhost:${PORTS.vite}/   Tekan Ctrl+C untuk menghentikan semua.`,
  );
  await new Promise(() => {}); // keep running until Ctrl+C
  return 0;
}

if (
  process.argv[1] &&
  path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)
) {
  main(process.argv.slice(2)).then((code) => {
    process.exitCode = code;
  });
}
