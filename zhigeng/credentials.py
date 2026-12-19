"""Windows Credential Manager; never write credentials to SQLite or files."""
import ctypes
import os
from ctypes import wintypes

PREFIX = "ZhiGeng/"


class CREDENTIALW(ctypes.Structure):
    _fields_ = [
        ("Flags", wintypes.DWORD), ("Type", wintypes.DWORD),
        ("TargetName", wintypes.LPWSTR), ("Comment", wintypes.LPWSTR),
        ("LastWritten", wintypes.FILETIME), ("CredentialBlobSize", wintypes.DWORD),
        ("CredentialBlob", ctypes.POINTER(ctypes.c_ubyte)),
        ("Persist", wintypes.DWORD), ("AttributeCount", wintypes.DWORD),
        ("Attributes", ctypes.c_void_p), ("TargetAlias", wintypes.LPWSTR),
        ("UserName", wintypes.LPWSTR),
    ]


def _api():
    if os.name != "nt":
        raise RuntimeError("本版本的密钥存储需要 Windows 凭据管理器。")
    dll = ctypes.WinDLL("Advapi32.dll", use_last_error=True)
    dll.CredReadW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.POINTER(ctypes.POINTER(CREDENTIALW))]
    dll.CredReadW.restype = wintypes.BOOL
    dll.CredWriteW.argtypes = [ctypes.POINTER(CREDENTIALW), wintypes.DWORD]
    dll.CredWriteW.restype = wintypes.BOOL
    dll.CredDeleteW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD]
    dll.CredDeleteW.restype = wintypes.BOOL
    dll.CredFree.argtypes = [ctypes.c_void_p]
    return dll


def _target(name):
    if not name or len(name) > 100 or any(x in name for x in "\\/\r\n"):
        raise ValueError("无效的凭据名称")
    return PREFIX + name


def get_secret(name):
    dll = _api()
    ptr = ctypes.POINTER(CREDENTIALW)()
    if not dll.CredReadW(_target(name), 1, 0, ctypes.byref(ptr)):
        err = ctypes.get_last_error()
        if err == 1168:
            return ""
        raise OSError(err, "读取 Windows 凭据失败")
    try:
        raw = ctypes.string_at(ptr.contents.CredentialBlob, ptr.contents.CredentialBlobSize)
        return raw.decode("utf-8")
    finally:
        dll.CredFree(ptr)


def set_secret(name, value):
    if not value.strip():
        delete_secret(name)
        return
    raw = value.strip().encode("utf-8")
    if len(raw) > 2560:
        raise ValueError("密钥长度超过 Windows 凭据限制")
    blob = (ctypes.c_ubyte * len(raw)).from_buffer_copy(raw)
    cred = CREDENTIALW()
    cred.Type = 1
    cred.TargetName = _target(name)
    cred.CredentialBlobSize = len(raw)
    cred.CredentialBlob = ctypes.cast(blob, ctypes.POINTER(ctypes.c_ubyte))
    cred.Persist = 2
    cred.UserName = "ZhiGeng"
    if not _api().CredWriteW(ctypes.byref(cred), 0):
        raise OSError(ctypes.get_last_error(), "保存 Windows 凭据失败")


def delete_secret(name):
    if not _api().CredDeleteW(_target(name), 1, 0):
        err = ctypes.get_last_error()
        if err != 1168:
            raise OSError(err, "删除 Windows 凭据失败")
