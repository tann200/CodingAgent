"""Encrypt API keys at rest (N3, TUI-8).

``protect(text)`` and ``reveal(stored)`` store a key as ``dpapi:`` followed
by the base64 of a DPAPI blob on Windows, for the current user and with
``CRYPTPROTECT_UI_FORBIDDEN``; on other systems ``protect`` returns the text
unchanged, because there the file is already readable only for its owner.
A ``dpapi:`` value that cannot be revealed — such as after a copy to
another computer — reveals ``None``; a value without the prefix is a plain
key from before encryption and is returned as it is.

No new package: the DPAPI calls go through ``ctypes`` into ``crypt32``
(``CryptProtectData``, ``CryptUnprotectData`` and ``LocalFree``).  The key
itself never enters a log, an exception message or a ``repr`` here.
"""

from __future__ import annotations

import base64
import ctypes
import sys
from typing import Any, Optional

#: The prefix that marks a stored value as an encrypted DPAPI blob.
DPAPI_PREFIX = "dpapi:"

#: CRYPTPROTECT_UI_FORBIDDEN: never show a UI prompt for the key.
_CRYPTPROTECT_UI_FORBIDDEN = 0x01


class _DataBlob(ctypes.Structure):
    """The Win32 DATA_BLOB structure."""

    _fields_ = [
        ("cbData", ctypes.c_uint32),
        ("pbData", ctypes.c_void_p),
    ]


def _is_windows() -> bool:
    return sys.platform == "win32"


def _crypt32() -> Any:
    from ctypes import windll  # type: ignore[attr-defined]  # exists on Windows only

    return windll.crypt32


def _local_free() -> Any:
    # The ticket names crypt32 for LocalFree; on this machine crypt32 does
    # not export it — LocalFree is a kernel32 export (measured 2026-12-29).
    from ctypes import windll  # type: ignore[attr-defined]  # exists on Windows only

    func = windll.kernel32.LocalFree
    func.argtypes = [ctypes.c_void_p]
    func.restype = ctypes.c_void_p
    return func


def _blob(raw: bytes) -> "_DataBlob":
    buffer = ctypes.create_string_buffer(raw, max(len(raw), 1))
    return _DataBlob(len(raw), ctypes.cast(buffer, ctypes.c_void_p))


def _protect_dpapi(text: str) -> bytes:
    # The real slot order (measured on this machine, 2026-12-29): the
    # prompt-struct pointer is slot 5 and dwFlags is slot 6; passing the
    # flags in slot 5 faults, because the callee reads that slot as a
    # pointer.  Arguments: pDataIn, szDescription, pEntropy, pReserved,
    # pPromptStruct, dwFlags, pDataOut.
    func = _crypt32().CryptProtectData
    func.argtypes = [
        ctypes.POINTER(_DataBlob),
        ctypes.c_wchar_p,
        ctypes.POINTER(_DataBlob),
        ctypes.c_void_p,
        ctypes.POINTER(_DataBlob),
        ctypes.c_uint32,
        ctypes.POINTER(_DataBlob),
    ]
    func.restype = ctypes.c_int
    raw = text.encode("utf-8")
    buffer = ctypes.create_string_buffer(raw, max(len(raw), 1))
    blob_in = _DataBlob(len(raw), ctypes.cast(buffer, ctypes.c_void_p))
    blob_out = _DataBlob()
    ok = func(
        ctypes.byref(blob_in),
        None,
        None,
        None,
        None,
        _CRYPTPROTECT_UI_FORBIDDEN,
        ctypes.byref(blob_out),
    )
    if not ok:
        raise OSError("crypt_protect_data_failed")
    try:
        return ctypes.string_at(blob_out.pbData, blob_out.cbData)
    finally:
        _local_free()(blob_out.pbData)


def _unprotect_dpapi(raw: bytes) -> str:
    # The same slot order as CryptProtectData: prompt-struct pointer in
    # slot 5, dwFlags in slot 6.  Arguments: pDataIn, ppszDataDescr,
    # pEntropy, pReserved, pPromptStruct, dwFlags, pDataOut.
    func = _crypt32().CryptUnprotectData
    func.argtypes = [
        ctypes.POINTER(_DataBlob),
        ctypes.c_void_p,
        ctypes.POINTER(_DataBlob),
        ctypes.c_void_p,
        ctypes.POINTER(_DataBlob),
        ctypes.c_uint32,
        ctypes.POINTER(_DataBlob),
    ]
    func.restype = ctypes.c_int
    buffer = ctypes.create_string_buffer(raw, max(len(raw), 1))
    blob_in = _DataBlob(len(raw), ctypes.cast(buffer, ctypes.c_void_p))
    blob_out = _DataBlob()
    ok = func(
        ctypes.byref(blob_in),
        None,
        None,
        None,
        None,
        _CRYPTPROTECT_UI_FORBIDDEN,
        ctypes.byref(blob_out),
    )
    if not ok:
        raise OSError("crypt_unprotect_data_failed")
    try:
        return ctypes.string_at(blob_out.pbData, blob_out.cbData).decode("utf-8")
    finally:
        _local_free()(blob_out.pbData)


def protect(text: str) -> str:
    """Return *text* ready for storage.

    On Windows the text becomes ``dpapi:`` + base64 of the DPAPI blob; on
    other systems it is returned unchanged.
    """
    if not _is_windows():
        return text
    return DPAPI_PREFIX + base64.b64encode(_protect_dpapi(text)).decode("ascii")


def reveal(stored: Optional[str]) -> Optional[str]:
    """Return the plain text of a stored value, or ``None``.

    ``None`` stays ``None`` and a value without the prefix (a plain key
    from before encryption) is returned as it is.  A ``dpapi:`` value that
    cannot be revealed — a broken base64 body or a blob from another
    computer — reveals ``None``.
    """
    if stored is None:
        return None
    if not stored.startswith(DPAPI_PREFIX):
        return stored
    try:
        raw = base64.b64decode(stored[len(DPAPI_PREFIX) :], validate=True)
        if not _is_windows():
            # A blob written on Windows cannot be opened here; it counts
            # as missing rather than raising at every read.
            return None
        return _unprotect_dpapi(raw)
    except (ValueError, OSError, AttributeError, TypeError):
        return None


__all__ = ["DPAPI_PREFIX", "protect", "reveal"]
