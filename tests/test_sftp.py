from __future__ import annotations

import os

import pytest

from flowsync.core.models import ServerConfig
from flowsync.core.sftp import (
    SFTPClient,
    SFTPConnectionError,
    SFTPError,
    describe_exception,
    list_remote_directories,
    normalize_remote_path_input,
    test_connection as check_connection,
)


def _server(sftp_server, password=None) -> ServerConfig:
    return ServerConfig(
        name="test",
        host=sftp_server.host,
        port=sftp_server.port,
        username=sftp_server.username,
        password=sftp_server.password if password is None else password,
    )


def test_connection_success_and_auth_failure(sftp_server):
    ok = check_connection(_server(sftp_server))
    assert ok.ok is True
    assert ok.home == "/"
    assert ok.latency_ms >= 0
    assert "SSH-2.0" in ok.banner

    bad = check_connection(_server(sftp_server, password="wrong-pass"))
    assert bad.ok is False
    assert "认证失败" in bad.message


def test_connection_refused_fails_fast(tmp_path):
    # 绑定一个端口后立刻关闭，确保该端口没有服务
    import socket

    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    server = ServerConfig(name="x", host="127.0.0.1", port=port, username="u", password="p")
    res = check_connection(server, timeout=2.0)
    assert res.ok is False
    assert "连接" in res.message or "拒绝" in res.message


def test_list_remote_directories(sftp_server, tmp_path):
    root = tmp_path / "remote"
    (root / "zeta").mkdir()
    (root / "alpha").mkdir()
    (root / "alpha" / "nested").mkdir()
    (root / "readme.txt").write_text("hi", encoding="utf-8")
    listing = list_remote_directories(_server(sftp_server))
    assert listing.path == "/"
    assert listing.parent == "/"
    names = [e.name for e in listing.entries]
    # 目录优先、按名称排序，文件在后
    assert names == ["alpha", "zeta", "readme.txt"]
    assert listing.entries[0].is_dir is True
    assert listing.entries[-1].is_dir is False

    sub = list_remote_directories(_server(sftp_server), "alpha")
    assert sub.path == "/alpha"
    assert sub.parent == "/"
    assert [e.name for e in sub.entries] == ["nested"]

    with pytest.raises(SFTPError, match="不存在"):
        list_remote_directories(_server(sftp_server), "/no-such-dir")


def test_upload_nested_overwrite_delete_and_atomic(sftp_server, tmp_path):
    root = tmp_path / "remote"
    local = tmp_path / "local.txt"
    local.write_text("version-1", encoding="utf-8")
    client = SFTPClient(_server(sftp_server))
    try:
        size = client.upload(str(local), "/a/b/c/local.txt")
        assert size == len("version-1")
        target = root / "a" / "b" / "c" / "local.txt"
        assert target.read_text(encoding="utf-8") == "version-1"
        # 原子上传不应留下临时文件
        leftovers = [p.name for p in target.parent.iterdir() if p.name.endswith(".flowsync.part")]
        assert leftovers == []
        # 覆盖已存在文件（posix-rename 路径）
        local.write_text("version-2-longer", encoding="utf-8")
        client.upload(str(local), "/a/b/c/local.txt")
        assert target.read_text(encoding="utf-8") == "version-2-longer"
        # 强制关闭 posix-rename，验证回退路径也能覆盖
        client._posix_rename_ok = False
        local.write_text("version-3-fallback", encoding="utf-8")
        client.upload(str(local), "/a/b/c/local.txt")
        assert target.read_text(encoding="utf-8") == "version-3-fallback"
        # 删除
        assert client.delete_file("/a/b/c/local.txt") is True
        assert not target.exists()
        assert client.delete_file("/a/b/c/local.txt") is False
    finally:
        client.close()


def test_relative_and_tilde_paths_resolve_to_home(sftp_server, tmp_path):
    local = tmp_path / "x.txt"
    local.write_text("x", encoding="utf-8")
    client = SFTPClient(_server(sftp_server))
    try:
        client.upload(str(local), "relative/dir/x.txt")
        assert (tmp_path / "remote" / "relative" / "dir" / "x.txt").exists()
        client.upload(str(local), "~/tilde/x.txt")
        assert (tmp_path / "remote" / "tilde" / "x.txt").exists()
        assert client.resolve_path("~/abc/../def") == "/def"
    finally:
        client.close()


def test_connection_error_classification_when_server_down(tmp_path):
    import socket

    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    server = ServerConfig(name="x", host="127.0.0.1", port=port, username="u", password="p")
    client = SFTPClient(server, connect_timeout=1.5)
    local = tmp_path / "f.txt"
    local.write_text("data", encoding="utf-8")
    with pytest.raises(SFTPConnectionError):
        client.upload(str(local), "/x.txt")
    client.close()


def test_path_and_error_helpers():
    assert normalize_remote_path_input(" /a/b/ ") == "/a/b"
    assert normalize_remote_path_input(" / ") == "/"
    assert normalize_remote_path_input("") == ""
    assert "认证失败" in describe_exception(Exception("x")) or describe_exception(Exception("x")) == "x"
