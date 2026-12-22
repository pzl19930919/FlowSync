"""SFTP 连接、测试、目录浏览与原子上传。"""

from __future__ import annotations

import logging
import os
import posixpath
import socket
import stat
import time
from uuid import uuid4

import paramiko

from .models import RemoteEntry, RemoteListing, ServerConfig, TestResult

log = logging.getLogger(__name__)
# paramiko 的传输日志较嘈杂，仅保留警告以上
logging.getLogger("paramiko").setLevel(logging.WARNING)

CONNECT_TIMEOUT = 8.0
CHANNEL_TIMEOUT = 45.0
MAX_LIST_ENTRIES = 2000


class SFTPError(Exception):
    """SFTP 相关错误基类（message 为可直接展示的中文说明）。"""


class SFTPConnectionError(SFTPError):
    """连接、认证或握手失败；可整体退避后重试。"""


class SFTPTransferError(SFTPError):
    """单文件传输/权限/路径错误。"""


def describe_exception(exc: BaseException) -> str:
    """将底层异常转为用户可读的中文提示。"""
    if isinstance(exc, SFTPError):
        return str(exc) or exc.__class__.__name__
    if isinstance(exc, paramiko.AuthenticationException):
        return "认证失败：用户名或密码错误"
    if isinstance(exc, paramiko.BadHostKeyException):
        return "主机密钥校验失败，无法建立安全连接"
    if isinstance(exc, paramiko.BadAuthenticationType):
        return "认证方式不被服务器支持"
    if isinstance(exc, socket.gaierror):
        return "无法解析服务器地址，请检查地址是否正确"
    if isinstance(exc, ConnectionRefusedError):
        return "连接被拒绝，请确认 SFTP 服务已启动且端口正确"
    if isinstance(exc, (socket.timeout, TimeoutError)):
        return "连接超时，请检查服务器地址、端口与网络"
    if isinstance(exc, paramiko.ssh_exception.NoValidConnectionsError):
        return "无法连接到服务器，请检查地址与端口"
    if isinstance(exc, paramiko.SSHException):
        text = str(exc)
        if "banner" in text.lower():
            return "SSH 握手失败：该端口可能不是 SSH/SFTP 服务"
        return f"SSH 连接失败：{text}"
    if isinstance(exc, FileNotFoundError):
        return "文件或路径不存在"
    if isinstance(exc, PermissionError):
        return "权限不足，无法访问目标路径"
    if isinstance(exc, OSError):
        text = str(exc)
        if "No such file" in text or "not found" in text.lower():
            return "远端路径不存在"
        if "Permission denied" in text:
            return "权限不足，无法访问目标路径"
        if "Failure" in text:
            return "服务器拒绝了本次操作"
        return text or "网络或文件系统错误"
    return str(exc) or exc.__class__.__name__


def _is_missing_error(exc: BaseException) -> bool:
    if isinstance(exc, FileNotFoundError):
        return True
    if getattr(exc, "errno", None) == 2:
        return True
    text = str(exc).lower()
    return ("no such file" in text) or ("not found" in text) or ("does not exist" in text)


def _open_ssh(server: ServerConfig, timeout: float = CONNECT_TIMEOUT) -> paramiko.SSHClient:
    client = paramiko.SSHClient()
    client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    try:
        client.connect(
            hostname=server.host,
            port=int(server.port),
            username=server.username,
            password=server.password,
            timeout=timeout,
            banner_timeout=timeout,
            auth_timeout=timeout,
            look_for_keys=False,
            allow_agent=False,
        )
        transport = client.get_transport()
        if transport is not None:
            transport.set_keepalive(15)
        return client
    except Exception:
        try:
            client.close()
        except Exception:
            pass
        raise


def test_connection(server: ServerConfig, timeout: float = CONNECT_TIMEOUT) -> TestResult:
    """测试 SSH/SFTP 连接并返回耗时与主目录。永不抛出异常。"""
    start = time.perf_counter()
    client: paramiko.SSHClient | None = None
    try:
        client = _open_ssh(server, timeout)
        transport = client.get_transport()
        sftp = client.open_sftp()
        try:
            sftp.get_channel().settimeout(timeout + 4)
            home = sftp.normalize(".")
        finally:
            sftp.close()
        latency = int(round((time.perf_counter() - start) * 1000))
        version = ""
        if transport is not None:
            version = getattr(transport, "remote_version", "") or ""
        return TestResult(ok=True, message="连接成功", latency_ms=latency, home=home, banner=version)
    except Exception as exc:
        latency = int(round((time.perf_counter() - start) * 1000))
        return TestResult(ok=False, message=describe_exception(exc), latency_ms=latency)
    finally:
        if client is not None:
            try:
                client.close()
            except Exception:
                pass


def _resolve_with_home(path: str | None, home: str) -> str:
    raw = (path or "").strip()
    if not raw or raw == ".":
        return home
    if raw == "~":
        return home
    if raw.startswith("~/"):
        raw = posixpath.join(home, raw[2:])
    if not raw.startswith("/"):
        raw = posixpath.join(home, raw)
    normalized = posixpath.normpath(raw)
    if normalized.startswith("//"):
        normalized = "/" + normalized.lstrip("/")
    return normalized


def list_remote_directories(
    server: ServerConfig, path: str | None = None, timeout: float = CONNECT_TIMEOUT
) -> RemoteListing:
    """列出远端目录（含文件，供目录选择器展示），默认打开主目录。"""
    client: paramiko.SSHClient | None = None
    sftp = None
    try:
        client = _open_ssh(server, timeout)
        sftp = client.open_sftp()
        sftp.get_channel().settimeout(max(CHANNEL_TIMEOUT, timeout + 4))
        home = sftp.normalize(".")
        target = _resolve_with_home(path, home)
        try:
            attrs = sftp.listdir_attr(target)
        except Exception as exc:
            if _is_missing_error(exc):
                raise SFTPTransferError(f"远端路径不存在：{target}") from exc
            raise SFTPTransferError(describe_exception(exc)) from exc
        entries: list[RemoteEntry] = []
        for attr in attrs:
            name = attr.filename
            if name in (".", ".."):
                continue
            full = posixpath.join(target, name)
            mode = attr.st_mode or 0
            is_dir = stat.S_ISDIR(mode)
            if stat.S_ISLNK(mode):
                try:
                    is_dir = stat.S_ISDIR(sftp.stat(full).st_mode or 0)
                except Exception:
                    is_dir = False
            entries.append(RemoteEntry(name=name, path=full, is_dir=is_dir, size=int(attr.st_size or 0)))
        entries.sort(key=lambda e: (not e.is_dir, e.name.casefold()))
        truncated = len(entries) > MAX_LIST_ENTRIES
        if truncated:
            entries = entries[:MAX_LIST_ENTRIES]
        parent = "/" if target == "/" else (posixpath.dirname(target) or "/")
        return RemoteListing(path=target, parent=parent, home=home, entries=entries, truncated=truncated)
    except SFTPError:
        raise
    except Exception as exc:
        raise SFTPConnectionError(describe_exception(exc)) from exc
    finally:
        if sftp is not None:
            try:
                sftp.close()
            except Exception:
                pass
        if client is not None:
            try:
                client.close()
            except Exception:
                pass


class SFTPClient:
    """可复用的单连接 SFTP 上传客户端（每个项目工作线程独占）。

    上传采用“同目录临时文件 → 原子重命名”，避免服务器端读取到半截文件；
    目录创建结果会按连接缓存，连续上传同一目录时不再重复 stat/mkdir。
    """

    def __init__(self, server: ServerConfig, connect_timeout: float = CONNECT_TIMEOUT):
        self.server = server
        self.connect_timeout = connect_timeout
        self._ssh: paramiko.SSHClient | None = None
        self._sftp: paramiko.SFTPClient | None = None
        self.home = "/"
        self._known_dirs: set[str] = set()
        self._posix_rename_ok = True

    # ------------------------------------------------------------------ lifecycle
    def is_connected(self) -> bool:
        if self._ssh is None or self._sftp is None:
            return False
        transport = self._ssh.get_transport()
        return bool(transport is not None and transport.is_active())

    def connect(self) -> None:
        self.close()
        ssh: paramiko.SSHClient | None = None
        try:
            ssh = _open_ssh(self.server, self.connect_timeout)
            sftp = ssh.open_sftp()
            sftp.get_channel().settimeout(CHANNEL_TIMEOUT)
            home = sftp.normalize(".")
        except Exception as exc:
            if ssh is not None:
                try:
                    ssh.close()
                except Exception:
                    pass
            raise SFTPConnectionError(describe_exception(exc)) from exc
        self._ssh, self._sftp, self.home = ssh, sftp, home
        self._known_dirs = {"/", home}
        self._posix_rename_ok = True

    def close(self) -> None:
        sftp, ssh = self._sftp, self._ssh
        self._sftp = None
        self._ssh = None
        if sftp is not None:
            try:
                sftp.close()
            except Exception:
                pass
        if ssh is not None:
            try:
                ssh.close()
            except Exception:
                pass

    def _ensure_connected(self) -> None:
        if not self.is_connected():
            self.connect()

    # ------------------------------------------------------------------ path helpers
    def resolve_path(self, path: str) -> str:
        """将服务器路径规范化为绝对 POSIX 路径；相对路径相对于主目录。"""
        home = self.home or "/"
        if not path or not path.strip():
            return home
        resolved = _resolve_with_home(path, home)
        if resolved.startswith("~"):
            return _resolve_with_home(resolved, home)
        return resolved

    def _ensure_dir(self, path: str) -> str:
        full = self.resolve_path(path)
        if full in self._known_dirs:
            return full
        assert self._sftp is not None
        chain: list[str] = []
        cur = full
        while cur not in self._known_dirs and cur not in ("/", ""):
            chain.append(cur)
            parent = posixpath.dirname(cur)
            if parent == cur:
                break
            cur = parent
        for folder in reversed(chain):
            try:
                attr = self._sftp.stat(folder)
                if attr.st_mode is not None and not stat.S_ISDIR(attr.st_mode):
                    raise SFTPTransferError(f"远端路径被同名文件占用：{folder}")
            except SFTPTransferError:
                raise
            except IOError as exc:
                if not _is_missing_error(exc):
                    raise
                try:
                    self._sftp.mkdir(folder)
                except IOError:
                    # 可能被并发创建；确认存在则继续
                    try:
                        attr = self._sftp.stat(folder)
                        if attr.st_mode is not None and not stat.S_ISDIR(attr.st_mode):
                            raise SFTPTransferError(f"远端路径被同名文件占用：{folder}")
                    except IOError:
                        raise exc
            self._known_dirs.add(folder)
        self._known_dirs.add(full)
        return full

    # ------------------------------------------------------------------ operations
    def upload(self, local_path: str, remote_path: str) -> int:
        """上传单个文件，返回字节数。失败时抛出 SFTPConnectionError / SFTPTransferError。"""
        self._ensure_connected()
        assert self._sftp is not None
        try:
            size = os.path.getsize(local_path)
            target = self.resolve_path(remote_path)
            parent = posixpath.dirname(target) or "/"
            self._ensure_dir(parent)
            tmp = posixpath.join(parent, f".fs-{uuid4().hex[:12]}.flowsync.part")
            try:
                self._sftp.put(local_path, tmp, confirm=True)
                self._atomic_replace(tmp, target)
            except Exception:
                self._cleanup_tmp(tmp)
                raise
            return size
        except SFTPError:
            raise
        except FileNotFoundError as exc:
            raise SFTPTransferError("本地文件在上传前已被移除") from exc
        except Exception as exc:
            if not self.is_connected():
                self.close()
                raise SFTPConnectionError(describe_exception(exc)) from exc
            raise SFTPTransferError(describe_exception(exc)) from exc

    def _atomic_replace(self, tmp: str, target: str) -> None:
        assert self._sftp is not None
        if self._posix_rename_ok:
            try:
                self._sftp.posix_rename(tmp, target)
                return
            except IOError:
                self._posix_rename_ok = False
        # 服务器不支持 posix-rename：先移除旧文件再重命名
        try:
            self._sftp.stat(target)
            exists = True
        except IOError:
            exists = False
        if exists:
            self._sftp.remove(target)
        self._sftp.rename(tmp, target)

    def _cleanup_tmp(self, tmp: str) -> None:
        if self._sftp is None or not self.is_connected():
            return
        try:
            self._sftp.remove(tmp)
        except Exception:
            pass

    def delete_file(self, remote_path: str) -> bool:
        """删除远端文件；文件本就不存在时返回 False，否则返回 True。"""
        self._ensure_connected()
        assert self._sftp is not None
        try:
            target = self.resolve_path(remote_path)
            try:
                self._sftp.remove(target)
                return True
            except IOError as exc:
                if _is_missing_error(exc):
                    return False
                raise
        except SFTPError:
            raise
        except Exception as exc:
            if not self.is_connected():
                self.close()
                raise SFTPConnectionError(describe_exception(exc)) from exc
            raise SFTPTransferError(describe_exception(exc)) from exc


def normalize_remote_path_input(text: str) -> str:
    """规范化用户在界面中输入的远端路径（仅做字符串层处理）。"""
    raw = (text or "").strip().replace("\\", "/")
    if not raw:
        return ""
    if raw != "/":
        raw = raw.rstrip("/") or "/"
    return raw
