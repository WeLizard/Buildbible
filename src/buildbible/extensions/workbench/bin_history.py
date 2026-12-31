"""Corroborate pre-digest board verdicts without backfilling the owner's record."""
from __future__ import annotations

import os
from datetime import datetime
from pathlib import Path

from ...onboarding import jobs, viewer_files
from ...storage.safe_io import calc_file_sha256
from . import review_guide


def _last_change_ns(stream) -> int:
    """Filesystem change time, separate from the easily preserved last-write time."""
    if os.name != "nt":
        return os.fstat(stream.fileno()).st_ctime_ns
    # On Windows st_ctime can mean creation. Only a local NTFS file with an
    # actual change timestamp can corroborate an import made after the review.
    import ctypes
    import msvcrt
    from ctypes import wintypes

    class BasicInfo(ctypes.Structure):
        _fields_ = [(name, ctypes.c_longlong) for name in ("created", "access", "written", "changed")] + [
            ("attributes", wintypes.DWORD)]

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.GetDriveTypeW.argtypes = [wintypes.LPCWSTR]
    kernel.GetDriveTypeW.restype = wintypes.UINT
    kernel.GetVolumeInformationByHandleW.argtypes = [
        wintypes.HANDLE, wintypes.LPWSTR, wintypes.DWORD, wintypes.LPDWORD, wintypes.LPDWORD,
        wintypes.LPDWORD, wintypes.LPWSTR, wintypes.DWORD]
    kernel.GetVolumeInformationByHandleW.restype = wintypes.BOOL
    kernel.GetFileInformationByHandleEx.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
    kernel.GetFileInformationByHandleEx.restype = wintypes.BOOL
    handle = wintypes.HANDLE(msvcrt.get_osfhandle(stream.fileno()))
    name = ctypes.create_unicode_buffer(64)
    basic = BasicInfo()
    if (kernel.GetDriveTypeW(str(Path(stream.name).anchor)) != 3
            or not kernel.GetVolumeInformationByHandleW(handle, None, 0, None, None, None, name, len(name))
            or name.value != "NTFS"
            or not kernel.GetFileInformationByHandleEx(handle, 0, ctypes.byref(basic), ctypes.sizeof(basic))):
        raise ValueError("Не удалось проверить время изменения файла")
    # A missing ChangeTime must never fall back to creation. Reject if either
    # timestamp is missing. Both must predate the verdict.
    epoch = 116444736000000000
    if min(basic.created, basic.changed) <= epoch:
        raise ValueError("Нет надёжного времени изменения файла")
    return (max(basic.created, basic.changed) - epoch) * 100


def corroborate(roots, key, mark, imports, identity):
    """Match the exact key, time, bytes and a separately stored revision. Never trust a new hash alone."""
    source, _, path = key.partition(":")
    if (source == "companion" or mark.get("root") != source or mark.get("path") != path
            or mark.get("kind") != viewer_files.kind_of(path)):
        return "", "Адрес в старой оценке не подтверждён"
    if not imports:
        return "", "Для старой оценки нет контрольной суммы или сохранённой копии"
    try:
        file, ident = identity(roots, key)
        stamp = review_guide._said_after(mark, ident[2] / 1e9)
        if stamp is None:
            return "", "Файл изменён после оценки"
        with file.open("rb") as stream:
            change = _last_change_ns(stream)
            if not 0 < change <= int(stamp.timestamp() * 1e9):
                return "", "После оценки файл менялся или был заменён"
            digest = calc_file_sha256(file)
            if change != _last_change_ns(stream) or identity(roots, key)[1] != ident:
                return "", "Файл изменился во время проверки оценки"
        for record in imports:
            asset, sha, name = record["asset"], record["sha"], record["name"]
            if (not jobs.ASSET_ID.fullmatch(asset) or sha != digest or name != file.name or record["path"] != path
                    or record["size"] != ident[3]):
                continue
            at = datetime.fromisoformat(record["at"])
            if (at.tzinfo is None or at.timestamp() < ident[2] / 1e9
                    or at > datetime.now(at.tzinfo)):
                continue
            copy = viewer_files.resolve(roots["companion"], f"assets/{asset}/revs/{sha}/{name}")
            if (not file.samefile(copy) and copy.stat().st_nlink == 1 and copy.stat().st_size == ident[3]
                    and calc_file_sha256(copy) == digest and identity(roots, key)[1] == ident):
                return digest, ""
    except (OSError, ValueError, RuntimeError, TypeError, KeyError, OverflowError):
        return "", "Не удалось сверить старую оценку с копией"
    return "", "Сохранённая копия не подтверждает старую оценку"
