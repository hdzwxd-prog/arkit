"""A stand-in for arkit.engine.Run that follows SPEC section 6, so that the capabilities "lit" and
"ideate" can be run offline in tests without the engine module (written in parallel by someone else).
Not a test file by content; the name only keeps it inside the paths these tests own.
It calls the capability's mock.respond exactly as the mock CLI is specified to (SPEC section 5).
"""
from __future__ import annotations

import importlib
import json
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace


class Paused(Exception):
    pass


class StepFailed(Exception):
    pass


class StubRun:
    def __init__(self, root: Path, cap: str, *, params=None, inputs=None, outputs=None, config=None,
                 auto_gates=(), language="zh", fail_keys=(), refuse_keys=(), kill_keys=()):
        card = json.loads((Path(importlib.import_module(f"arkit.caps.{cap}").__file__).parent / "card.json")
                          .read_text(encoding="utf-8"))
        self.card = card
        self.project = SimpleNamespace(root=Path(root), domain=Path(root) / "domain", language=language, config=config or {
            "agents": {"m": {"cli": "mock"}}, "roles": {"default": "m"}, "env": {"openalex_mailto": "ARKIT_MAILTO"}})
        self.cap = cap
        self.dir = Path(root) / ".arkit" / "plans" / "t" / "steps" / cap
        self.dir.mkdir(parents=True, exist_ok=True)
        self.params = {p["name"]: p["default"] for p in card["params"]} | dict(params or {})
        self.inputs = {k: Path(v) for k, v in (inputs or {}).items()}
        self.outputs = {o["name"]: Path(root) / o["path"].format(**self.params) for o in card["outputs"]}
        self.outputs.update({k: Path(v) for k, v in (outputs or {}).items()})
        self.auto_gates = set(auto_gates)
        self.fail_keys, self.refuse_keys = set(fail_keys), set(refuse_keys)
        self.kill_keys = set(kill_keys)    # the process dies here (not an error a capability may swallow)
        self.calls, self.logs, self.notes = [], [], {}
        self._lock = threading.RLock()
        self._sp = self.dir / "state.json"
        self.state = json.loads(self._sp.read_text(encoding="utf-8")) if self._sp.is_file() else {"steps": {}, "gates": {}}

    def _save(self):
        self._sp.write_text(json.dumps(self.state, ensure_ascii=False), encoding="utf-8")

    def step(self, key, fn):
        with self._lock:
            if key in self.state["steps"]:
                return self.state["steps"][key]
        res = json.loads(json.dumps(fn()))
        with self._lock:
            self.state["steps"][key] = res
            self._save()
        return res

    def agent(self, key, role, task, *, workdir, schema=None, need=(), tier=None, access=None, tries=2,
              timeout_s=None, images=(), session=None, profile=None):
        def call():
            with self._lock:
                self.calls.append(key)
            if key in self.kill_keys:
                raise KeyboardInterrupt(f"simulated kill in {key}")
            if key in self.fail_keys:
                raise RuntimeError(f"simulated crash in {key}")
            if key in self.refuse_keys:
                raise StepFailed(f"{key}: refused")
            reply_path = self.dir / "replies" / (key.replace(":", "_").replace("/", "_") + ".json")
            reply_path.parent.mkdir(parents=True, exist_ok=True)
            mock = importlib.import_module(f"arkit.caps.{self.cap}.mock")
            text = mock.respond({"cap": self.cap, "role": role, "key": key, "workdir": str(workdir), "task": task,
                                 "prompt": task, "schema": schema, "reply_path": str(reply_path) if schema else None})
            missing = [n for n in need if not (Path(workdir) / n).is_file()]
            if missing:
                raise StepFailed(f"{key}: missing {missing}")
            out = json.loads(reply_path.read_text(encoding="utf-8")) if schema else {"text": text}
            if schema:
                lacking = [k for k in schema.get("required", []) if k not in out]
                if lacking:
                    raise StepFailed(f"{key}: reply lacks {lacking}")
            return out | {"_usage": {"input": 1, "cache_create": 0, "cache_read": 0, "output": 1, "cost_usd": None},
                          "_status": "ok", "_session": None}
        return self.step("agent:" + key, call)

    def parallel(self, thunks, *, max_workers=None):
        res, errs = [None] * len(thunks), []
        def one(i):
            try:
                res[i] = thunks[i]()
            except Exception as e:
                errs.append(e)
        with ThreadPoolExecutor(max_workers or 4) as ex:
            list(ex.map(one, range(len(thunks))))
        if errs:
            raise next((e for e in errs if isinstance(e, Paused)), errs[0])
        return res

    def gate(self, key, *, title, question, options, files=(), detail=""):
        options = list(options)
        if key in self.auto_gates:
            return options[0]
        g = self.state["gates"].get(key)
        if g and g.get("status") == "decided":
            return g["choice"]
        self.state["gates"][key] = {"status": "pending", "title": title, "question": question, "options": options,
                                    "files": list(files), "detail": detail}
        self._save()
        raise Paused(key)

    def decide(self, key, option):
        g = self.state["gates"][key]
        assert option in g["options"], (option, g["options"])
        g.update(status="decided", choice=option)
        self._save()

    def sh(self, key, argv, *, cwd, timeout_s=3600, check=True):
        raise NotImplementedError

    def log(self, msg):
        self.logs.append(msg)

    def note(self, **kv):
        self.notes.update(kv)

    def usage(self):
        return {}
