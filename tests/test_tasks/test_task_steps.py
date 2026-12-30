import sys
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from module.accounts.runtime import AccountError
from module.game.adb_transport import AdbError
from tasks.base import task_steps
from utils.pause import RunStopRequested


@pytest.fixture
def journal(monkeypatch):
    """按发生顺序记下错误日志、步骤事件和回主界面。"""
    events = []
    monkeypatch.setattr(task_steps.log, "error", lambda message: events.append(("log", message)))
    monkeypatch.setattr(task_steps.screen, "change_to", lambda *args, **kwargs: events.append(("main",)))
    monkeypatch.setattr(task_steps, "save_error_screenshot", Mock())
    return events


def broken():
    raise RuntimeError("未确认邮箱附件状态")


def test_reports_each_step_and_continues_after_failures(journal):
    steps = [("委托", lambda: None), ("邮件", broken), ("支援", lambda: False), ("短信", lambda: True)]

    assert task_steps.run_steps(steps, on_step=lambda name, state: journal.append((name, state))) is False
    # 失败时先写原因、再报失败、最后回主界面。
    assert journal == [
        ("委托", "started"), ("委托", "succeeded"),
        ("邮件", "started"), ("log", "邮件失败：未确认邮箱附件状态"), ("邮件", "failed"), ("main",),
        ("支援", "started"), ("log", "支援未完成"), ("支援", "failed"), ("main",),
        ("短信", "started"), ("短信", "succeeded"),
    ]


def test_failure_in_final_step_does_not_navigate_before_returning(journal):
    steps = [("委托", lambda: None), ("邮件", broken), ("支援", lambda: False)]

    assert task_steps.run_steps(steps) is False
    assert journal == [("log", "邮件失败：未确认邮箱附件状态"), ("main",), ("log", "支援未完成")]
    assert task_steps.run_steps([("委托", lambda: None)]) is True


@pytest.mark.parametrize("error", [AccountError("account_mismatch", "当前登录账号与任务账号不符"),
                                 AdbError("disconnected", "设备已断开"), RunStopRequested()])
def test_fatal_errors_and_stop_requests_end_without_a_result(journal, error):
    def fatal():
        raise error

    later = Mock()
    with pytest.raises(type(error)):
        task_steps.run_steps([("清体力", fatal), ("每日实训", later)],
                             on_step=lambda name, state: journal.append((name, state)))
    assert journal == [("清体力", "started")]
    later.assert_not_called()


@pytest.mark.parametrize("code", ["frame_timeout", "frame_clock_unavailable"])
def test_4399_frame_failure_is_local_to_the_step(journal, monkeypatch, code):
    monkeypatch.setattr(task_steps, "cfg", SimpleNamespace(control_backend="adb", adb_game_client="m4399"))
    first = Mock(side_effect=AdbError(code, "暂时无帧"))
    later = Mock(return_value=True)
    assert task_steps.run_steps([("培养目标", first), ("清体力", later)],
                               on_step=lambda *event: journal.append(event)) is False
    assert journal == [
        ("培养目标", "started"), ("log", "培养目标失败：暂时无帧"), ("培养目标", "failed"), ("main",),
        ("清体力", "started"), ("清体力", "succeeded"),
    ]
    first.assert_called_once()
    later.assert_called_once()


@pytest.mark.parametrize("backend, client, code", [
    ("adb", "cn", "frame_timeout"), ("adb", "cloud", "frame_timeout"),
    ("playcover", "m4399", "frame_timeout"), ("adb", "m4399", "disconnected"),
    ("adb", "m4399", "invalid_response"), ("adb", "m4399", "inject_denied"),
])
@pytest.mark.parametrize("during_recovery", [False, True])
def test_frame_isolation_leaves_other_modes_and_fatal_errors_unchanged(
        journal, monkeypatch, backend, client, code, during_recovery):
    monkeypatch.setattr(task_steps, "cfg", SimpleNamespace(control_backend=backend, adb_game_client=client))
    monkeypatch.setattr(task_steps, "raise_if_cloud_floating_ball", Mock())
    error = AdbError(code, "中断")
    navigate = Mock(side_effect=error)
    monkeypatch.setattr(task_steps.screen, "change_to", navigate)
    first = Mock(return_value=False, side_effect=None if during_recovery else error)
    later = Mock()
    with pytest.raises(AdbError) as caught:
        task_steps.run_steps([("清体力", first), ("日常领奖", later)])
    assert caught.value is error
    assert navigate.call_count == int(during_recovery)
    later.assert_not_called()


def test_android_step_failures_do_not_import_desktop_screenshots(monkeypatch):
    # 安卓安装包里没有 utils.screenshot_util：步骤失败时不能导入它，出错画面由 App 自己保存。
    monkeypatch.setattr(task_steps.sys, "platform", "android")
    monkeypatch.setitem(sys.modules, "utils.screenshot_util", None)
    assert task_steps.save_error_screenshot(Mock(), error="邮件未完成", kind="step", since=None) is None


def test_desktop_step_failures_save_screenshots(monkeypatch):
    from utils import screenshot_util

    saved = Mock(return_value="error.png")
    monkeypatch.setattr(screenshot_util, "save_error_screenshot", saved)
    logger = Mock()
    assert task_steps.save_error_screenshot(logger, error="邮件未完成", kind="step", since="marker") == "error.png"
    saved.assert_called_once_with(logger, error="邮件未完成", kind="step", since="marker")
