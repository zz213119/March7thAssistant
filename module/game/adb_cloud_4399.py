"""4399 游戏盒「云玩」入口：进入「我的游戏」→ 点星穹铁道的云玩 → 选线路排队 → 排队成功后及时进入。

沿用 CloudAppStartup 的截止时间、点击冷却和排队进度机制，只替换对界面的判断。
进入游戏画面后 handle() 返回 False，交还给触屏版游戏的启动流程。
"""
import math
import re
import time

from module.game import adb_cloud_4399_logic as logic
from module.game.adb_cloud import CloudAppStartup, _find, _ocr_summary, _read_text
from module.game.adb_transport import AdbError
from module.localization import tr
from module.logger import log
from utils.pause import RunStopRequested, pause_ctl

_ANYWHERE = (0, 0, 100000, 100000)  # 游戏盒是竖屏应用，放进横屏虚拟屏后版面不固定，所以按整屏找文字


def _rotate_clockwise(image):
    if hasattr(image, "convert"):  # PIL
        from PIL import Image

        return image.transpose(Image.Transpose.ROTATE_270)
    import numpy as np

    return np.ascontiguousarray(np.rot90(image, k=-1))


class Cloud4399Startup(CloudAppStartup):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._last_queue_report = None
        self._next_queue_report = 0.0
        self._turned_logged = False

    def _begin_queue(self):
        if self.queue_deadline is not None:
            return
        try:
            raw = getattr(self.config, "cloud_game_max_queue_time", 0)
            if isinstance(raw, bool):
                raise ValueError
            minutes = float(raw)
            seconds = minutes * 60
            if not math.isfinite(seconds) or minutes < 0:
                raise ValueError
        except (TypeError, ValueError, OverflowError) as error:
            raise AdbError("cloud_queue_time_config", tr("cloud_game_max_queue_time 必须是有限的非负分钟数")) from error
        self.queue_deadline = math.inf if minutes == 0 else time.monotonic() + seconds
        self.deadline = self.queue_deadline

    def _report_queue(self, rows):
        joined = "".join(row.text for row in sorted(rows, key=lambda row: (row.top, row.left)))
        summary = logic.queue_summary(joined)
        now = time.monotonic()
        if summary and summary != self._last_queue_report and now >= self._next_queue_report:
            self._last_queue_report = summary
            self._next_queue_report = now + 10
            log.info(f"4399 云玩排队进度：{summary}")
            self._notify("queue", summary)

    def _read_rows(self, image):
        """识别当前画面；画面横躺时顺时针转正再识别。

        转正后的坐标就是竖屏逻辑坐标，可以直接用于点击。进入串流后画面本来就是正的，不会走到这里。
        """
        rows = _read_text(image)
        if not logic.looks_sideways(rows):
            return rows
        turned = _read_text(_rotate_clockwise(image))
        if logic.has_box_text(turned) and not logic.looks_sideways(turned):
            if not self._turned_logged:
                self._turned_logged = True
                log.info("4399 云玩：虚拟屏画面是横躺的，按竖屏识别和点击")
            return turned
        return rows

    def handle(self, image, inputs):
        if time.monotonic() < self.next_read:
            return True
        self.next_read = time.monotonic() + 2
        try:
            rows = self._read_rows(image)
        except RunStopRequested:
            raise
        except Exception as error:
            log.debug(f"4399 云玩文字暂时不可用，等待新画面：{error}")
            return True
        pause_ctl.check_stop()
        if time.monotonic() >= self.deadline:
            return True
        text = "\n".join(row.text for row in rows)

        if any(word in text for word in ("账号密码", "短信验证码", "安全验证", "手机号登录")):
            raise AdbError("manual_action_required", tr("4399 游戏盒需要登录或安全验证，本次任务已中断，请先在设备上完成登录"),
                           manual_action="login")
        if any(word in text for word in ("云玩时长不足", "时长不足", "时长已用尽", "时长已用完")):
            raise AdbError("cloud_time_exhausted", tr("4399 云玩时长不足，本次任务已中断，请在 4399 游戏盒中检查剩余时长"))

        # 排队成功后只有 60 秒可以进入，优先级最高；超时会丢掉排位。
        if "排队成功" in text:
            enter = _find(rows, ("立即进入",), _ANYWHERE)
            if enter:
                log.info("4399 云玩排队成功，点击立即进入")
                if self.queue_deadline is None:
                    # 没经过排队（无需排队）也要开始检查是否已进入串流画面。
                    self.queue_deadline = time.monotonic()
                self._click("queue_enter", enter, inputs)
            return True

        waits = logic.line_waits(rows)
        if "请选择队列" in text or len(waits) >= 2:
            choice = logic.choose_line({name: minutes for name, (_, minutes) in waits.items()})
            if choice is None:
                return True  # 等待时间还没读全，下一轮再看
            log.info("4399 云玩线路选择：" + "，".join(
                f"{name}={'未读到' if minutes is None else minutes}" for name, (_, minutes) in waits.items())
                + f" → {choice}")
            self._click("select_line", waits[choice][0], inputs)
            return True

        if any(word in text for word in ("取消排队", "最小化排队", "排队中")):
            self._begin_queue()
            if not self.queue_finished:
                self.attempts.clear()
                self.retry_at.clear()
                self._state("queue", "4399 云玩正在排队，等待进入游戏")
                self._report_queue(rows)
            return True

        if any(row.text.startswith("加载中") or row.text.startswith("游戏加载中") for row in rows):
            return True

        detail = next((row for row in rows if row.text.endswith("免下载云玩")), None)
        if detail:
            self._click("detail_cloud_play", detail, inputs)
            return True

        if logic.is_my_game_page(text):
            button = logic.find_game_play_button(rows)
            if button is not None:
                self._state("lobby", "4399 云玩：在「我的游戏」里找到星穹铁道，点击云玩")
                self._click("start_cloud", button, inputs)
                return True
            tab = _find(rows, ("云游戏",), _ANYWHERE)
            if tab:
                self._click("cloud_tab", tab, inputs)
            else:
                log.debug(f"4399 云玩：我的游戏里没找到星穹铁道的云玩按钮（summary={_ocr_summary(rows)}）")
            return True

        entry = _find(rows, ("我的即玩",), _ANYWHERE)
        if entry:
            self._click("my_game", entry, inputs)
            return True
        return False

    def timeout_error(self):
        if self.queue_deadline is not None and not self.queue_finished:
            return AdbError("cloud_queue_timeout", tr("4399 云玩排队超时，本次任务已中断"))
        return AdbError("cloud_app_start_timeout", tr("4399 云玩启动超时，本次任务已中断，请在设备上检查游戏盒的登录、网络和云玩提示"))
