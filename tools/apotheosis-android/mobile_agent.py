"""Opt-in single-session bridge for official Apotheosis on Android.

The launcher owns the game JVM. This module never launches the game, writes
preferences/saves or sends a start/continue command. CommunicationMod owns stdio.
The official model and shadow simulator remain unchanged.
"""
from __future__ import annotations

import argparse
import json
import hashlib
import re
import sys
import time
from pathlib import Path

from sts_bridge import agent, rngfix, seeds
from sts_bridge.translate import offered


MODEL_SHA256 = {
    "pi3c10/agent.json": "226ba17115712bf5419be34117cd9790858f21f42f86ebe576f33b794f029cfd",
    "pi3c10/agent.npz": "c2013b6a9f78f9ae303b4f5d781064c20a7915caa0cbe88c8f6d22eff7f91a65",
    "w_p3c10/agent.json": "834a58be63f570dae7900ae16b04bc3e6c537673fafc9f35fa428c605465c549",
    "w_p3c10/agent.npz": "ada7f1b2aa89c7a0f372dacf009a5b7210c752bd063176decd56af7b41f828e0",
    "v_c10/agent.json": "43119ff5fe944e97a65c7e3a24c2c8e4b1006b9d0798697c17e28e3e3515dbfa",
    "v_c10/agent.npz": "9931d046bd5697b9e247a0b8a2473b7d5de78d3720b35dd230c6f2e714daaffb",
}

PROFILES = {"policy": ("pi3c10",), "map": ("pi3c10", "w_p3c10"), "full": ("pi3c10", "w_p3c10", "v_c10")}

def profile_models(profile: str):
    if type(profile) is not str or profile not in PROFILES:
        raise ValueError("Unsupported mobile model profile")
    return PROFILES[profile]

def verify_models(root: Path, profile: str = "full"):
    selected = profile_models(profile)
    for name, expected in MODEL_SHA256.items():
        if name.split("/", 1)[0] not in selected:
            continue
        path = root / "models" / name
        with path.open("rb") as f:
            actual = hashlib.file_digest(f, "sha256").hexdigest()
        if actual != expected:
            raise ValueError(f"Model hash mismatch: {name}")


class UnsafeCommand(RuntimeError):
    pass


class MobileLink(agent.Link):
    """Cache the first settled state and fail closed on accidental game control."""

    def __init__(self, out: Path, allow_autoplay: bool):
        super().__init__(out)
        self.allow_autoplay = allow_autoplay
        self.current = None
        self.first = None
        self.identity = None

    def _take(self, item):
        msg = super()._take(item)
        self.current = msg
        return msg

    def recv(self):
        if self.first is not None:
            msg, self.first = self.first, None
            self.current = msg
            return msg
        return super().recv()

    def send(self, command: str):
        if command == "state" or (re.fullmatch(r"wait [0-9]{1,3}", command) and 1 <= int(command[5:]) <= 300):
            return super().send(command)
        msg = self.current or {}
        gs = msg.get("game_state") or {}
        # An explicit local configuration must opt into autoplay, and it must
        # also be toggled on in the game on a supported, settled Ironclad run.
        # Never forward commands that create, load or close a run.
        # Restrict to documented typed game actions, not arbitrary mouse/key input.
        valid = (command in {"proceed", "end", "return", "skip", "confirm", "cancel"}
                 or re.fullmatch(r"play [0-9]{1,3}( [0-9]{1,3})?", command)
                 or re.fullmatch(r"choose [0-9]{1,3}", command)
                 or re.fullmatch(r"potion (use|discard) [0-9]{1,3}( [0-9]{1,3})?", command))
        if (self.allow_autoplay and msg.get("in_game") is True
                and msg.get("ready_for_command") is True
                and gs.get("class") == "IRONCLAD"
                and self.identity is not None
                and self.identity == (gs.get("seed"), gs.get("ascension_level"))
                and (gs.get("selfsts") or {}).get("autoplay") is True
                and valid and offered(command, msg.get("available_commands") or [])):
            # A fresh state must be read before another mutating command.
            self.current = None
            return super().send(command)
        raise UnsafeCommand(f"Blocked command without explicit in-game autoplay: {command!r}")


def make_job(msg: dict, root: Path, out: Path, port: int, allow_autoplay: bool = False, profile: str = "policy"):
    models = profile_models(profile)
    gs = msg.get("game_state") or {}
    mod = gs.get("selfsts") or {}
    if not (msg.get("in_game") is True and msg.get("ready_for_command") is True and gs.get("class") == "IRONCLAD"):
        return None
    if type(mod.get("version")) is not int or mod["version"] < agent.ATTACH_MOD_VERSION:
        raise ValueError("Unsupported SelfStsBridge: canonical attach requires its current version")
    if mod.get("autoplay") is not False:
        # Even if the session allows future autoplay, entering it must begin
        # with the player in control. P can be pressed after the agent attaches.
        raise ValueError("Game must start in advisor mode (-Dselfsts.autoplay=off)")
    if type(gs.get("seed")) is not int or not -(1 << 63) <= gs["seed"] < (1 << 63):
        raise ValueError("Missing or invalid game seed")
    if type(gs.get("ascension_level")) is not int or not 0 <= gs["ascension_level"] <= 20:
        raise ValueError("Missing or invalid ascension")
    if type(mod.get("final_act")) is not bool:
        raise ValueError("Missing final act setting (bridge schema mismatch)")
    return {"mode":"shadow", "policy":"net", "model":str(root/"models/pi3c10"),
            "seed":seeds.get_string(gs["seed"]), "seed_long":gs["seed"],
            "ascension":gs["ascension_level"], "stop":"none", "final_act":mod["final_act"],
            "search":"off", "predict":False, "rng_fix":False, "out":str(out),
            "advisor":True, "advisor_port":port, "advisor_win":False, "attach":True,
            "canon_port":port, "recover":"human", "refusal_resync":False,
            **({"w_model":str(root/"models/w_p3c10"), "w_port":port} if "w_p3c10" in models else {}),
            **({"v_model":str(root/"models/v_c10")} if "v_c10" in models else {}),
            "delay":0.15, "pause":0, "fps":60, "policy_seed":0, "actions":[]}


def write_json(path: Path, value):
    tmp = path.with_suffix(path.suffix+".tmp")
    tmp.write_text(json.dumps(value, indent=2)+"\n", encoding="utf-8")
    tmp.replace(path)


def prepare(root: Path, out: Path, port: int, profile: str = "policy"):
    """Generate only session-local canonical schema and JVM properties."""
    from sts_env._native import canonical_fields_json
    if not 1024 <= port <= 65535:
        raise ValueError("Invalid private HUD port")
    verify_models(root, profile)
    out.mkdir(parents=True, exist_ok=False)
    fields, digest = canonical_fields_json()
    (out/"canonical_fields.json").write_text(fields, encoding="utf-8")
    args = ["-Dselfsts.hints=on", "-Dselfsts.autoplay=off", f"-Dselfsts.hud.port={port}",
            f"-Dselfsts.canon.fields={out/'canonical_fields.json'}"]
    write_json(out/"session.json", {"schema_digest":digest,"jvm_args":args,"port":port,"profile":profile})


def run(root: Path, out: Path, port: int, allow_autoplay: bool):
    # Validate against the same engine that generated the canonical fields.
    from sts_env._native import canonical_fields_json
    session = json.loads((out/"session.json").read_text(encoding="utf-8"))
    fields, digest = canonical_fields_json()
    if session["port"] != port or session["schema_digest"] != digest or (out/"canonical_fields.json").read_text(encoding="utf-8") != fields:
        raise ValueError("Session / canonical schema mismatch")
    profile = session.get("profile", "full")  # backwards-compatible pre-profile prepared sessions
    verify_models(root, profile)
    # One worker per prepared session, including after a crash.
    with (out / "started").open("x", encoding="utf-8") as marker:
        marker.write("single-use session\n")
    rngfix.ask(__import__('os').environ, False)
    rngfix.apply()
    link = MobileLink(out, allow_autoplay)
    sys.stdout.write("ready\n")
    sys.stdout.flush()
    result = {"ok":False, "why":"Game closed stdin before supported run"}
    try:
        while (msg := link.recv()) is not None:
            job = make_job(msg, root, out, port, allow_autoplay, profile)
            if job is None:
                # Never start a game; wait for an explicit human selection.
                time.sleep(0.25)
                link.send("state")
                continue
            link.first = msg
            link.identity = (job["seed_long"], job["ascension"])
            write_json(out/"job.json", job)
            result = agent.run_shadow(job, link)
            break
    except Exception as exc:
        result = {"ok":False, "why":f"{type(exc).__name__}: {exc}"}
        link.log(result["why"])
    finally:
        link.messages.flush()
        write_json(out/"result.json", result)
    return 0 if result.get("ok") else 1


def reference_subset(path: Path, model_name: str = "pi3c10"):
    """Read just selected reference rows, not all arrays at once. Keep exact dtypes."""
    import numpy as np
    with np.load(path, allow_pickle=False) as archive:
        reference = archive["logits"]
        n = len(reference)
        if n < 3:
            raise ValueError("Insufficient parity reference rows")
        indices = (0, n // 2, n - 1)
        if model_name != "pi3c10":
            kinds = archive["kind"]
            if model_name == "w_p3c10":
                # Official schema v2: MAP=6. These are actual map-screen rows.
                eligible = np.flatnonzero(kinds == 6)
            elif model_name == "v_c10":
                # Exported parity fixtures have step=-1 (not a game replay).
                # Prefer combat rows before playing any card, the closest fit
                # to the turn-start use of the V model; no synthetic history.
                scalars = archive["obs.scalars"]
                eligible = np.flatnonzero((kinds == 1) & (scalars[:, 9] > 0) & (scalars[:, 10] == 0))
                del scalars
            else:
                raise ValueError("Unknown reference model")
            if len(eligible) < 3 or "value_wnet" not in archive.files:
                raise ValueError("Missing fitted value references")
            indices = tuple(int(eligible[i]) for i in (0, len(eligible)//2, len(eligible)-1))
        vectors = {"logits": reference[list(indices)].copy()}
        if model_name != "pi3c10":
            vectors["value_wnet"] = archive["value_wnet"][list(indices)].copy()
        del reference
        for key in archive.files:
            if key.startswith("obs."):
                array = archive[key]
                if len(array) != n:
                    raise ValueError(f"Mismatched reference rows: {key}")
                vectors[key] = array[list(indices)].copy()
                del array
    return indices, vectors


def probe(root: Path, out: Path, profile: str = "full"):
    """Offline install smoke: real ARM64 NumPy + Rust imports and reference vectors."""
    import platform
    import numpy as np
    from sts_bridge.net import Net, greedy_action, NEG
    from sts_env._native import canonical_fields_json
    verify_models(root, profile)
    fields, digest = canonical_fields_json()
    report = {"status":"PASS", "platform":platform.machine(), "python":sys.version.split()[0],
              "numpy":np.__version__, "schema_digest":digest, "stdout_fileno":sys.stdout.fileno(),
              "profile":profile, "blas":str(np.show_config(mode="dicts").get("Build Dependencies",{}).get("blas",{}).get("name","unknown")),
              "models":[]}
    if sys.stdout.fileno() != 1:
        raise RuntimeError("CommunicationMod stdout must stay on fd 1")
    for name in profile_models(profile):
        path = root / "models" / name
        network = Net.load(path)
        indices, vectors = reference_subset(path / "parity.npz", name)
        for local_row, row in enumerate(indices):
            start = time.monotonic()
            obs = {k[4:]: v[local_row] for k, v in vectors.items() if k.startswith("obs.")}
            logits, value = network.forward(obs, obs["mask"])
            legal = obs["mask"] != 0
            ref = vectors["logits"][local_row]
            error = float(np.max(np.abs(logits[legal] - ref[legal])) / max(1, np.max(np.abs(ref[legal]))))
            actual, expected = int(greedy_action(logits)), int(greedy_action(ref))
            masked = bool(np.all(logits[~legal] == NEG))
            value_error = None
            if name != "pi3c10":
                # Actual display path is the macro value tower, including in combat.
                _, actual_value = network.forward(obs, obs["mask"], stack="macro")
                expected_value = float(vectors["value_wnet"][local_row])
                value_error = abs(actual_value-expected_value)/max(1.0,abs(expected_value))
            passed = actual == expected and masked and error < 1e-4 and (value_error is None or value_error < 1e-4)
            if not passed:
                report["status"] = "FAIL"
            report["models"].append({"name":name, "row":row, "action":actual, "expected":expected,
                                     "relative_error":error, "value_relative_error":value_error, "masked":masked, "seconds":round(time.monotonic()-start,3), "passed":passed})
        del network, vectors
    out.mkdir(parents=True, exist_ok=False)
    write_json(out / "probe.json", report)
    print(json.dumps(report, indent=2), flush=True)
    return 0 if report["status"] == "PASS" else 1


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=("prepare", "run", "probe"))
    parser.add_argument("root", type=Path)
    parser.add_argument("session", type=Path)
    parser.add_argument("port", type=int)
    parser.add_argument("--allow-autoplay", action="store_true")
    parser.add_argument("--profile", choices=tuple(PROFILES))
    args = parser.parse_args(argv)
    root, out = args.root.resolve(), args.session.resolve()
    if args.mode == "probe":
        return probe(root, out, args.profile or "full")
    if args.mode == "prepare":
        prepare(root, out, args.port, args.profile or "policy")
        return 0
    if args.profile is not None:
        parser.error("run uses the prepared session profile")
    return run(root, out, args.port, args.allow_autoplay)


if __name__ == "__main__":
    sys.exit(main())
