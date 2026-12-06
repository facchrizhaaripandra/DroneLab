"""The simulator's DSL check (src/dsl.js parse) in Python, so the gateway can check a planner's
script before the simulator gets it. Same grammar, limits and messages; tests/test_dsl.py compares
both on a set of scripts through Node.js."""

import math
import re

from app.sim_params import SIM_PARAMS

MAX_STATEMENTS = SIM_PARAMS["dsl"]["max_statements"]
LABELS = [
    "person",
    "fire",
    "smoke",
    "landmark",
    "dropzone",
    "defect",
    "building",
    "obstacle",
    "target",
]
DIRS = ["maju", "mundur", "kiri", "kanan", "naik", "turun"]
_SPEED = SIM_PARAMS["flight"]["speed_command"]

# Argument kinds: (min, max) numbers, a list of words, {"axis"} for goto x/z, {"opt"} optional last.
COMMANDS: dict[str, list] = {
    "takeoff": [(1, 50)],
    "land": [],
    "hover": [(0.5, 60)],
    "goto": [{"axis": "x"}, {"axis": "z"}, {"opt": (0, 50)}],
    "move": [DIRS, (0.5, 100)],
    "rotate": [(-720, 720)],
    "speed": [(_SPEED["min"], _SPEED["max"])],
    "look": [(-90, 30)],
    "photo": [],
    "record": [["start", "stop"]],
    "spray": [["on", "off"]],
    "pickup": [],
    "drop": [],
    "mark": [],
    "return_home": [],
}

_NUM = re.compile(r"-?[0-9]+(\.[0-9]+)?")
_ID = re.compile(r"[A-Za-z_][A-Za-z_0-9]*")
_OP = re.compile(r"<=|>=|==|!=")
_SPACE = re.compile(r"\s")


def js_num(v: float) -> str:
    """A number as JavaScript prints it in a template string (5, 5.5, -0.5)."""
    if v == int(v) and abs(v) < 1e21:
        return str(int(v))
    return repr(v)


class _SyntaxErr(Exception):
    def __init__(self, line: int, message: str):
        super().__init__(message)
        self.line, self.message = line, message


def _tokenize(src: str):
    toks, i, line = [], 0, 1
    while i < len(src):
        c = src[i]
        if c == "\n":
            line += 1
            i += 1
            continue
        if _SPACE.match(c):
            i += 1
            continue
        start = i
        if m := _NUM.match(src, i):
            toks.append(
                {"t": "num", "v": float(m.group()), "start": start, "end": m.end(), "line": line}
            )
            i = m.end()
            continue
        if m := _ID.match(src, i):
            toks.append({"t": "id", "v": m.group(), "start": start, "end": m.end(), "line": line})
            i = m.end()
            continue
        if c == '"':
            e = src.find('"', i + 1)
            if e < 0 or "\n" in src[i:e]:
                return None, {"line": line, "message": 'Tanda kutip (") tidak ditutup'}
            toks.append(
                {"t": "str", "v": src[i + 1 : e], "start": start, "end": e + 1, "line": line}
            )
            i = e + 1
            continue
        if m := _OP.match(src, i):
            toks.append({"t": "op", "v": m.group(), "start": start, "end": i + 2, "line": line})
            i += 2
            continue
        if c in "(){};,<>":
            toks.append({"t": "p", "v": c, "start": start, "end": i + 1, "line": line})
            i += 1
            continue
        return None, {"line": line, "message": f"Karakter tidak dikenal: {c}"}
    return toks, None


def parse(src: str, bounds: float = 100) -> dict:
    """{"ok", "errors": [{"line", "message"}], "count"}, like src/dsl.js parse()."""
    toks, lex_error = _tokenize(src)
    if lex_error:
        return {"ok": False, "errors": [lex_error], "count": 0}
    errors: list[dict] = []
    state = {"p": 0, "count": 0}

    def peek():
        return toks[state["p"]] if state["p"] < len(toks) else None

    def line_now() -> int:
        k = peek() or (toks[-1] if toks else None)
        return k["line"] if k else 1

    def fail(msg: str, line: int | None = None):
        raise _SyntaxErr(line_now() if line is None else line, msg)

    def semantic(line: int, msg: str) -> None:
        errors.append({"line": line, "message": msg})

    def take(t: str, v=None, what=None):
        k = peek()
        if k is None or k["t"] != t or (v is not None and k["v"] != v):
            found = f', ditemukan "{src[k["start"] : k["end"]]}"' if k else " di akhir skrip"
            fail(f"Diharapkan {what or v}{found}", k["line"] if k else line_now())
        state["p"] += 1
        return k

    def arg(spec, name: str, idx: int):
        k = peek()
        if k is None:
            fail("Argumen kurang di akhir skrip")
        if isinstance(spec, list):  # word list
            if k["t"] not in ("id", "str") or k["v"] not in spec:
                semantic(
                    k["line"], f"{name}: argumen {idx + 1} harus salah satu dari {', '.join(spec)}"
                )
            state["p"] += 1
            return k["v"]
        if k["t"] != "num":
            fail(f"{name}: argumen {idx + 1} harus angka", k["line"])
        state["p"] += 1
        return k["v"]

    def call():
        tok = take("id", None, "nama perintah")
        name = tok["v"]
        if name == "detect":
            fail("detect() hanya boleh dipakai di dalam kondisi if", tok["line"])
        if name not in COMMANDS:
            fail(f"Perintah tidak dikenal: {name}", tok["line"])
        take("p", "(", '"("')
        for i, spec in enumerate(COMMANDS[name]):
            if isinstance(spec, dict) and "opt" in spec:
                k = peek()
                if not (k and k["t"] == "p" and k["v"] == ","):
                    break
                state["p"] += 1
                spec = spec["opt"]
            elif i > 0:
                take("p", ",", '","')
            v = arg(spec, name, i)
            if isinstance(spec, dict):  # goto x, z must stay inside the map
                if abs(v) > bounds:
                    b = js_num(bounds)
                    semantic(
                        tok["line"],
                        f"goto: {spec['axis']} = {js_num(v)} di luar batas peta (-{b} sampai {b})",
                    )
            elif isinstance(spec, tuple) and isinstance(v, float):
                lo, hi = spec
                if v < lo or v > hi:
                    semantic(
                        tok["line"],
                        f"{name}: nilai {js_num(v)} di luar batas {js_num(lo)} sampai {js_num(hi)}",
                    )
        take("p", ")", '")" (jumlah argumen salah?)')
        take("p", ";", '";" setelah perintah')

    def block():
        take("p", "{", '"{"')
        while peek() and not (peek()["t"] == "p" and peek()["v"] == "}"):
            statement()
        take("p", "}", '"}"')

    def cond():
        k = take("id", None, "kondisi (detect atau battery)")
        if k["v"] == "detect":
            take("p", "(", '"("')
            s = take("str", None, "label dalam tanda kutip")
            if s["v"] not in LABELS:
                semantic(s["line"], f'detect: label "{s["v"]}" tidak dikenal ({", ".join(LABELS)})')
            take("p", ")", '")"')
            return
        if k["v"] == "battery":
            op = peek()
            if not op or not (op["t"] == "op" or (op["t"] == "p" and op["v"] in "<>")):
                fail("battery harus diikuti pembanding (<, >, <=, >=, ==, !=)", k["line"])
            state["p"] += 1
            take("num", None, "angka")
            return
        fail(f'Kondisi tidak dikenal: {k["v"]} (hanya detect("...") dan battery < 30)', k["line"])

    def statement():
        k = peek()
        if k is None:
            fail("Skrip berakhir tiba-tiba")
        state["count"] += 1
        if state["count"] > MAX_STATEMENTS:
            fail(f"Skrip maksimal {MAX_STATEMENTS} pernyataan", k["line"])
        if k["t"] == "id" and k["v"] == "repeat":
            state["p"] += 1
            take("p", "(", '"("')
            n = take("num", None, "jumlah ulangan")
            if not (math.isfinite(n["v"]) and n["v"] == int(n["v"]) and 1 <= n["v"] <= 20):
                semantic(n["line"], "repeat: n harus bilangan bulat 1 sampai 20")
            take("p", ")", '")"')
            block()
            return
        if k["t"] == "id" and k["v"] == "if":
            state["p"] += 1
            take("p", "(", '"("')
            cond()
            take("p", ")", '")"')
            block()
            nxt = peek()
            if nxt and nxt["t"] == "id" and nxt["v"] == "else":
                state["p"] += 1
                block()
            return
        call()

    parsed = 0
    try:
        while state["p"] < len(toks):
            statement()
            parsed += 1
    except _SyntaxErr as e:
        errors.append({"line": e.line, "message": e.message})
    if not errors and not parsed:
        errors.append({"line": 1, "message": "Skrip kosong"})
    return {"ok": not errors, "errors": errors, "count": state["count"]}


def editor_bounds(limits_bounds: dict | None) -> float:
    """The goto range of the simulator editor: the largest map extent, rounded up (realworld.js)."""
    if not limits_bounds:
        return 100
    return math.ceil(max(abs(v) for v in limits_bounds.values()))
