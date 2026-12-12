# /// script
# requires-python = ">=3.12"
# dependencies = ["cryptography>=45,<49"]
# ///
"""Offline verification and recovery of the OCEAN cold volume snapshot."""

import argparse
import hashlib
import io
import os
import sqlite3
import tempfile
import zipfile
from contextlib import closing
from getpass import getpass
from pathlib import Path

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

HEADER = b"OCEAN-COLD-1\x00"
DB = "ocean-local.db"
MEMBERS = {DB, DB + "-wal", DB + "-shm", DB + "-journal"}
MAX_BYTES = 100 * 1024 * 1024


def unpack(snapshot: Path, password: bytes, directory: Path) -> None:
    if not snapshot.is_file() or snapshot.stat().st_size > MAX_BYTES:
        raise ValueError("Invalid snapshot size")
    blob = snapshot.read_bytes()
    start = len(HEADER)
    if not blob.startswith(HEADER) or len(blob) < start + 44:
        raise ValueError("Unknown snapshot format")
    salt, nonce = blob[start : start + 16], blob[start + 16 : start + 28]
    key = hashlib.scrypt(
        password,
        salt=HEADER + salt,
        n=32768,
        r=8,
        p=1,
        maxmem=64 * 1024 * 1024,
        dklen=32,
    )
    content = AESGCM(key).decrypt(nonce, blob[start + 28 :], HEADER)
    with zipfile.ZipFile(io.BytesIO(content)) as archive:
        names = set(archive.namelist())
        if (
            DB not in names
            or names - MEMBERS
            or len(names) != len(archive.infolist())
            or sum(member.file_size for member in archive.infolist()) > MAX_BYTES
        ):
            raise ValueError("Unexpected snapshot contents")
        # SQLite rebuilds the WAL index on open. Keep the WAL and any rollback journal.
        for name in names - {DB + "-shm"}:
            with (directory / name).open("xb") as output:
                output.write(archive.read(name))


def verify(db: sqlite3.Connection) -> None:
    db.execute("PRAGMA trusted_schema=OFF")
    if db.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
        raise ValueError("SQLite integrity check failed")
    if db.execute("PRAGMA foreign_key_check").fetchone() is not None:
        raise ValueError("SQLite foreign key check failed")
    if db.execute("SELECT version_num FROM alembic_version").fetchall() != [("7c8d9e0f1a2b",)]:
        raise ValueError("Unexpected schema version for the cold snapshot")


def recover(snapshot: Path, password: bytes, destination: Path | None = None) -> None:
    """Only publish a verified SQLite file in a new, owner-only directory."""
    with tempfile.TemporaryDirectory() as location:
        directory = Path(location)
        unpack(snapshot, password, directory)
        with closing(sqlite3.connect(directory / DB)) as source:
            verify(source)
            if destination is None:
                return
            # A fresh directory prevents collisions with an existing DB or its WAL files.
            destination.mkdir(mode=0o700, exist_ok=False)
            staging = destination / "restoring.db"
            with closing(sqlite3.connect(staging)) as restored:
                source.backup(restored)
                restored.execute("PRAGMA journal_mode=DELETE")
                verify(restored)
            staging.chmod(0o600)
            os.link(staging, destination / DB)
            staging.unlink()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("snapshot", type=Path)
    parser.add_argument("--output", type=Path, help="Optional new directory for a recovered copy")
    args = parser.parse_args()
    password = os.getenv("OCEAN_ANALYTICS_PEPPER") or getpass("Snapshot-time analytics pepper: ")
    try:
        recover(args.snapshot, password.encode(), args.output)
    except InvalidTag:
        raise SystemExit("Authentication failed. Check the snapshot and its key.") from None
    except FileExistsError:
        raise SystemExit("Choose a new directory. Existing files were left in place.") from None
    except (OSError, sqlite3.Error, ValueError, zipfile.BadZipFile) as error:
        raise SystemExit(f"Recovery failed ({type(error).__name__}).") from None
    print("Snapshot authenticated. SQLite integrity, references and schema verified.")
    if args.output:
        print(f"Offline database written to {args.output / DB}")


if __name__ == "__main__":
    main()
