"""STL helpers for the mesh-import geometry: read a file's triangles (binary or ASCII) for validation and bounding
boxes, and write simple box meshes (used by tests and for the baseline-tile mesh example)."""
from __future__ import annotations

import struct
from pathlib import Path

import numpy as np

from bl4s.config import ConfigError


def read_stl(path) -> np.ndarray:
    """Triangles as an array [n, 3, 3] in file units. Raises ConfigError on a missing, empty or malformed file."""
    path = Path(path)
    if not path.is_file():
        raise ConfigError(f"mesh file not found: {path}")
    data = path.read_bytes()
    n_bin = struct.unpack("<I", data[80:84])[0] if len(data) >= 84 else -1
    is_ascii = data.startswith(b"solid") and len(data) != 84 + 50 * n_bin
    if is_ascii:
        verts = []
        for line in data.decode("ascii", errors="replace").splitlines():
            parts = line.split()
            if parts and parts[0] == "vertex":
                if len(parts) != 4:
                    raise ConfigError(f"{path}: malformed vertex line '{line.strip()}'")
                verts.append([float(x) for x in parts[1:]])
        if len(verts) % 3:
            raise ConfigError(f"{path}: vertex count {len(verts)} is not a multiple of 3")
        tris = np.array(verts, dtype=float).reshape(-1, 3, 3) if verts else np.zeros((0, 3, 3))
    else:
        if len(data) < 84 or len(data) != 84 + 50 * n_bin:
            raise ConfigError(f"{path}: not a valid binary STL (size does not match the triangle count)")
        rec = np.frombuffer(data[84:], dtype=np.dtype([("n", "<f4", 3), ("v", "<f4", (3, 3)), ("a", "<u2")]))
        tris = rec["v"].astype(float)
    if len(tris) == 0:
        raise ConfigError(f"{path}: no triangles")
    return tris


def bounding_box(tris: np.ndarray, scale: float = 1.0, offset=(0.0, 0.0, 0.0)) -> tuple[list, list]:
    """(lo, hi) in mm of the scaled and shifted mesh."""
    pts = tris.reshape(-1, 3) * scale + np.asarray(offset, dtype=float)
    return pts.min(axis=0).tolist(), pts.max(axis=0).tolist()


def box_triangles(lo, hi) -> np.ndarray:
    """12 outward-facing triangles of an axis-aligned box."""
    lo, hi = np.asarray(lo, float), np.asarray(hi, float)
    c = np.array([[lo[0] if not (i & 1) else hi[0], lo[1] if not (i & 2) else hi[1], lo[2] if not (i & 4) else hi[2]]
                  for i in range(8)])
    faces = [(0, 2, 3, 1), (4, 5, 7, 6), (0, 1, 5, 4), (2, 6, 7, 3), (0, 4, 6, 2), (1, 3, 7, 5)]  # -z +z -y +y -x +x
    tris = []
    for a, b, cc, d in faces:
        tris += [[c[a], c[b], c[cc]], [c[a], c[cc], c[d]]]
    return np.array(tris)


def write_stl(path, tris: np.ndarray, binary: bool = True, name: str = "part") -> None:
    path = Path(path)
    tris = np.asarray(tris, float)
    normals = np.cross(tris[:, 1] - tris[:, 0], tris[:, 2] - tris[:, 0])
    normals /= np.maximum(np.linalg.norm(normals, axis=1, keepdims=True), 1e-300)
    if binary:
        rec = np.zeros(len(tris), dtype=np.dtype([("n", "<f4", 3), ("v", "<f4", (3, 3)), ("a", "<u2")]))
        rec["n"], rec["v"] = normals, tris
        path.write_bytes(b"bl4s box mesh".ljust(80, b"\0") + struct.pack("<I", len(tris)) + rec.tobytes())
    else:
        lines = [f"solid {name}"]
        for n, t in zip(normals, tris):
            lines += [f"  facet normal {n[0]:.6e} {n[1]:.6e} {n[2]:.6e}", "    outer loop"]
            lines += [f"      vertex {v[0]:.6e} {v[1]:.6e} {v[2]:.6e}" for v in t]
            lines += ["    endloop", "  endfacet"]
        lines.append(f"endsolid {name}")
        path.write_text("\n".join(lines) + "\n")
