"""G-F.1: copia y restauración consistentes del volumen del ATS piloto (pilot_data).

Se ejecuta dentro de un contenedor auxiliar con Python (la imagen del backend), con el volumen montado:

  python pilot_data.py backup  <dir_datos> <dir_salida>              copia en línea + verificación; JSON en stdout
  python pilot_data.py restore <dir_entrada> <dir_datos> <manifiesto> [uid:gid]
                                                                     restaura en un directorio VACÍO, deja los datos
                                                                     del usuario indicado y verifica
  python pilot_data.py inspect <dir_datos>                            integridad y conteos (solo lectura)
  python pilot_data.py seed-synthetic <dir_datos> <n>                 SOLO PRUEBAS: datos sintéticos con el esquema real
  python pilot_data.py write-loop <dir_datos> <segundos>              SOLO PRUEBAS: escrituras concurrentes

Consistencia:
- pilot.db es SQLite en modo WAL y el servidor escribe en autocommit. No se copian los archivos pilot.db/-wal/-shm:
  se usa la API de copia en línea de SQLite (Connection.backup), que produce una copia transaccionalmente consistente
  aunque el servidor siga escribiendo. La fuente se abre en modo solo lectura (mode=ro).
- La copia se deja autónoma (journal_mode=DELETE: sin -wal ni -shm) y se verifica con PRAGMA integrity_check.
- El servidor escribe los adjuntos ANTES de insertar la fila; por eso se copia primero la base y después los adjuntos:
  toda postulación de la copia tiene sus archivos (puede sobrar alguno de una postulación posterior, nunca faltar).
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import sqlite3
import sys
import tarfile
import time
from pathlib import Path

DB_NAME = "pilot.db"
DB_FILES = {DB_NAME, f"{DB_NAME}-wal", f"{DB_NAME}-shm", f"{DB_NAME}-journal"}


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def summarize(conn: sqlite3.Connection) -> dict:
    """Integridad, conteos por tabla y huellas del contenido (sin exponer el contenido)."""
    integrity = "; ".join(row[0] for row in conn.execute("PRAGMA integrity_check"))
    tables = {name: conn.execute(f'SELECT count(*) FROM "{name}"').fetchone()[0]
              for (name,) in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table' "
                                          "AND name NOT LIKE 'sqlite_%' ORDER BY name")}
    digests = {}
    if "applications" in tables:
        rows = conn.execute("SELECT receipt_id, idempotency_key, payload_sha256 FROM applications ORDER BY receipt_id")
        digests["applications"] = hashlib.sha256("\n".join("|".join(r) for r in rows).encode()).hexdigest()
    if "attempts" in tables:
        rows = conn.execute("SELECT idempotency_key, count FROM attempts ORDER BY idempotency_key")
        digests["attempts"] = hashlib.sha256("\n".join(f"{k}|{c}" for k, c in rows).encode()).hexdigest()
    return {"integrity": integrity, "tables": tables, "digests": digests}


def attachment_files(data: Path) -> list[Path]:
    return sorted(p for p in data.rglob("*") if p.is_file() and not (p.parent == data and p.name in DB_FILES))


def backup(data: Path, out: Path) -> int:
    source_path = data / DB_NAME
    if not source_path.is_file():
        print(json.dumps({"included": False, "reason": f"no existe {DB_NAME} en el volumen"}))
        return 0
    out.mkdir(parents=True, exist_ok=True)
    copy_path, files_path = out / DB_NAME, out / "pilot_files.tgz"
    for path in (copy_path, files_path):
        path.unlink(missing_ok=True)
    source = sqlite3.connect(f"file:{source_path}?mode=ro", uri=True, timeout=30)
    copy = sqlite3.connect(copy_path)
    try:
        journal_mode = source.execute("PRAGMA journal_mode").fetchone()[0]
        source.backup(copy)  # API de copia en línea: consistente aunque el servidor escriba
    finally:
        source.close()
    copy.execute("PRAGMA journal_mode=DELETE")  # copia autónoma: sin -wal ni -shm
    summary = summarize(copy)
    copy.close()
    files = attachment_files(data)  # después de la base: ver «Consistencia»
    with tarfile.open(files_path, "w:gz") as tar:
        for path in files:
            tar.add(path, arcname=path.relative_to(data).as_posix(), recursive=False)
    result = {"included": True, "sqlite_version": sqlite3.sqlite_version, "source_journal_mode": journal_mode,
              "method": "sqlite3 Connection.backup (copia en línea)", **summary,
              "files_count": len(files), "files_bytes": sum(p.stat().st_size for p in files),
              "sha256": {DB_NAME: sha256_file(copy_path), "pilot_files.tgz": sha256_file(files_path)},
              "db_bytes": copy_path.stat().st_size}
    print(json.dumps(result))
    return 0 if summary["integrity"] == "ok" else 2


def _safe_members(tar: tarfile.TarFile):
    for member in tar.getmembers():
        name = Path(member.name)
        if name.is_absolute() or ".." in name.parts or not (member.isfile() or member.isdir()):
            raise ValueError(f"entrada no permitida en el archivo de adjuntos: {member.name}")
        yield member


def _chown_tree(root: Path, owner: str) -> None:
    uid, gid = (int(part) for part in owner.split(":"))
    for path in [root, *root.rglob("*")]:
        os.chown(path, uid, gid, follow_symlinks=False)


def restore(source: Path, data: Path, manifest_path: Path, owner: str | None = None) -> int:
    expected = json.loads(manifest_path.read_text(encoding="utf-8"))
    problems = []
    leftovers = [p.name for p in data.iterdir() if p.name != "lost+found"] if data.exists() else []
    if leftovers:
        print(json.dumps({"ok": False, "problems": [f"el destino no está vacío ({len(leftovers)} entradas): no se sobrescribe"]}))
        return 3
    for name, digest in expected["sha256"].items():
        if sha256_file(source / name) != digest:
            problems.append(f"SHA-256 distinto en {name}")
    if problems:
        print(json.dumps({"ok": False, "problems": problems}))
        return 4
    data.mkdir(parents=True, exist_ok=True)
    with tarfile.open(source / "pilot_files.tgz", "r:gz") as tar:
        tar.extractall(data, members=list(_safe_members(tar)))
    shutil.copyfile(source / DB_NAME, data / DB_NAME)
    if owner:  # el servicio corre sin root: los datos restaurados deben ser suyos (incluido el directorio, para el WAL)
        _chown_tree(data, owner)
    conn = sqlite3.connect(f"file:{data / DB_NAME}?mode=ro", uri=True)
    summary = summarize(conn)
    conn.close()
    files = attachment_files(data)
    actual = {**summary, "files_count": len(files), "files_bytes": sum(p.stat().st_size for p in files)}
    if actual["integrity"] != "ok":
        problems.append(f"integrity_check: {actual['integrity']}")
    for key in ("tables", "digests", "files_count", "files_bytes"):
        if actual[key] != expected[key]:
            problems.append(f"{key}: esperado {expected[key]}, restaurado {actual[key]}")
    print(json.dumps({"ok": not problems, "problems": problems, "restored": actual}))
    return 0 if not problems else 5


def inspect(data: Path) -> int:
    path = data / DB_NAME
    if not path.is_file():
        print(json.dumps({"exists": False}))
        return 0
    conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=30)
    summary = summarize(conn)
    conn.close()
    files = attachment_files(data)
    print(json.dumps({"exists": True, **summary, "files_count": len(files)}))
    return 0


def _server_connection(data: Path) -> sqlite3.Connection:
    # Crea el esquema con el código real del servidor (sin duplicarlo aquí).
    os.environ["PILOT_DATA_DIR"] = str(data)
    sys.path.insert(0, "/app")
    from app.pilot_ats import server  # noqa: PLC0415
    return server._conn


def _insert_synthetic(conn: sqlite3.Connection, data: Path, index: int) -> None:
    receipt = f"PIL-SINT{index:08d}"
    folder = data / "files" / receipt
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "resume.pdf").write_bytes(f"%PDF-1.4 sintetico {index}\n".encode())  # adjunto antes que la fila (como el servidor)
    body = json.dumps({"receipt_id": receipt, "status": "received", "job_id": "PILOT-PY-JR", "synthetic": True})
    payload = hashlib.sha256(body.encode()).hexdigest()
    conn.execute("INSERT INTO applications VALUES (?, ?, ?, ?, ?, ?)",
                 (receipt, f"sintetico-{index:012d}", "PILOT-PY-JR", payload, "2026-01-01T00:00:00+00:00", body))
    conn.execute("INSERT INTO attempts VALUES (?, 1) ON CONFLICT(idempotency_key) DO UPDATE SET count = count + 1",
                 (f"sintetico-{index:012d}",))


def seed_synthetic(data: Path, count: int) -> int:
    conn = _server_connection(data)
    for index in range(count):
        _insert_synthetic(conn, data, index)
    print(json.dumps({"seeded": count}))
    return 0


def write_loop(data: Path, seconds: float) -> int:
    conn = _server_connection(data)
    start = conn.execute("SELECT count(*) FROM applications").fetchone()[0]
    deadline, index = time.monotonic() + seconds, 1_000_000 + start
    while time.monotonic() < deadline:
        _insert_synthetic(conn, data, index)
        index += 1
        time.sleep(0.02)
    print(json.dumps({"written": index - 1_000_000 - start}))
    return 0


def main(argv: list[str]) -> int:
    command = argv[1] if len(argv) > 1 else ""
    if command == "backup" and len(argv) == 4:
        return backup(Path(argv[2]), Path(argv[3]))
    if command == "restore" and len(argv) in (5, 6):
        return restore(Path(argv[2]), Path(argv[3]), Path(argv[4]), argv[5] if len(argv) == 6 else None)
    if command == "inspect" and len(argv) == 3:
        return inspect(Path(argv[2]))
    if command == "seed-synthetic" and len(argv) == 4:
        return seed_synthetic(Path(argv[2]), int(argv[3]))
    if command == "write-loop" and len(argv) == 4:
        return write_loop(Path(argv[2]), float(argv[3]))
    print(__doc__, file=sys.stderr)
    return 64


if __name__ == "__main__":
    sys.exit(main(sys.argv))
