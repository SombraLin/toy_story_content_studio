#!/usr/bin/env python3
"""Regenerate Woody single-role native continuations using woody_speech_v1."""
from __future__ import annotations

import argparse
import copy
import datetime
import hashlib
import importlib.util
import json
import os
import shutil
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from studio.release_library import inventory, registry, update_pool
from studio.woody_speech_motion import generate_woody_speech_action


def _atomic(path: Path, raw: bytes) -> None:
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as handle:
        handle.write(raw)
        tmp = Path(handle.name)
    tmp.chmod(0o644)
    os.replace(tmp, path)


def _next_version(root: Path, data_dir: Path, reserve: bool) -> int:
    versions = [int(p.name[1:]) for p in root.glob("v*") if p.is_dir() and p.name[1:].isdigit()]
    counter = data_dir / "reserved-publication-version.json"
    latest = max(versions + [50003] + ([json.loads(counter.read_text())["last"]] if counter.exists() else []))
    version = latest + 1
    if version > 65535:
        raise ValueError("Publication version budget exhausted")
    if reserve:
        data_dir.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=data_dir, delete=False) as handle:
            handle.write(json.dumps({"last": version}).encode())
            tmp = Path(handle.name)
        tmp.chmod(0o600)
        os.replace(tmp, counter)
    return version


def _load_release_helper(peer: Path):
    bundle_script = peer / "scripts" / "release_bundle.py"
    if not bundle_script.is_file():
        return None
    spec = importlib.util.spec_from_file_location("release_bundle", bundle_script)
    helper = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(helper)
    return helper


def regenerate(
    peer: Path,
    data_dir: Path,
    *,
    include_disabled: bool = False,
    dry_run: bool = False,
) -> dict:
    peer = Path(peer)
    data_dir = Path(data_dir)
    root = peer / "assets" / "peer-greetings"
    if str(peer) not in sys.path:
        sys.path.append(str(peer))
    from realtime_mock.peer_greetings import full_script, read_pack, resolve

    helper = _load_release_helper(peer)
    if helper is not None and (peer / "release-manifest.json").is_file():
        helper.verify(peer)

    items = inventory(root)["contents"]
    targets = []
    for item in items:
        if item.get("creation_mode", "native") != "native":
            continue
        if item.get("performance_mode") != "solo" or item.get("main_role") != "woody":
            continue
        if not include_disabled and not item.get("enabled"):
            continue
        engines = [
            line.get("action_diagnostics", {}).get("engine")
            for line in item.get("lines", [])
        ]
        if engines and all(e == "woody_speech_v1" for e in engines):
            continue
        targets.append(item)

    if dry_run:
        return {
            "dry_run": True,
            "count": len(targets),
            "targets": [
                {
                    "version": t["version"],
                    "script_id": t["script_id"],
                    "source": t["source"],
                    "title": t["title"],
                    "enabled": t["enabled"],
                }
                for t in targets
            ],
        }

    if not targets:
        return {"dry_run": False, "regenerated": [], "count": 0}

    stamp = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    backup = peer / "backups" / f"woody-solo-regen-{stamp}"
    backup.mkdir(mode=0o700, parents=True, exist_ok=True)
    registry_path = root / "latest.json"
    bindings_path = root / "device-bindings.json"
    manifest_path = peer / "release-manifest.json"
    saved = {}
    for p in (registry_path, bindings_path, manifest_path):
        saved[p] = p.read_bytes() if p.exists() else None
        if saved[p] is not None:
            (backup / p.name).write_bytes(saved[p])

    created_dirs: list[Path] = []
    regenerated: list[dict] = []
    pool = registry(root)
    bindings = json.loads(bindings_path.read_text()) if bindings_path.exists() else {"schema_version": 1, "bindings": {}}

    try:
        for item in targets:
            old_version = item["version"]
            sid = item["script_id"]
            old_dir = root / f"v{old_version}"
            old_manifest = json.loads((old_dir / "manifest.json").read_text(encoding="utf-8"))
            script_id_str = f"wb_greeting_{sid:02d}"

            new_version = _next_version(root, data_dir, reserve=True)
            new_dir = root / f"v{new_version}"
            if new_dir.exists():
                raise ValueError(f"Target version directory already exists: v{new_version}")

            new_manifest = copy.deepcopy(old_manifest)
            new_manifest["version"] = new_version
            new_manifest.setdefault("studio", {})["regenerated_from"] = {
                "version": old_version,
                "script_id": sid,
                "reason": "woody_speech_v1",
            }

            with tempfile.TemporaryDirectory(prefix=f".regen-v{new_version}-", dir=root) as tmp:
                stage = Path(tmp) / "pack"
                stage.mkdir(parents=True)
                script = next(s for s in new_manifest["scripts"] if s["id"] == script_id_str)
                for line in script["lines"]:
                    _, src_audio = resolve(root, f"v{old_version}/" + line["file"])
                    audio_bytes = src_audio.read_bytes()
                    if len(audio_bytes) != line["bytes"] or hashlib.sha256(audio_bytes).hexdigest() != line["sha256"]:
                        raise ValueError(f"Corrupt source audio in v{old_version}: {line['file']}")

                    dst_audio = stage / line["file"]
                    dst_audio.parent.mkdir(parents=True, exist_ok=True)
                    dst_audio.write_bytes(audio_bytes)

                    action_rel = str(Path(line["file"]).with_suffix(".bin"))
                    seed_material = f"{line['sha256']}:{line.get('emotion', 'neutral')}:{line.get('text', '')}"
                    binary, diagnostics = generate_woody_speech_action(
                        dst_audio,
                        int(line["audio_duration_ms"]),
                        emotion=line.get("emotion", "neutral"),
                        text=line.get("text", ""),
                        audio_code=0x0201,
                        seed_material=seed_material,
                    )
                    dst_action = stage / action_rel
                    dst_action.write_bytes(binary)
                    line["action"] = {
                        "file": action_rel,
                        "sha256": hashlib.sha256(binary).hexdigest(),
                        "bytes": len(binary),
                    }
                    line["action_diagnostics"] = diagnostics

                (stage / "manifest.json").write_text(
                    json.dumps(new_manifest, ensure_ascii=False, indent=2) + "\n",
                    encoding="utf-8",
                )
                for p in stage.rglob("*"):
                    p.chmod(0o755 if p.is_dir() else 0o644)
                stage.chmod(0o755)
                stage.rename(new_dir)
                created_dirs.append(new_dir)

            read_pack(root, new_version)
            full_script(root, new_version, sid)

            if item["enabled"]:
                published_at = item.get("published_at") or time.time()
                pool, bindings, _ = update_pool(root, old_version, sid, False, pool_override=pool)
                pool, bindings, pool_res = update_pool(
                    root,
                    new_version,
                    sid,
                    True,
                    published_at=published_at,
                    pool_override=pool,
                )
            else:
                pool_res = {"version": new_version, "script_id": sid, "enabled": False}

            regenerated.append({
                "source": item["source"],
                "title": item["title"],
                "old_version": old_version,
                "new_version": new_version,
                "script_id": sid,
                "enabled": item["enabled"],
                "engines": [l["action_diagnostics"]["source_action"] for l in script["lines"]],
                "pool": pool_res,
            })

        _atomic(registry_path, (json.dumps(pool, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
        _atomic(bindings_path, (json.dumps(bindings, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))

        if helper is not None and manifest_path.is_file():
            managed = helper.managed(peer)
            digest = helper.digest(managed)
            release = json.loads(manifest_path.read_text(encoding="utf-8"))
            release.update(
                files=managed,
                content_sha256=digest,
                release_id=f"realtime-19780-{stamp}-{digest[:12]}",
            )
            _atomic(manifest_path, (json.dumps(release, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
            helper.verify(peer)

        return {
            "dry_run": False,
            "count": len(regenerated),
            "backup": str(backup),
            "regenerated": regenerated,
        }
    except Exception:
        for d in created_dirs:
            shutil.rmtree(d, ignore_errors=True)
        for p, raw in saved.items():
            if raw is None:
                p.unlink(missing_ok=True)
            else:
                _atomic(p, raw)
        raise


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--peer", type=Path, default=Path("/opt/aliyun_realtime_dual"))
    parser.add_argument("--data", type=Path, default=Path("/var/lib/toy_story_content_studio"))
    parser.add_argument("--include-disabled", action="store_true")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    result = regenerate(
        args.peer,
        args.data,
        include_disabled=args.include_disabled,
        dry_run=args.dry_run,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
