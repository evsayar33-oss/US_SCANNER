"""Lossless FSI checkpoint transport. Prior Git commits and receipts are authoritative."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import tempfile

MIB = 1024 * 1024
SHARD_BYTES = 4 * MIB
SPLIT_AT = 8 * MIB
MAX_BYTES = 128 * MIB
SCHEMA = "fsi.checkpoint.v1"
PART = re.compile(r"checkpoint/part-[0-9]{6}\.bin")
RECEIPT = re.compile(r"receipts/[0-9]{4}-[0-9]{2}/[0-9]+-[0-9]+\.json")


def memory_available():
    values = []
    try:
        for line in Path("/proc/meminfo").read_text().splitlines():
            if line.startswith("MemAvailable:"):
                values.append(int(line.split()[1]) * 1024)
                break
    except (OSError, ValueError):
        pass
    try:
        limit = Path("/sys/fs/cgroup/memory.max").read_text().strip()
        if limit != "max":
            values.append(max(0, int(limit) - int(Path("/sys/fs/cgroup/memory.current").read_text())))
    except (OSError, ValueError):
        pass
    return min(values) if values else None


def require_capacity(size, directory):
    if type(size) is not int or not 0 < size <= MAX_BYTES:
        raise ValueError("FSI_STATE_CAPACITY: outside bounded logical size")
    free = memory_available()
    if free is None and size > SPLIT_AT:
        raise ValueError("FSI_STATE_CAPACITY: memory headroom unknown")
    if free is not None and free < 12 * size + 256 * MIB:
        raise ValueError("FSI_STATE_CAPACITY: insufficient measured memory")
    if shutil.disk_usage(directory).free < 4 * size + 64 * MIB:
        raise ValueError("FSI_STATE_CAPACITY: insufficient measured disk")


def digest(path):
    h = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for chunk in iter(lambda: stream.read(MIB), b""):
            h.update(chunk)
    return h.hexdigest()


def descriptor(path):
    return {"bytes": path.stat().st_size, "sha256": digest(path)}


def checked(path, expected):
    if not path.is_file() or path.is_symlink() or descriptor(path) != expected:
        raise ValueError("FSI_CHECKPOINT_INTEGRITY: missing or altered file")


def atomic_bytes(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        tmp = Path(stream.name)
        try:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
            stream.close()
            os.replace(tmp, path)
        finally:
            tmp.unlink(missing_ok=True)


def restore(store, destination):
    store, destination = Path(store), Path(destination)
    index = store / "checkpoint.json"
    if not index.exists():
        if (store / "checkpoint").exists():
            raise ValueError("FSI_CHECKPOINT_INTEGRITY: missing manifest")
        source = store / "state.json"
        require_capacity(source.stat().st_size, destination.parent)
        atomic_bytes(destination, source.read_bytes())
        return "LEGACY_UNSEALED"
    if index.stat().st_size > 256 * 1024:
        raise ValueError("FSI_CHECKPOINT_INTEGRITY: oversized manifest")
    manifest = json.loads(index.read_text())
    if manifest.get("schema") != SCHEMA:
        raise ValueError("FSI_CHECKPOINT_INTEGRITY: invalid schema")
    state = manifest["state"]
    size = state["bytes"]
    require_capacity(size, destination.parent)
    checked(store / "latest.json", manifest["latest"])
    receipt = manifest.get("receipt")
    if receipt is not None:
        if not RECEIPT.fullmatch(receipt["path"]):
            raise ValueError("FSI_CHECKPOINT_INTEGRITY: invalid receipt path")
        checked(store / receipt["path"], receipt["file"])
    parts = manifest["parts"]
    if not parts:
        source = store / "state.json"
        checked(source, state)
        atomic_bytes(destination, source.read_bytes())
    else:
        if len(parts) != (size + SHARD_BYTES - 1) // SHARD_BYTES or (store / "state.json").exists():
            raise ValueError("FSI_CHECKPOINT_INTEGRITY: inconsistent parts")
        with tempfile.NamedTemporaryFile(dir=destination.parent, delete=False) as stream:
            tmp = Path(stream.name)
            try:
                for i, item in enumerate(parts):
                    path = f"checkpoint/part-{i:06d}.bin"
                    if item["path"] != path or item["file"]["bytes"] != min(SHARD_BYTES, size-i*SHARD_BYTES):
                        raise ValueError("FSI_CHECKPOINT_INTEGRITY: invalid part")
                    source = store / path
                    checked(source, item["file"])
                    with source.open("rb") as src:
                        shutil.copyfileobj(src, stream, MIB)
                stream.flush()
                os.fsync(stream.fileno())
                stream.close()
                checked(tmp, state)
                os.replace(tmp, destination)
            finally:
                tmp.unlink(missing_ok=True)
    checked(destination, state)
    return "SHA256_VERIFIED"


def pack(source, store, receipt_path=None):
    source, store = Path(source), Path(store)
    require_capacity(source.stat().st_size, store)
    state = descriptor(source)
    parts = []
    if state["bytes"] <= SPLIT_AT:
        atomic_bytes(store / "state.json", source.read_bytes())
    else:
        with source.open("rb") as stream:
            i = 0
            while chunk := stream.read(SHARD_BYTES):
                name = f"checkpoint/part-{i:06d}.bin"
                target = store / name
                sha = hashlib.sha256(chunk).hexdigest()
                if not target.is_file() or descriptor(target) != {"bytes":len(chunk),"sha256":sha}:
                    atomic_bytes(target, chunk)
                parts.append({"path": name, "file": descriptor(target)})
                i += 1
        (store / "state.json").unlink(missing_ok=True)
    wanted = {p["path"] for p in parts}
    for path in (store / "checkpoint").glob("part-*.bin"):
        relative = path.relative_to(store).as_posix()
        if PART.fullmatch(relative) and relative not in wanted:
            path.unlink()  # obsolete active transport only; all prior commits remain
    receipt = None
    if receipt_path:
        if not RECEIPT.fullmatch(receipt_path):
            raise ValueError("invalid receipt path")
        receipt = {"path": receipt_path, "file": descriptor(store / receipt_path)}
    manifest = {"schema":SCHEMA, "state":state, "latest":descriptor(store / "latest.json"),
                "receipt":receipt, "parts":parts}
    atomic_bytes(store / "checkpoint.json", (json.dumps(manifest, sort_keys=True, separators=(",",":"))+"\n").encode())
    with tempfile.TemporaryDirectory(dir=store.parent) as tmp:
        target = Path(tmp) / "state.json"
        if restore(store, target) != "SHA256_VERIFIED":
            raise ValueError("FSI_CHECKPOINT_INTEGRITY: roundtrip unverified")
        checked(target, state)
    print(json.dumps({"checkpoint":"SHA256_VERIFIED","logical_bytes":state["bytes"],"parts":len(parts),
                      "sha256":state["sha256"]},sort_keys=True))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=["pack","restore"])
    parser.add_argument("store", type=Path)
    parser.add_argument("state", type=Path)
    parser.add_argument("--receipt")
    args = parser.parse_args()
    if args.mode == "pack":
        pack(args.state,args.store,args.receipt)
    else:
        print(restore(args.store,args.state))


if __name__ == "__main__":
    main()
