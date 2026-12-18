"""Which database the app uses: the local file (default) or a shared SQL Server.

Saved as database.json in the app folder. A SQL login password is only saved when the
user ticks "remember", encrypted for the current Windows user with DPAPI; on other
systems it is never written to disk.
"""

from __future__ import annotations

import base64
import json
import sys
from dataclasses import asdict, dataclass
from pathlib import Path

from mrp_app.storage.db import Store, sqlserver_url


@dataclass
class DatabaseConfig:
    kind: str = "local"  # "local" or "sqlserver"
    server: str = ""  # e.g. SRV01\\SQLEXPRESS or 10.0.0.5,1433
    database: str = "MRP"
    user: str = ""  # empty: Windows sign-in
    encrypt: bool = False
    password_dpapi: str = ""  # base64 of the DPAPI blob, Windows only

    @classmethod
    def load(cls, path: Path) -> "DatabaseConfig":
        try:
            data = json.loads(Path(path).read_text(encoding="utf-8"))
            return cls(**{k: v for k, v in data.items() if k in cls.__dataclass_fields__})
        except (OSError, ValueError, TypeError):
            return cls()

    def save(self, path: Path) -> None:
        Path(path).write_text(json.dumps(asdict(self), indent=2), encoding="utf-8")

    @property
    def label(self) -> str:
        return "Local file" if self.kind == "local" else f"SQL Server {self.server}/{self.database}"

    # -- password ---------------------------------------------------------------
    def remember_password(self, password: str) -> bool:
        blob = _protect(password.encode("utf-8"))
        self.password_dpapi = base64.b64encode(blob).decode() if blob else ""
        return bool(blob)

    def saved_password(self) -> str:
        if not self.password_dpapi:
            return ""
        raw = _unprotect(base64.b64decode(self.password_dpapi))
        return raw.decode("utf-8") if raw else ""


def open_store(config: DatabaseConfig, local_path: Path, password: str | None = None) -> Store:
    """Open the configured workspace. Raises on a server that can't be reached."""
    if config.kind != "sqlserver":
        return Store(local_path)
    pw = password if password is not None else config.saved_password()
    store = Store(url=sqlserver_url(config.server, config.database, config.user, pw, encrypt=config.encrypt))
    return store


# -- Windows DPAPI (CryptProtectData), no extra packages ----------------------------
def _dpapi(data: bytes, protect: bool) -> bytes:
    if sys.platform != "win32":
        return b""
    import ctypes  # noqa: PLC0415
    from ctypes import wintypes  # noqa: PLC0415

    class Blob(ctypes.Structure):
        _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]

    buf = ctypes.create_string_buffer(data, len(data))
    blob_in = Blob(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char)))
    blob_out = Blob()
    fn = ctypes.windll.crypt32.CryptProtectData if protect else ctypes.windll.crypt32.CryptUnprotectData
    args = (ctypes.byref(blob_in), None, None, None, None, 0, ctypes.byref(blob_out)) if not protect else \
        (ctypes.byref(blob_in), "MRP", None, None, None, 0, ctypes.byref(blob_out))
    if not fn(*args):
        return b""
    try:
        return ctypes.string_at(blob_out.pbData, blob_out.cbData)
    finally:
        ctypes.windll.kernel32.LocalFree(blob_out.pbData)


def _protect(data: bytes) -> bytes:
    try:
        return _dpapi(data, True)
    except Exception:
        return b""


def _unprotect(data: bytes) -> bytes:
    try:
        return _dpapi(data, False)
    except Exception:
        return b""
