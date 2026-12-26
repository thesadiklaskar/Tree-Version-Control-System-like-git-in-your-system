"""Cryptographic SHA-256 object store, zlib compression, and path safety."""

import hashlib
import json
import os
import zlib

from .lock import write_atomic

CHUNK_SIZE = 65536


class CorruptObjectError(Exception):
    """Raised when an object in .tree/objects fails SHA-256 verification."""


class UnsafePathError(ValueError):
    """Raised when a path escapes the repository root or targets VCS internals."""


def normalize_rel_path(rel_path: str) -> str:
    """Normalize relative path separators to forward slashes without leading './'."""
    p = rel_path.replace("\\", "/").strip()
    while p.startswith("./"):
        p = p[2:]
    if p == ".":
        return ""
    return p.strip("/")


def safe_repo_path(repo_root: str, rel_path: str) -> str:
    """Resolve rel_path inside repo_root while blocking path traversal and VCS internals."""
    norm = normalize_rel_path(rel_path)
    if not norm:
        raise UnsafePathError("Empty relative path.")
    if os.path.isabs(rel_path) or (len(norm) >= 2 and norm[1] == ":"):
        raise UnsafePathError(f"Absolute path not permitted: {rel_path}")
    parts = norm.split("/")
    if any(part in ("..", "") for part in parts):
        raise UnsafePathError(f"Unsafe path segment in: {rel_path}")
    if parts[0] in (".tree", ".git"):
        raise UnsafePathError(f"Refusing to touch internal VCS directory: {rel_path}")

    root_real = os.path.realpath(repo_root)
    candidate = os.path.realpath(os.path.join(root_real, *parts))
    if candidate != root_real and not candidate.startswith(root_real + os.sep):
        raise UnsafePathError(f"Path escapes repository root: {rel_path}")
    return candidate


def hash_object_bytes(obj_type: str, data: bytes) -> str:
    """Compute SHA-256 hash over typed object payload (type size\\0data)."""
    header = f"{obj_type} {len(data)}\0".encode("utf-8")
    return hashlib.sha256(header + data).hexdigest()


def hash_file_blob(filepath: str) -> str:
    """Stream-compute SHA-256 blob hash for a file on disk."""
    size = os.path.getsize(filepath)
    sha = hashlib.sha256()
    sha.update(f"blob {size}\0".encode("utf-8"))
    with open(filepath, "rb") as f:
        while True:
            chunk = f.read(CHUNK_SIZE)
            if not chunk:
                break
            sha.update(chunk)
    return sha.hexdigest()


def _object_path(repo_root: str, obj_hash: str) -> str:
    return os.path.join(repo_root, ".tree", "objects", obj_hash[:2], obj_hash[2:])


def _legacy_object_path(repo_root: str, obj_hash: str) -> str:
    return os.path.join(repo_root, ".tree", "objects", obj_hash)


def write_object(repo_root: str, obj_type: str, data: bytes) -> str:
    """Compress and atomically store a typed object in .tree/objects/."""
    obj_hash = hash_object_bytes(obj_type, data)
    dest = _object_path(repo_root, obj_hash)
    if os.path.exists(dest):
        return obj_hash
    os.makedirs(os.path.dirname(dest), exist_ok=True)
    header = f"{obj_type} {len(data)}\0".encode("utf-8")
    compressed = zlib.compress(header + data, level=6)
    write_atomic(dest, compressed, mode="wb")
    return obj_hash


def write_blob_from_file(repo_root: str, filepath: str) -> str:
    """Read a file and store it as a compressed blob object."""
    with open(filepath, "rb") as f:
        data = f.read()
    return write_object(repo_root, "blob", data)


def write_json_object(repo_root: str, obj_type: str, payload: dict) -> str:
    """Serialize a dict deterministically as JSON and store it."""
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return write_object(repo_root, obj_type, raw)


def read_object(repo_root: str, obj_hash: str) -> tuple[str, bytes]:
    """Read, decompress, and cryptographically verify an object."""
    path = _object_path(repo_root, obj_hash)
    if os.path.isfile(path):
        with open(path, "rb") as f:
            compressed = f.read()
        try:
            raw = zlib.decompress(compressed)
        except zlib.error as exc:
            raise CorruptObjectError(f"Corrupt zlib stream for {obj_hash}: {exc}") from exc
        nul = raw.find(b"\0")
        if nul == -1:
            raise CorruptObjectError(f"Missing object header in {obj_hash}")
        header = raw[:nul].decode("utf-8", errors="replace")
        parts = header.split(" ", 1)
        if len(parts) != 2 or not parts[1].isdigit():
            raise CorruptObjectError(f"Malformed object header in {obj_hash}: {header}")
        obj_type, expected_len = parts[0], int(parts[1])
        body = raw[nul + 1 :]
        if len(body) != expected_len:
            raise CorruptObjectError(
                f"Size mismatch for {obj_hash}: expected {expected_len}, got {len(body)}"
            )
        actual_hash = hashlib.sha256(raw).hexdigest()
        if actual_hash != obj_hash:
            raise CorruptObjectError(
                f"SHA-256 verification failed for {obj_hash}: got {actual_hash}"
            )
        return obj_type, body

    # Fallback: legacy v1.0.0 uncompressed SHA-1 object at .tree/objects/<hash>
    legacy_path = _legacy_object_path(repo_root, obj_hash)
    if os.path.isfile(legacy_path):
        with open(legacy_path, "rb") as f:
            data = f.read()
        try:
            parsed = json.loads(data.decode("utf-8"))
            if isinstance(parsed, dict) and "tree" in parsed and "message" in parsed:
                return "commit", data
        except Exception:
            pass
        return "blob", data

    raise FileNotFoundError(f"Object not found: {obj_hash}")


def read_json_object(repo_root: str, obj_hash: str) -> tuple[str, dict]:
    """Read and parse a JSON-encoded TreeVCS object (commit/tag/tree)."""
    obj_type, data = read_object(repo_root, obj_hash)
    return obj_type, json.loads(data.decode("utf-8"))


def object_exists(repo_root: str, obj_hash: str) -> bool:
    """Return True if object exists in fanout or legacy store."""
    return os.path.isfile(_object_path(repo_root, obj_hash)) or os.path.isfile(
        _legacy_object_path(repo_root, obj_hash)
    )


def list_all_object_hashes(repo_root: str) -> list[str]:
    """Return all object hashes stored in .tree/objects/."""
    objects_dir = os.path.join(repo_root, ".tree", "objects")
    if not os.path.isdir(objects_dir):
        return []
    hashes = []
    for entry in os.listdir(objects_dir):
        full = os.path.join(objects_dir, entry)
        if len(entry) == 2 and os.path.isdir(full):
            for rest in os.listdir(full):
                if os.path.isfile(os.path.join(full, rest)):
                    hashes.append(entry + rest)
        elif len(entry) in (40, 64) and os.path.isfile(full):
            hashes.append(entry)
    return sorted(hashes)


def verify_object_store(repo_root: str) -> tuple[int, list[str]]:
    """Verify integrity of every object in .tree/objects. Returns (checked_count, errors)."""
    hashes = list_all_object_hashes(repo_root)
    errors = []
    for h in hashes:
        try:
            read_object(repo_root, h)
        except Exception as exc:
            errors.append(f"{h}: {exc}")
    return len(hashes), errors
