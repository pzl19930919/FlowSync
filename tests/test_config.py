from __future__ import annotations

import json

import pytest

from flowsync.core.config_store import ConfigError, ConfigStore
from flowsync.core.models import ProjectConfig, ServerConfig


def _store(tmp_path) -> ConfigStore:
    return ConfigStore(tmp_path / "config.json")


def _server(name="本地", password="p@ssw0rd-密码") -> ServerConfig:
    return ServerConfig(name=name, host="127.0.0.1", port=2222, username="deploy", password=password)


def _project(tmp_path, server, name="官网", remote="/www") -> ProjectConfig:
    local = tmp_path / f"local_{name}"
    local.mkdir(exist_ok=True)
    return ProjectConfig(name=name, local_path=str(local), server_id=server.id, remote_path=remote)


def test_server_password_encrypted_at_rest_and_roundtrip(tmp_path):
    store = _store(tmp_path)
    server = store.upsert_server(_server())
    raw = (tmp_path / "config.json").read_text(encoding="utf-8")
    assert "p@ssw0rd-密码" not in raw
    data = json.loads(raw)
    enc = data["servers"][0]["password_enc"]
    assert enc.startswith("dpapi:")
    assert "password" not in data["servers"][0]
    # 重新加载可正确解密
    again = _store(tmp_path)
    loaded = again.server_by_id(server.id)
    assert loaded is not None
    assert loaded.password == "p@ssw0rd-密码"
    assert loaded.name == "本地" and loaded.port == 2222


def test_server_validation_and_uniqueness(tmp_path):
    store = _store(tmp_path)
    s = store.upsert_server(_server())
    with pytest.raises(ConfigError, match="同名服务器"):
        store.upsert_server(_server(name="本地"))
    with pytest.raises(ConfigError, match="密码"):
        store.upsert_server(ServerConfig(name="无密码", host="h", port=22, username="u", password=""))
    with pytest.raises(ConfigError, match="地址"):
        store.upsert_server(ServerConfig(name="bad", host="a b", port=22, username="u", password="p"))
    with pytest.raises(ConfigError, match="端口"):
        store.upsert_server(ServerConfig(name="bad2", host="h", port=70000, username="u", password="p"))
    # 编辑自身不触发重名
    s.host = "127.0.0.2"
    updated = store.upsert_server(s)
    assert updated.host == "127.0.0.2"
    assert len(store.servers) == 1


def test_project_validation_and_crud(tmp_path):
    store = _store(tmp_path)
    server = store.upsert_server(_server())
    project = store.upsert_project(_project(tmp_path, server))
    assert project.enabled is True
    with pytest.raises(ConfigError, match="同名项目"):
        store.upsert_project(_project(tmp_path, server, name="官网"))
    with pytest.raises(ConfigError, match="服务器路径"):
        store.upsert_project(ProjectConfig(name="相对路径", local_path=str(tmp_path), server_id=server.id, remote_path="www"))
    with pytest.raises(ConfigError, match="本地路径"):
        store.upsert_project(ProjectConfig(name="不存在", local_path=str(tmp_path / "nope"), server_id=server.id, remote_path="/www"))
    with pytest.raises(ConfigError, match="目标服务器"):
        store.upsert_project(ProjectConfig(name="无服务器", local_path=str(tmp_path), server_id="missing", remote_path="/www"))
    # 更新并持久化
    project.remote_path = "/site"
    project.ignore_rules = "*.log\n"
    store.upsert_project(project)
    reloaded = _store(tmp_path)
    assert reloaded.project_by_id(project.id).remote_path == "/site"
    assert reloaded.project_by_id(project.id).ignore_rules == "*.log\n"
    # 删除
    store.delete_project(project.id)
    assert store.projects == []


def test_delete_server_in_use_is_blocked(tmp_path):
    store = _store(tmp_path)
    server = store.upsert_server(_server())
    project = store.upsert_project(_project(tmp_path, server))
    with pytest.raises(ConfigError, match="正在被|正被"):
        store.delete_server(server.id)
    assert store.server_by_id(server.id) is not None
    store.delete_project(project.id)
    store.delete_server(server.id)
    assert store.servers == []


def test_enable_disable_all_persisted(tmp_path):
    store = _store(tmp_path)
    server = store.upsert_server(_server())
    p1 = store.upsert_project(_project(tmp_path, server, name="A"))
    p2 = store.upsert_project(_project(tmp_path, server, name="B"))
    p2.enabled = False
    store.upsert_project(p2)
    assert store.set_all_projects_enabled(False) == 1
    assert all(not p.enabled for p in _store(tmp_path).projects)
    assert store.set_all_projects_enabled(False) == 0
    assert store.set_all_projects_enabled(True) == 2
    assert all(p.enabled for p in _store(tmp_path).projects)
    store.set_project_enabled(p1.id, False)
    assert _store(tmp_path).project_by_id(p1.id).enabled is False
    assert _store(tmp_path).project_by_id(p2.id).enabled is True


def test_settings_roundtrip_and_validation(tmp_path):
    store = _store(tmp_path)
    store.update_settings(debounce_ms=1500, autostart=True, engine_running=True, global_ignore="*.log\n")
    reloaded = _store(tmp_path)
    assert reloaded.settings.debounce_ms == 1500
    assert reloaded.settings.autostart is True
    assert reloaded.settings.engine_running is True
    assert reloaded.settings.global_ignore == "*.log\n"
    store.update_settings(debounce_ms=99999)
    assert store.settings.debounce_ms == 5000
    store.update_settings(debounce_ms=1)
    assert store.settings.debounce_ms == 200


def test_corrupt_config_backed_up_and_defaults(tmp_path):
    path = tmp_path / "config.json"
    path.write_text("{ this is not valid json", encoding="utf-8")
    store = ConfigStore(path)
    assert store.load_error
    assert store.servers == [] and store.projects == []
    assert store.settings.debounce_ms == 800
    backups = list(tmp_path.glob("config.json.corrupt-*"))
    assert len(backups) == 1
    assert not path.exists()


def test_snapshot_is_deep_copy(tmp_path):
    store = _store(tmp_path)
    server = store.upsert_server(_server())
    store.upsert_project(_project(tmp_path, server))
    projects, servers, settings = store.snapshot()
    projects[0].name = "被后台修改"
    servers[0].password = "changed"
    settings.debounce_ms = 999
    assert store.projects[0].name == "官网"
    assert store.server_by_id(server.id).password == "p@ssw0rd-密码"
    assert store.settings.debounce_ms == 800
