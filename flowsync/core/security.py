"""Windows DPAPI 凭据保护。

服务器密码落盘前使用当前 Windows 用户的 DPAPI 加密，密文只能被同一用户解密；
内存中始终使用明文。非 Windows 环境（仅用于开发测试）退化为可逆编码。
"""

from __future__ import annotations

import base64
import ctypes
import sys

_PREFIX_DPAPI = "dpapi:"
_PREFIX_B64 = "b64:"
_CRYPTPROTECT_UI_FORBIDDEN = 0x1


def _dpapi_available() -> bool:
    return sys.platform == "win32"


if _dpapi_available():
    import ctypes.wintypes as wt

    class _DataBlob(ctypes.Structure):
        _fields_ = [
            ("cbData", wt.DWORD),
            ("pbData", ctypes.POINTER(ctypes.c_char)),
        ]

    _crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)
    _kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _crypt32.CryptProtectData.argtypes = [
        ctypes.POINTER(_DataBlob),
        wt.LPCWSTR,
        ctypes.POINTER(_DataBlob),
        ctypes.c_void_p,
        ctypes.c_void_p,
        wt.DWORD,
        ctypes.POINTER(_DataBlob),
    ]
    _crypt32.CryptProtectData.restype = wt.BOOL
    _crypt32.CryptUnprotectData.argtypes = [
        ctypes.POINTER(_DataBlob),
        ctypes.POINTER(wt.LPWSTR),
        ctypes.POINTER(_DataBlob),
        ctypes.c_void_p,
        ctypes.c_void_p,
        wt.DWORD,
        ctypes.POINTER(_DataBlob),
    ]
    _crypt32.CryptUnprotectData.restype = wt.BOOL
    _kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    _kernel32.LocalFree.restype = ctypes.c_void_p

    def _blob_from_bytes(data: bytes):
        buf = ctypes.create_string_buffer(data, len(data))
        blob = _DataBlob(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char)))
        return blob, buf

    def _dpapi_protect(raw: bytes) -> bytes:
        in_blob, _buf = _blob_from_bytes(raw)
        out_blob = _DataBlob()
        if not _crypt32.CryptProtectData(
            ctypes.byref(in_blob), "FlowSync", None, None, None,
            _CRYPTPROTECT_UI_FORBIDDEN, ctypes.byref(out_blob),
        ):
            raise ctypes.WinError(ctypes.get_last_error())
        try:
            return ctypes.string_at(out_blob.pbData, out_blob.cbData)
        finally:
            _kernel32.LocalFree(ctypes.cast(out_blob.pbData, ctypes.c_void_p))

    def _dpapi_unprotect(raw: bytes) -> bytes:
        in_blob, _buf = _blob_from_bytes(raw)
        out_blob = _DataBlob()
        if not _crypt32.CryptUnprotectData(
            ctypes.byref(in_blob), None, None, None, None,
            _CRYPTPROTECT_UI_FORBIDDEN, ctypes.byref(out_blob),
        ):
            raise ctypes.WinError(ctypes.get_last_error())
        try:
            return ctypes.string_at(out_blob.pbData, out_blob.cbData)
        finally:
            _kernel32.LocalFree(ctypes.cast(out_blob.pbData, ctypes.c_void_p))


def protect_password(plain: str) -> str:
    """加密密码用于持久化；空密码保持为空字符串。"""
    if not plain:
        return ""
    raw = plain.encode("utf-8")
    if _dpapi_available():
        try:
            return _PREFIX_DPAPI + base64.b64encode(_dpapi_protect(raw)).decode("ascii")
        except Exception:  # pragma: no cover - 极少数受限环境降级
            pass
    return _PREFIX_B64 + base64.b64encode(raw).decode("ascii")


def unprotect_password(token: str) -> str:
    """解密持久化密码；旧版本或损坏数据返回空字符串，避免阻塞启动。"""
    if not token:
        return ""
    try:
        if token.startswith(_PREFIX_DPAPI):
            if not _dpapi_available():
                return ""
            raw = _dpapi_unprotect(base64.b64decode(token[len(_PREFIX_DPAPI):]))
            return raw.decode("utf-8")
        if token.startswith(_PREFIX_B64):
            return base64.b64decode(token[len(_PREFIX_B64):]).decode("utf-8")
        # 未带前缀的历史明文数据
        return token
    except Exception:
        return ""
