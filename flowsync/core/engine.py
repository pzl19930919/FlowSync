"""增量文件监听与上传引擎。

设计要点（面向大目录与多项目场景）：
- 基于 watchdog（Windows 下为 ReadDirectoryChangesW）的事件驱动监听，不做周期性全量扫描；
  仅在“目录被整体移动/重命名”时对受影响的那一棵子树做有上限的按需登记。
- 事件线程只做路径过滤与登记；同一路径的连续事件在 pending 中合并为一条。
- 防抖窗口（默认 800ms）结束后才上传，避免编辑器/构建工具高频写入造成重复上传。
- 以 (size, mtime_ns) 作为文件指纹，与最近一次成功上传的指纹一致时跳过。
- 上传先写同目录临时文件再原子重命名；上传期间若文件再次变化，自动重新排队补传。
- 失败使用指数退避自动重试；连接类故障对所有待传任务统一退避，避免断网时的连接风暴。
"""

from __future__ import annotations

import logging
import os
import posixpath
import stat
import threading
import time
from dataclasses import dataclass
from typing import Callable

from watchdog.events import FileSystemEventHandler
from watchdog.observers import Observer

from .ignore_rules import IgnoreMatcher, IgnoreRuleError, normalize_rel
from .models import AppSettings, ProjectConfig, ServerConfig, now_text
from .sftp import (
    SFTPClient,
    SFTPConnectionError,
    SFTPError,
    describe_exception,
    normalize_remote_path_input,
)

log = logging.getLogger(__name__)

# 用户界面使用的项目运行状态
STATUS_DISABLED = "disabled"
STATUS_STOPPED = "stopped"
STATUS_LISTENING = "listening"
STATUS_SYNCING = "syncing"
STATUS_WAITING = "waiting"
STATUS_MISSING = "missing"
STATUS_ERROR = "error"

MAX_DIR_MOVE_SCAN = 5000
HEALTH_INTERVAL = 1.5


def human_size(num: int | float) -> str:
    value = float(num or 0)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if value < 1024 or unit == "TB":
            if unit == "B":
                return f"{int(value)} B"
            return f"{value:.1f} {unit}"
        value /= 1024
    return f"{value:.1f} TB"


def _duration_text(duration_ms: float) -> str:
    if duration_ms >= 1000:
        return f"{duration_ms / 1000:.2f} s"
    return f"{duration_ms:.0f} ms"


@dataclass
class _Pending:
    rel: str
    key: str
    action: str = "upload"  # upload | delete
    first_event: float = 0.0
    last_event: float = 0.0
    attempts: int = 0
    next_attempt: float = 0.0


@dataclass
class _UploadedRecord:
    rel: str
    fingerprint: tuple[int, int]


class _Handler(FileSystemEventHandler):
    """watchdog 回调：只做轻量过滤和登记，绝不在事件线程里做网络或磁盘重操作。"""

    def __init__(self, runtime: "ProjectRuntime"):
        super().__init__()
        self.runtime = runtime

    def on_created(self, event):
        if event.is_directory:
            return
        self.runtime._on_file_event(event.src_path, "created")

    def on_modified(self, event):
        if event.is_directory:
            return
        self.runtime._on_file_event(event.src_path, "modified")

    def on_deleted(self, event):
        if event.is_directory:
            self.runtime._on_directory_event(event.src_path, "deleted")
        else:
            self.runtime._on_file_event(event.src_path, "deleted")

    def on_moved(self, event):
        if event.is_directory:
            self.runtime._on_directory_moved(event.src_path, event.dest_path)
        else:
            self.runtime._on_file_event(event.src_path, "deleted")
            self.runtime._on_file_event(event.dest_path, "created")

    def on_events_lost(self, event):
        self.runtime._on_events_lost()


class ProjectRuntime:
    """单个项目的监听与上传运行时（一个监听线程 + 一个上传工作线程）。"""

    def __init__(
        self,
        project: ProjectConfig,
        server: ServerConfig,
        settings: AppSettings,
        emit_activity: Callable[..., None],
        metric_cb: Callable[[str, int], None] | None = None,
    ):
        self.project = project
        self.project_id = project.id
        self.project_name = project.name
        self.server = server
        self.remote_base = normalize_remote_path_input(project.remote_path) or "/"
        self.sync_deletes = bool(project.sync_deletes)
        self.debounce = max(0.2, float(settings.debounce_ms) / 1000.0)
        self.root = os.path.abspath(os.path.expandvars(os.path.expanduser(project.local_path)))
        self._emit_activity_cb = emit_activity
        self._metric_cb = metric_cb

        self._matcher_error = ""
        try:
            self.matcher = IgnoreMatcher(settings.global_ignore, project.ignore_rules)
        except IgnoreRuleError as exc:
            self._matcher_error = str(exc)
            self.matcher = IgnoreMatcher("", "")

        self._cond = threading.Condition()
        self._pending: dict[str, _Pending] = {}
        self._failed_keys: set[str] = set()
        self._uploaded: dict[str, _UploadedRecord] = {}
        self._ignored_events = 0
        self._duplicate_skips = 0
        self._lost_batches = 0
        self._uploaded_count = 0
        self._deleted_count = 0
        self._bytes_uploaded = 0
        self._last_sync = ""
        self._active_rel: str | None = None
        self._conn_fail_streak = 0
        self._conn_block_until = 0.0
        self._last_lost_warning = 0.0
        self._observer_state = "stopped"
        self._observer_message = ""
        self._observer: Observer | None = None
        self._observer_fail_count = 0
        self._last_error_emit = 0.0

        self._stop_event = threading.Event()
        self._worker: threading.Thread | None = None
        self._client = SFTPClient(server)

    # ------------------------------------------------------------------ lifecycle
    def start(self) -> None:
        if self._worker is not None and self._worker.is_alive():
            return
        self._stop_event.clear()
        self._worker = threading.Thread(
            target=self._run, name=f"sync-{self.project_id}", daemon=True
        )
        self._worker.start()

    def stop(self, timeout: float = 3.0) -> None:
        self._stop_event.set()
        obs = self._observer
        self._observer = None
        if obs is not None:
            try:
                obs.stop()
            except Exception:
                pass
        # 关闭底层连接，尽量中断正在阻塞的上传，避免退出时长时间等待
        try:
            self._client.close()
        except Exception:
            pass
        worker = self._worker
        if worker is not None and worker is not threading.current_thread():
            worker.join(timeout=timeout)
        with self._cond:
            self._pending.clear()
            self._failed_keys.clear()
            self._active_rel = None
            self._observer_state = "stopped"
            self._cond.notify_all()

    # ------------------------------------------------------------------ watchdog callbacks
    def _relative(self, abs_path: str) -> str | None:
        if not abs_path:
            return None
        try:
            rel = os.path.relpath(abs_path, self.root)
        except ValueError:
            return None
        if rel in (".", "") or rel == ".." or rel.startswith(".." + os.sep) or os.path.isabs(rel):
            return None
        return rel.replace(os.sep, "/")

    def _is_ignored(self, rel: str, is_dir: bool = False) -> bool:
        try:
            return self.matcher.is_ignored(rel, is_dir)
        except Exception:
            return False

    def _on_file_event(self, abs_path: str, action: str) -> None:
        try:
            if self._stop_event.is_set():
                return
            rel = self._relative(abs_path)
            if not rel:
                return
            if self._is_ignored(rel, False):
                with self._cond:
                    self._ignored_events += 1
                return
            key = rel.casefold()
            now = time.monotonic()
            if action == "deleted":
                self._schedule_delete(rel, key, now)
            else:
                self._schedule_upload(rel, key, now)
        except Exception:  # 事件回调绝不能抛出异常，否则会终止监听线程
            log.exception("处理文件事件失败：%s", abs_path)

    def _schedule_upload(self, rel: str, key: str, now: float) -> None:
        with self._cond:
            if self._stop_event.is_set():
                return
            item = self._pending.get(key)
            if item is not None and item.action == "upload":
                item.last_event = now
                if item.attempts > 0:
                    # 文件又发生变化：立即按新内容重试，不必等旧的退避时间
                    item.next_attempt = 0.0
            else:
                self._pending[key] = _Pending(
                    rel=rel, key=key, action="upload", first_event=now, last_event=now
                )
            self._cond.notify_all()

    def _schedule_delete(self, rel: str, key: str, now: float) -> None:
        with self._cond:
            if self._stop_event.is_set():
                return
            self._failed_keys.discard(key)
            if self.sync_deletes:
                prior = self._pending.get(key)
                first = prior.first_event if prior is not None and prior.action == "delete" else now
                self._pending[key] = _Pending(
                    rel=rel, key=key, action="delete", first_event=first, last_event=now
                )
            else:
                # 未开启“同步删除”：取消尚未上传的任务，远端已存在的文件保持不动
                self._pending.pop(key, None)
            self._cond.notify_all()

    def _on_directory_event(self, abs_path: str, action: str) -> None:
        try:
            rel = self._relative(abs_path)
            if not rel:
                return
            if self._is_ignored(rel, True):
                return
            if action == "deleted":
                self._drop_directory_prefix(rel)
        except Exception:
            log.exception("处理目录事件失败：%s", abs_path)

    def _on_directory_moved(self, src_abs: str, dst_abs: str) -> None:
        """目录整体移动：旧路径下的待传任务作废，新路径对应子树按需登记（有上限）。"""
        try:
            if self._stop_event.is_set():
                return
            src_rel = self._relative(src_abs)
            dst_rel = self._relative(dst_abs)
            if src_rel and not self._is_ignored(src_rel, True):
                self._drop_directory_prefix(src_rel)
            if dst_rel and os.path.isdir(dst_abs) and not self._is_ignored(dst_rel, True):
                self._scan_directory_for_uploads(dst_rel)
        except Exception:
            log.exception("处理目录移动事件失败：%s -> %s", src_abs, dst_abs)

    def _drop_directory_prefix(self, dir_rel: str) -> None:
        prefix = normalize_rel(dir_rel).casefold().rstrip("/") + "/"
        now = time.monotonic()
        with self._cond:
            for key in [k for k in self._pending if k.startswith(prefix)]:
                self._pending.pop(key, None)
                self._failed_keys.discard(key)
            if self.sync_deletes:
                for key, rec in self._uploaded.items():
                    if key.startswith(prefix) and key not in self._pending:
                        self._pending[key] = _Pending(
                            rel=rec.rel, key=key, action="delete", first_event=now, last_event=now
                        )
            self._cond.notify_all()

    def _scan_directory_for_uploads(self, dir_rel: str) -> None:
        """仅用于“目录被整体移入/重命名”后的子树登记，上限 MAX_DIR_MOVE_SCAN。"""
        base_abs = os.path.join(self.root, *normalize_rel(dir_rel).split("/"))
        found: list[str] = []
        ignored = 0
        truncated = False

        def onerror(_exc):
            return

        for current, dirs, files in os.walk(base_abs, onerror=onerror):
            cur_rel = self._relative(current)
            if cur_rel is None:
                dirs[:] = []
                continue
            kept: list[str] = []
            for d in dirs:
                d_rel = f"{cur_rel}/{d}" if cur_rel else d
                if self._is_ignored(d_rel, True):
                    ignored += 1
                else:
                    kept.append(d)
            dirs[:] = kept
            for f in files:
                f_rel = f"{cur_rel}/{f}" if cur_rel else f
                if self._is_ignored(f_rel, False):
                    ignored += 1
                    continue
                found.append(f_rel)
                if len(found) >= MAX_DIR_MOVE_SCAN:
                    truncated = True
                    break
            if truncated:
                break

        now = time.monotonic()
        with self._cond:
            self._ignored_events += ignored
            for f_rel in found:
                key = f_rel.casefold()
                self._pending[key] = _Pending(
                    rel=f_rel, key=key, action="upload", first_event=now, last_event=now
                )
            self._cond.notify_all()
        if truncated:
            self._emit(
                "warning",
                f"移动的目录「{dir_rel}」包含超过 {MAX_DIR_MOVE_SCAN} 个文件，仅登记了前 {MAX_DIR_MOVE_SCAN} 个；"
                "建议将大目录加入忽略规则后分批同步，或单独修改文件触发同步。",
                action="system",
            )

    def _on_events_lost(self) -> None:
        """watchdog 检测到系统事件缓冲区溢出时调用。"""
        now = time.monotonic()
        should_warn = False
        with self._cond:
            self._lost_batches += 1
            if now - self._last_lost_warning > 15.0:
                self._last_lost_warning = now
                should_warn = True
        if should_warn:
            log.warning("[%s] 系统文件事件缓冲区溢出，部分极高频变更可能未捕获", self.project_name)
            self._emit(
                "warning",
                "系统监听缓冲区溢出，极高频的变更可能未完整捕获；建议将 node_modules、构建产物等大目录加入忽略规则。",
                action="system",
            )

    # ------------------------------------------------------------------ worker thread
    def _run(self) -> None:
        if self._matcher_error:
            self._emit("warning", f"忽略规则解析失败，已暂时按空规则运行：{self._matcher_error}", action="system")
        self._check_health(initial=True)
        health_deadline = time.monotonic() + HEALTH_INTERVAL
        try:
            while not self._stop_event.is_set():
                now = time.monotonic()
                if now >= health_deadline:
                    self._check_health()
                    health_deadline = now + HEALTH_INTERVAL
                item = self._next_ready(health_deadline)
                if item is None:
                    continue
                if self._stop_event.is_set():
                    break
                if item.action == "delete":
                    self._process_delete(item)
                else:
                    self._process_upload(item)
        except Exception:
            log.exception("[%s] 上传工作线程异常退出", self.project_name)
            with self._cond:
                self._observer_state = "error"
                self._observer_message = "同步线程异常，请查看日志"
        finally:
            self._stop_observer()
            try:
                self._client.close()
            except Exception:
                pass
            with self._cond:
                self._active_rel = None
                if self._observer_state != "error":
                    self._observer_state = "stopped"
                self._cond.notify_all()

    def _next_ready(self, health_deadline: float) -> _Pending | None:
        with self._cond:
            while not self._stop_event.is_set():
                now = time.monotonic()
                if now >= health_deadline:
                    return None
                block_until = self._conn_block_until
                best_key: str | None = None
                best_due = 0.0
                earliest: float | None = None
                for key, item in self._pending.items():
                    due = max(item.last_event + self.debounce, item.next_attempt, block_until)
                    if due <= now:
                        if best_key is None or due < best_due or (due == best_due and key < best_key):
                            best_key, best_due = key, due
                    elif earliest is None or due < earliest:
                        earliest = due
                if best_key is not None:
                    return self._pending.pop(best_key)
                wake = min(health_deadline, earliest) if earliest is not None else health_deadline
                self._cond.wait(timeout=max(0.01, wake - now))
            return None

    def _process_upload(self, item: _Pending) -> None:
        key = item.key
        local = os.path.join(self.root, *item.rel.split("/"))
        try:
            st = os.stat(local)
        except OSError:
            # 文件在上传前已被删除或移走：丢弃任务
            with self._cond:
                self._failed_keys.discard(key)
                self._cond.notify_all()
            return
        if not stat.S_ISREG(st.st_mode):
            with self._cond:
                self._failed_keys.discard(key)
            return
        fingerprint = (int(st.st_size), int(st.st_mtime_ns))
        with self._cond:
            rec = self._uploaded.get(key)
            if rec is not None and rec.fingerprint == fingerprint:
                self._duplicate_skips += 1
                self._failed_keys.discard(key)
                self._cond.notify_all()
                return
            self._active_rel = item.rel
            self._cond.notify_all()

        remote_path = posixpath.join(self.remote_base, item.rel)
        start = time.perf_counter()
        try:
            size = self._client.upload(local, remote_path)
        except FileNotFoundError:
            with self._cond:
                self._active_rel = None
                self._failed_keys.discard(key)
                self._cond.notify_all()
            return
        except Exception as exc:
            self._handle_failure(item, exc)
            return

        duration_ms = (time.perf_counter() - start) * 1000.0
        try:
            st_after = os.stat(local)
            fp_after = (int(st_after.st_size), int(st_after.st_mtime_ns))
            changed = fp_after != fingerprint
            vanished = False
        except OSError:
            changed = False
            vanished = True
        now = time.monotonic()

        with self._cond:
            self._active_rel = None
            self._conn_fail_streak = 0
            self._conn_block_until = 0.0
            if changed:
                existing = self._pending.get(key)
                if existing is not None and existing.action == "delete":
                    pass
                elif existing is not None:
                    existing.last_event = now
                    existing.attempts = 0
                    existing.next_attempt = 0.0
                else:
                    item.last_event = now
                    item.attempts = 0
                    item.next_attempt = 0.0
                    item.action = "upload"
                    self._pending[key] = item
            else:
                self._uploaded[key] = _UploadedRecord(rel=item.rel, fingerprint=fingerprint)
                self._failed_keys.discard(key)
                self._uploaded_count += 1
                self._bytes_uploaded += size
                self._last_sync = now_text()
                if vanished and self.sync_deletes:
                    self._pending[key] = _Pending(
                        rel=item.rel, key=key, action="delete", first_event=now, last_event=now
                    )
            self._cond.notify_all()

        if changed:
            log.warning("[%s] 文件在上传期间发生变化，已重新排队：%s", self.project_name, item.rel)
            self._emit(
                "warning",
                f"「{item.rel}」在上传期间发生变化，已自动重新排队补传。",
                action="upload",
                rel_path=item.rel,
                size=size,
                duration_ms=duration_ms,
            )
            return

        prefix = "重试成功，已上传" if item.attempts > 0 else "已上传"
        message = f"{prefix} {item.rel}（{human_size(size)}，{_duration_text(duration_ms)}）"
        log.info("[%s] %s -> %s (%s)", self.project_name, item.rel, remote_path, human_size(size))
        self._emit(
            "success",
            message,
            action="upload",
            rel_path=item.rel,
            size=size,
            duration_ms=duration_ms,
        )
        self._metric("upload", size)

    def _process_delete(self, item: _Pending) -> None:
        key = item.key
        remote_path = posixpath.join(self.remote_base, item.rel)
        with self._cond:
            self._active_rel = item.rel
            self._cond.notify_all()
        try:
            removed = self._client.delete_file(remote_path)
        except Exception as exc:
            self._handle_failure(item, exc)
            return
        with self._cond:
            self._active_rel = None
            self._conn_fail_streak = 0
            self._conn_block_until = 0.0
            self._uploaded.pop(key, None)
            self._failed_keys.discard(key)
            if removed:
                self._deleted_count += 1
                self._last_sync = now_text()
            self._cond.notify_all()
        message = (
            f"已删除远端文件 {item.rel}" if removed else f"远端文件本就不存在 {item.rel}，已跳过删除"
        )
        log.info("[%s] %s", self.project_name, message)
        self._emit("success", message, action="delete", rel_path=item.rel)
        if removed:
            self._metric("delete", 1)

    def _handle_failure(self, item: _Pending, exc: BaseException) -> None:
        key = item.key
        now = time.monotonic()
        is_conn = isinstance(exc, SFTPConnectionError)
        desc = describe_exception(exc)
        emit_level = ""
        emit_message = ""
        with self._cond:
            self._active_rel = None
            self._cond.notify_all()
            if self._stop_event.is_set():
                return
            existing = self._pending.get(key)
            if existing is not None and existing.action != item.action:
                # 失败期间任务被新事件替代（例如文件被删除后改为删除远端）
                if existing.action == "delete":
                    self._failed_keys.discard(key)
                return
            if existing is None:
                existing = item
                self._pending[key] = existing
            existing.attempts = max(existing.attempts, item.attempts) + 1
            cancel_like = isinstance(exc, FileNotFoundError)
            if cancel_like:
                self._pending.pop(key, None)
                self._failed_keys.discard(key)
                self._cond.notify_all()
                return
            self._failed_keys.add(key)
            if is_conn:
                streak = self._conn_fail_streak + 1
                self._conn_fail_streak = streak
                delay = min(30.0, 2.0 ** min(streak, 5))  # 2, 4, 8, 16, 30...
                # 连接类故障统一阻塞所有待传任务，避免对同一台服务器反复建连
                self._conn_block_until = max(self._conn_block_until, now + delay)
                existing.next_attempt = 0.0
                if streak == 1 or streak in (3, 6) or streak % 10 == 0:
                    emit_level = "warning" if streak < 3 else "error"
                    emit_message = f"无法连接服务器，{delay:.0f} 秒后自动重试：{desc}"
            else:
                delay = min(30.0, 1.5 * (2 ** min(existing.attempts - 1, 5)))  # 1.5, 3, 6, 12, 24, 30...
                existing.next_attempt = now + delay
                if existing.attempts == 1 or existing.attempts in (3, 6) or existing.attempts % 10 == 0:
                    emit_level = "warning" if existing.attempts < 3 else "error"
                    word = "删除" if item.action == "delete" else "上传"
                    emit_message = f"{word}失败，{delay:.1f} 秒后重试（第 {existing.attempts} 次）：{desc}"
            self._cond.notify_all()
        if emit_message:
            log.warning("[%s] %s %s：%s", self.project_name, item.action, item.rel, desc)
            self._emit(
                emit_level,
                emit_message,
                action=item.action if item.action == "delete" else "upload",
                rel_path=item.rel,
            )

    # ------------------------------------------------------------------ observer health
    def _stop_observer(self) -> None:
        obs = self._observer
        self._observer = None
        if obs is None:
            return
        try:
            obs.stop()
        except Exception:
            pass
        if obs is not threading.current_thread():
            try:
                obs.join(timeout=2.0)
            except Exception:
                pass

    def _set_observer_state(self, state: str, message: str = "") -> None:
        with self._cond:
            self._observer_state = state
            self._observer_message = message
            self._cond.notify_all()

    def _check_health(self, initial: bool = False) -> None:
        if self._stop_event.is_set():
            return
        exists = os.path.isdir(self.root)
        current = self._observer_state
        if not exists:
            if current != "missing":
                self._stop_observer()
                with self._cond:
                    self._observer_state = "missing"
                    self._observer_message = "本地路径不存在，等待恢复"
                    # 根目录不可用期间待上传任务没有意义，清理掉避免恢复后上传过期内容
                    for key in list(self._pending):
                        if self._pending[key].action == "upload" or not self.sync_deletes:
                            self._pending.pop(key, None)
                            self._failed_keys.discard(key)
                    self._cond.notify_all()
                self._emit(
                    "warning",
                    f"本地路径「{self.root}」不存在或已被移除，已暂停监听，路径恢复后将自动继续。",
                    action="system",
                )
            return

        alive = self._observer is not None and self._observer.is_alive()
        if current == "running" and alive:
            return

        if self._observer is not None and not alive:
            self._stop_observer()
            current = "error"
            with self._cond:
                self._observer_state = "error"
                self._observer_message = "监听线程意外退出，正在尝试恢复"

        # 启动或恢复监听
        try:
            obs = Observer()
            obs.schedule(_Handler(self), self.root, recursive=True)
            obs.start()
        except Exception as exc:
            desc = describe_exception(exc)
            with self._cond:
                self._observer_fail_count += 1
                fails = self._observer_fail_count
                self._observer_state = "error"
                self._observer_message = f"监听启动失败：{desc}"
                self._cond.notify_all()
            now = time.monotonic()
            if fails == 1 or fails % 10 == 0 or now - self._last_error_emit > 30:
                self._last_error_emit = now
                log.warning("[%s] 无法启动目录监听：%s", self.project_name, desc)
                self._emit("error", f"无法启动本地目录监听：{desc}", action="system")
            self._observer = None
            return
        if self._stop_event.is_set():
            try:
                obs.stop()
            except Exception:
                pass
            return
        with self._cond:
            self._observer = obs
            self._observer_fail_count = 0
            self._observer_state = "running"
            self._observer_message = ""
            self._cond.notify_all()
        if current in ("missing", "error"):
            self._emit("info", "本地监听已恢复，继续同步文件变化。", action="system")
        log.info("[%s] 开始监听目录：%s", self.project_name, self.root)

    # ------------------------------------------------------------------ helpers
    def _emit(self, level: str, message: str, action: str = "system", rel_path: str = "",
              size: int = 0, duration_ms: float = 0.0) -> None:
        if self._emit_activity_cb is None:
            return
        try:
            self._emit_activity_cb(
                {
                    "ts": now_text(),
                    "level": level,
                    "project_id": self.project_id,
                    "project_name": self.project_name,
                    "action": action,
                    "rel_path": rel_path,
                    "message": message,
                    "size": int(size),
                    "duration_ms": round(float(duration_ms), 1),
                }
            )
        except Exception:
            log.exception("发送同步动态失败")

    def _metric(self, kind: str, value: int) -> None:
        if self._metric_cb is not None:
            try:
                self._metric_cb(kind, value)
            except Exception:
                log.exception("更新同步统计失败")

    # ------------------------------------------------------------------ snapshot
    def snapshot(self) -> dict:
        now = time.monotonic()
        with self._cond:
            state = self._observer_state
            message = self._observer_message
            active = self._active_rel
            queued = len(self._pending)
            retrying = sum(1 for it in self._pending.values() if it.attempts > 0)
            blocked = self._conn_block_until > now
            failed = len(self._failed_keys)
            uploaded = self._uploaded_count
            deleted = self._deleted_count
            nbytes = self._bytes_uploaded
            ignored = self._ignored_events
            duplicates = self._duplicate_skips
            lost = self._lost_batches
            last_sync = self._last_sync

        if state == "missing":
            status, text = STATUS_MISSING, message or "本地路径不存在，等待恢复"
        elif state == "error":
            status, text = STATUS_ERROR, message or "监听异常"
        elif state in ("stopped", "init"):
            status, text = STATUS_STOPPED, ""
        elif active:
            status, text = STATUS_SYNCING, f"正在上传 {active}"
        elif blocked or retrying > 0:
            status, text = STATUS_WAITING, f"等待重试（{max(retrying, queued)} 个任务）"
        elif queued > 0:
            status, text = STATUS_SYNCING, "正在同步变更…"
        else:
            status, text = STATUS_LISTENING, ""

        return {
            "project_id": self.project_id,
            "name": self.project_name,
            "status": status,
            "message": text,
            "queued": queued,
            "retrying": retrying,
            "failed": failed,
            "uploaded": uploaded,
            "deleted": deleted,
            "bytes": nbytes,
            "ignored": ignored,
            "duplicates": duplicates,
            "lost_events": lost,
            "last_sync": last_sync,
            "active_rel": active or "",
        }


class SyncEngine:
    """同步引擎：管理所有项目的运行时，支持启动、停止、重启与配置热更新。"""

    def __init__(self, activity_cb: Callable[[dict], None] | None = None):
        self._control_lock = threading.RLock()
        self._data_lock = threading.RLock()
        self._activity_cb = activity_cb
        self._projects: dict[str, ProjectConfig] = {}
        self._servers: dict[str, ServerConfig] = {}
        self._settings = AppSettings()
        self._runtimes: dict[str, ProjectRuntime] = {}
        self._signatures: dict[str, tuple] = {}
        self._running = False
        self._started_at: str | None = None
        self._session_uploads = 0
        self._session_bytes = 0
        self._session_deleted = 0

    # ------------------------------------------------------------------ configuration
    def set_activity_callback(self, callback: Callable[[dict], None] | None) -> None:
        self._activity_cb = callback

    def configure(self, projects: list[ProjectConfig], servers: list[ServerConfig], settings: AppSettings) -> None:
        """更新配置快照；若正在运行，仅重启受影响的项目，其余监听保持不变。"""
        with self._control_lock:
            with self._data_lock:
                self._projects = {p.id: p for p in projects}
                self._servers = {s.id: s for s in servers}
                self._settings = settings
            if self._running:
                self._reconcile()

    def _runtime_spec(self, project: ProjectConfig, server: ServerConfig, settings: AppSettings) -> tuple[tuple, ProjectRuntime]:
        signature = (
            project.id,
            project.name,
            self._abs_local(project.local_path),
            project.remote_path,
            project.ignore_rules,
            bool(project.sync_deletes),
            server.host,
            int(server.port),
            server.username,
            server.password,
            settings.global_ignore,
            int(settings.debounce_ms),
        )
        runtime = ProjectRuntime(
            project, server, settings, self._emit_activity, self._on_metric
        )
        return signature, runtime

    @staticmethod
    def _abs_local(path: str) -> str:
        return os.path.abspath(os.path.expandvars(os.path.expanduser(path)))

    def _reconcile(self) -> None:
        """按当前配置调整运行时；调用方需持有 _control_lock，且引擎应处于 running。"""
        with self._data_lock:
            projects = list(self._projects.values())
            servers = dict(self._servers)
            settings = self._settings

        desired: dict[str, tuple[tuple, ProjectRuntime]] = {}
        for project in projects:
            if not project.enabled:
                continue
            server = servers.get(project.server_id)
            if server is None:
                log.warning("项目 %s 引用了不存在的服务器，已跳过", project.name)
                continue
            desired[project.id] = self._runtime_spec(project, server, settings)

        # 1) 停止并移除已删除/已禁用/配置已变化的项目
        to_stop: list[ProjectRuntime] = []
        for pid in list(self._runtimes.keys()):
            if pid not in desired or desired[pid][0] != self._signatures.get(pid):
                to_stop.append(self._runtimes.pop(pid))
                self._signatures.pop(pid, None)
                with self._data_lock:
                    self._runtimes.pop(pid, None)
        for runtime in to_stop:
            try:
                runtime.stop()
            except Exception:
                log.exception("停止项目运行时失败")

        # 2) 启动新增或需要重启的项目（在上面 stop 之后，避免同项目新旧线程短暂并存）
        for pid, (signature, runtime) in desired.items():
            if pid in self._runtimes:
                continue
            self._signatures[pid] = signature
            with self._data_lock:
                self._runtimes[pid] = runtime
            try:
                runtime.start()
            except Exception as exc:
                log.exception("启动项目 %s 失败", runtime.project_name)
                self._emit_activity(
                    {
                        "ts": now_text(),
                        "level": "error",
                        "project_id": pid,
                        "project_name": runtime.project_name,
                        "action": "system",
                        "rel_path": "",
                        "message": f"启动项目监听失败：{describe_exception(exc)}",
                        "size": 0,
                        "duration_ms": 0.0,
                    }
                )

    # ------------------------------------------------------------------ lifecycle
    @property
    def is_running(self) -> bool:
        with self._data_lock:
            return self._running

    def start(self) -> bool:
        with self._control_lock:
            if self._running:
                return False
            with self._data_lock:
                self._running = True
                self._started_at = now_text()
                self._session_uploads = 0
                self._session_bytes = 0
                self._session_deleted = 0
            self._reconcile()
            with self._data_lock:
                active = len(self._runtimes)
            log.info("监听已启动，参与同步的项目数：%d", active)
            self._emit_activity(
                {
                    "ts": now_text(),
                    "level": "info",
                    "project_id": "",
                    "project_name": "系统",
                    "action": "system",
                    "rel_path": "",
                    "message": (
                        f"监听已启动，共 {active} 个已启用项目参与同步。"
                        if active
                        else "监听已启动，当前没有已启用的项目。"
                    ),
                    "size": 0,
                    "duration_ms": 0.0,
                }
            )
            return True

    def stop(self) -> bool:
        with self._control_lock:
            if not self._running and not self._runtimes:
                return False
            with self._data_lock:
                self._running = False
            runtimes = list(self._runtimes.values())
            self._runtimes.clear()
            self._signatures.clear()
            for runtime in runtimes:
                try:
                    runtime.stop()
                except Exception:
                    log.exception("停止项目运行时失败")
            with self._data_lock:
                self._started_at = None
            log.info("监听已停止")
            self._emit_activity(
                {
                    "ts": now_text(),
                    "level": "info",
                    "project_id": "",
                    "project_name": "系统",
                    "action": "system",
                    "rel_path": "",
                    "message": "监听已停止，不再捕获新的文件变化。",
                    "size": 0,
                    "duration_ms": 0.0,
                }
            )
            return True

    def restart(self) -> None:
        with self._control_lock:
            self.stop()
            self.start()

    # ------------------------------------------------------------------ callbacks
    def _emit_activity(self, activity: dict) -> None:
        cb = self._activity_cb
        if cb is None:
            return
        try:
            cb(activity)
        except Exception:
            log.exception("发送同步动态失败")

    def _on_metric(self, kind: str, value: int) -> None:
        with self._data_lock:
            if kind == "upload":
                self._session_uploads += 1
                self._session_bytes += int(value)
            elif kind == "delete":
                self._session_deleted += 1

    # ------------------------------------------------------------------ snapshot
    def snapshot(self) -> dict:
        with self._data_lock:
            running = self._running
            started_at = self._started_at
            runtimes = list(self._runtimes.values())
            projects_cfg = dict(self._projects)
            settings = self._settings
            session_uploads = self._session_uploads
            session_bytes = self._session_bytes
            session_deleted = self._session_deleted

        per_project: dict[str, dict] = {}
        totals = {
            "queued": 0,
            "retrying": 0,
            "failed": 0,
            "uploaded": 0,
            "deleted": 0,
            "bytes": 0,
            "ignored": 0,
            "duplicates": 0,
            "lost_events": 0,
            "syncing": 0,
            "listening": 0,
        }
        for runtime in runtimes:
            snap = runtime.snapshot()
            per_project[runtime.project_id] = snap
            totals["queued"] += snap["queued"]
            totals["retrying"] += snap["retrying"]
            totals["failed"] += snap["failed"]
            totals["uploaded"] += snap["uploaded"]
            totals["deleted"] += snap["deleted"]
            totals["bytes"] += snap["bytes"]
            totals["ignored"] += snap["ignored"]
            totals["duplicates"] += snap["duplicates"]
            totals["lost_events"] += snap["lost_events"]
            if snap["status"] == STATUS_SYNCING:
                totals["syncing"] += 1
            if snap["status"] == STATUS_LISTENING:
                totals["listening"] += 1
        totals["session_uploads"] = session_uploads
        totals["session_bytes"] = session_bytes
        totals["session_deleted"] = session_deleted
        totals["enabled_projects"] = sum(1 for p in projects_cfg.values() if p.enabled)
        totals["total_projects"] = len(projects_cfg)
        totals["active_runtimes"] = len(runtimes)
        return {
            "running": running,
            "started_at": started_at,
            "projects": per_project,
            "totals": totals,
            "settings": {"debounce_ms": settings.debounce_ms},
        }
