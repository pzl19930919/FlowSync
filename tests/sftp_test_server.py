"""测试用的本地真实 SFTP 服务器（基于 paramiko 服务端实现，映射到临时目录）。"""

from __future__ import annotations

import os
import posixpath
import socket
import socketserver
import threading
import time

import paramiko
from paramiko import SFTPAttributes, SFTPHandle, SFTPServer, SFTPServerInterface, ServerInterface
from paramiko.sftp import (
    SFTP_FAILURE,
    SFTP_NO_SUCH_FILE,
    SFTP_OK,
    SFTP_OP_UNSUPPORTED,
    SFTP_PERMISSION_DENIED,
)


class _AuthServer(ServerInterface):
    def __init__(self, username: str, password: str):
        self.username = username
        self.password = password

    def check_auth_password(self, username, password):
        if username == self.username and password == self.password:
            return paramiko.AUTH_SUCCESSFUL
        return paramiko.AUTH_FAILED

    def get_allowed_auths(self, username):
        return "password"

    def check_channel_request(self, kind, chanid):
        if kind == "session":
            return paramiko.OPEN_SUCCEEDED
        return paramiko.OPEN_FAILED_ADMINISTRATIVELY_PROHIBITED


class _FileHandle(SFTPHandle):
    def __init__(self, real_path: str, flags: int):
        super().__init__(flags)
        self._file = None
        exists = os.path.exists(real_path)
        writing = bool(flags & (os.O_WRONLY | os.O_RDWR))
        if writing:
            if flags & os.O_APPEND:
                self._file = open(real_path, "ab")
            elif flags & os.O_TRUNC or not exists:
                self._file = open(real_path, "wb")
            else:
                self._file = open(real_path, "r+b")
            self.writefile = self._file
            if flags & os.O_RDWR and exists:
                self.readfile = open(real_path, "rb")
        else:
            self._file = open(real_path, "rb")
            self.readfile = self._file

    def close(self):
        try:
            if self._file is not None:
                self._file.close()
        finally:
            super().close()


class _TestSFTPInterface(SFTPServerInterface):
    def __init__(self, server, root: str, *args, **kwargs):
        super().__init__(server, *args, **kwargs)
        self.root = os.path.abspath(root)

    def canonicalize(self, path):
        raw = (path or "/").replace("\\", "/")
        if not raw.startswith("/"):
            raw = "/" + raw
        norm = posixpath.normpath(raw)
        if norm.startswith("//"):
            norm = "/" + norm.lstrip("/")
        return norm

    def _real(self, path: str) -> str:
        canon = self.canonicalize(path)
        rel = canon.lstrip("/")
        real = os.path.abspath(os.path.join(self.root, *rel.split("/"))) if rel else self.root
        if os.path.commonpath([self.root, real]) != self.root:
            raise PermissionError("path escapes root")
        return real

    def _wrap(self, func):
        try:
            return func()
        except PermissionError:
            return SFTP_PERMISSION_DENIED
        except FileNotFoundError:
            return SFTP_NO_SUCH_FILE
        except OSError as exc:
            return SFTPServer.convert_errno(exc.errno) if exc.errno else SFTP_FAILURE
        except Exception:
            return SFTP_FAILURE

    def list_folder(self, path):
        def run():
            real = self._real(path)
            entries = []
            for entry in os.scandir(real):
                attr = SFTPAttributes.from_stat(entry.stat(), filename=entry.name)
                entries.append(attr)
            return entries

        return self._wrap(run)

    def stat(self, path):
        return self._wrap(lambda: SFTPAttributes.from_stat(os.stat(self._real(path))))

    def lstat(self, path):
        return self._wrap(lambda: SFTPAttributes.from_stat(os.lstat(self._real(path))))

    def open(self, path, flags, attr):
        def run():
            real = self._real(path)
            return _FileHandle(real, flags)

        return self._wrap(run)

    def mkdir(self, path, attr):
        return self._wrap(lambda: (os.mkdir(self._real(path)), SFTP_OK)[1])

    def remove(self, path):
        return self._wrap(lambda: (os.remove(self._real(path)), SFTP_OK)[1])

    def rmdir(self, path):
        return self._wrap(lambda: (os.rmdir(self._real(path)), SFTP_OK)[1])

    def rename(self, oldpath, newpath):
        def run():
            old, new = self._real(oldpath), self._real(newpath)
            if os.path.exists(new):
                return SFTP_FAILURE
            os.rename(old, new)
            return SFTP_OK

        return self._wrap(run)

    def posix_rename(self, oldpath, newpath):
        return self._wrap(lambda: (os.replace(self._real(oldpath), self._real(newpath)), SFTP_OK)[1])

    def chattr(self, path, attr):
        return SFTP_OK

    def symlink(self, target_path, path):
        return SFTP_OP_UNSUPPORTED

    def readlink(self, path):
        return SFTP_OP_UNSUPPORTED


class _SFTPHandler(socketserver.BaseRequestHandler):
    def handle(self):
        transport = paramiko.Transport(self.request)
        transport.add_server_key(self.server.host_key)
        transport.set_subsystem_handler("sftp", SFTPServer, _TestSFTPInterface, root=self.server.root)
        try:
            transport.start_server(server=_AuthServer(self.server.username, self.server.password))
            channel = transport.accept(timeout=15)
            if channel is None:
                transport.close()
                return
            while transport.is_active():
                time.sleep(0.02)
        except Exception:
            pass
        finally:
            try:
                transport.close()
            except Exception:
                pass


class _ThreadingTCPServer(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True


class LocalSFTPServer:
    def __init__(self, root: str, username: str = "tester", password: str = "secret", port: int = 0):
        self.root = os.path.abspath(root)
        self.username = username
        self.password = password
        self.host = "127.0.0.1"
        self.host_key = paramiko.RSAKey.generate(2048)
        self._server = _ThreadingTCPServer((self.host, port), _SFTPHandler)
        self._server.root = self.root
        self._server.username = username
        self._server.password = password
        self._server.host_key = self.host_key
        self.port = self._server.server_address[1]
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)

    def start(self):
        self._thread.start()
        return self

    def stop(self):
        try:
            self._server.shutdown()
            self._server.server_close()
        except Exception:
            pass
        self._thread.join(timeout=2)
