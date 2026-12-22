"""轻量异步任务：把阻塞的 SFTP 连接测试/目录读取放到线程池，避免卡住界面。"""

from __future__ import annotations

from typing import Any, Callable

from PySide6.QtCore import QObject, QRunnable, QThreadPool, Signal

_ACTIVE: set["_Task"] = set()


class _TaskSignals(QObject):
    succeeded = Signal(object)
    failed = Signal(str)
    finished = Signal()


class _Task(QRunnable):
    def __init__(self, fn: Callable[..., Any], args: tuple, kwargs: dict):
        super().__init__()
        self.signals = _TaskSignals()
        self._fn = fn
        self._args = args
        self._kwargs = kwargs
        self.setAutoDelete(True)

    def run(self) -> None:  # 在线程池线程执行
        try:
            result = self._fn(*self._args, **self._kwargs)
        except Exception as exc:  # noqa: BLE001
            try:
                self.signals.failed.emit(str(exc) or exc.__class__.__name__)
            except RuntimeError:
                pass
        else:
            try:
                self.signals.succeeded.emit(result)
            except RuntimeError:
                pass
        finally:
            try:
                self.signals.finished.emit()
            except RuntimeError:
                pass


def run_async(
    fn: Callable[..., Any],
    on_success: Callable[[Any], None] | None = None,
    on_error: Callable[[str], None] | None = None,
    on_finished: Callable[[], None] | None = None,
    *args: Any,
    **kwargs: Any,
) -> None:
    """在线程池中执行 fn(*args, **kwargs)。

    回调应当是主线程 QObject 的绑定方法，这样 Qt 会自动排队到主线程执行；
    若接收者已销毁，连接会自动断开，不会触发已删除控件。
    """
    task = _Task(fn, args, kwargs)
    signals = task.signals
    if on_success is not None:
        signals.succeeded.connect(on_success)
    if on_error is not None:
        signals.failed.connect(on_error)
    if on_finished is not None:
        signals.finished.connect(on_finished)
    _ACTIVE.add(task)

    def _cleanup() -> None:
        _ACTIVE.discard(task)

    signals.finished.connect(_cleanup)
    QThreadPool.globalInstance().start(task)
