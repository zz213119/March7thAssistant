"""4399 游戏盒「云玩」入口：进入「我的游戏」→ 点星穹铁道的云玩 → 选线路排队 → 排队成功后及时进入。

沿用 CloudAppStartup 的截止时间、点击冷却和排队进度机制，只替换对界面的判断。
进入游戏画面后 handle() 返回 False，交还给触屏版游戏的启动流程。
"""
import math
import re
import time

from module.game import adb_cloud_4399_logic as logic
from module.game.adb_cloud import CloudAppStartup, _Text, _find, _ocr_summary, _read_text
from module.game.adb_transport import AdbError
from module.localization import tr
from module.logger import log
from utils.pause import RunStopRequested, pause_ctl

_MAX_SCROLLS = 10
_ANYWHERE = (0, 0, 100000, 100000)  # 游戏盒是竖屏应用，放进横屏虚拟屏后版面不固定，所以按整屏找文字


def _size(image):
    if hasattr(image, "convert"):  # PIL
        return image.size
    return image.shape[1], image.shape[0]


def _rotate_clockwise(image):
    if hasattr(image, "convert"):  # PIL
        from PIL import Image

        return image.transpose(Image.Transpose.ROTATE_270)
    import numpy as np

    return np.ascontiguousarray(np.rot90(image, k=-1))


def _content_columns(image):
    """画面里非黑边部分的左右边界 [left, right)；整幅全黑时返回整个宽度。"""
    import numpy as np

    columns = np.flatnonzero((np.asarray(image)[..., :3] > 24).any(axis=(0, 2)))
    if not len(columns):
        return 0, _size(image)[0]
    return int(columns[0]), int(columns[-1]) + 1


def _read_content(image):
    """识别画面文字。竖屏应用只占横屏中间一条时，裁掉两侧黑边并放大两倍再识别，坐标换回原画面。"""
    import numpy as np
    from PIL import Image

    pixels = np.asarray(image)
    width, height = _size(image)
    left, right = _content_columns(image)
    if right - left >= width * 0.6:
        return _read_text(image)
    crop = Image.fromarray(pixels[:, left:right]).resize(((right - left) * 2, height * 2), Image.Resampling.BICUBIC)
    if not hasattr(image, "convert"):
        crop = np.asarray(crop)
    return [_Text(row.text, row.left / 2 + left, row.top / 2, row.right / 2 + left, row.bottom / 2)
            for row in _read_text(crop)]


class Cloud4399Startup(CloudAppStartup):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._last_queue_report = None
        self._next_queue_report = 0.0
        self._turned_logged = False
        self._screen = (1280, 720)
        self._line_seen = None  # 上一轮看到的 (线路, 纵坐标)，用来等面板滑到位
        self._line_chosen = False
        self._turned = False
        self._scrolls = 0
        self._next_scroll = 0.0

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

        返回的是转正后的竖屏坐标，点击和滑动前要用 _input_point 换回原画面坐标。进入串流后画面本来就是正的。
        """
        rows = _read_content(image)
        self._screen = _size(image)
        self._turned = False
        if not logic.looks_sideways(rows):
            return rows
        turned_image = _rotate_clockwise(image)
        turned = _read_text(turned_image)
        if logic.has_box_text(turned) and not logic.looks_sideways(turned):
            self._screen = _size(turned_image)
            self._turned = True
            if not self._turned_logged:
                self._turned_logged = True
                log.info("4399 云玩：虚拟屏画面是横躺的，按竖屏识别和点击")
            return turned
        return rows

    def _input_point(self, x, y):
        if not self._turned:
            return x, y
        # 转正后画面的宽度等于原画面高度
        return logic.to_frame_point(x, y, self._screen[0])

    def _click(self, action, row, inputs):
        x, y = self._input_point(*row.point)
        log.debug(f"4399 云玩点击 {row.text} 坐标=({x:.0f}, {y:.0f}) 画面={self._screen} 横躺={self._turned}")
        super()._click(action, _Text(row.text, x, y, x, y), inputs)

    def _scroll_list(self, rows, inputs):
        """星穹铁道不在当前这一屏时向上滑动列表。慢速滑动并在终点停顿，避免惯性滑过头。"""
        now = time.monotonic()
        if now < self._next_scroll:
            return
        if self._scrolls >= _MAX_SCROLLS:
            log.info(f"4399 云玩：滑动 {self._scrolls} 次仍未找到星穹铁道（summary={_ocr_summary(rows)}）")
            raise AdbError("cloud_app_input_unconfirmed",
                           tr("4399 云玩：在「我的游戏」里没有找到星穹铁道(官服)，请确认它在云游戏列表中"))
        width, height = self._screen
        x = width // 2
        if inputs.mouse_drag(*self._input_point(x, int(height * 0.72)), *self._input_point(x, int(height * 0.45)),
                             0.6, 0.4) is False:
            return
        self._scrolls += 1
        self._next_scroll = now + 3
        log.info(f"4399 云玩：当前屏没有星穹铁道的云玩按钮，向下翻列表（第 {self._scrolls} 次）")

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

        if logic.needs_login(rows):
            raise AdbError("manual_action_required", tr("4399 游戏盒需要登录或安全验证，本次任务已中断，请先在设备上完成登录"),
                           manual_action="login")
        if any(word in text for word in ("云玩时长不足", "时长不足", "时长已用尽", "时长已用完")):
            raise AdbError("cloud_time_exhausted", tr("4399 云玩时长不足，本次任务已中断，请在 4399 游戏盒中检查剩余时长"))

        restart = logic.find_restart_confirm(rows)
        if restart:
            log.info("4399 云玩：游戏更新完成，确认重启")
            self._click("game_restart", restart, inputs)
            return True

        # 排队成功后只有 60 秒可以进入，优先级最高；超时会丢掉排位。
        if "排队成功" in text:
            enter = _find(rows, ("立即进入",), _ANYWHERE)
            if enter is None and not self._turned:
                point = logic.clipped_enter_point(rows, _content_columns(image)[1])
                if point:
                    enter = _Text("立即进入（露出部分）", *point, *point)
            if enter:
                log.info("4399 云玩排队成功，点击立即进入")
                if self.queue_deadline is None:
                    # 没经过排队（无需排队）也要开始检查是否已进入串流画面。
                    self.queue_deadline = time.monotonic()
                self._click("queue_enter", enter, inputs)
            return True

        # 错过了 60 秒：点弹窗左侧的「取消」回到列表，下一轮重新点云玩排队
        if "超时未进入" in text:
            cancel = next((row for row in rows if row.text == "取消"), None)
            if cancel:
                log.info("4399 云玩：超时未进入游戏，关闭弹窗后重新排队")
                self._click("queue_expired", cancel, inputs)
            return True

        # 「是否切换队列」：刚由本任务选过线路时确认切换，否则保持原队列
        if "是否切换队列" in text:
            cancel = next((row for row in rows if row.text == "取消"), None)
            if cancel is None:
                return True
            if not self._line_chosen:
                self._click("switch_cancel", cancel, inputs)
                return True
            confirm = _find(rows, ("确认", "确定", "切换", "确认切换"), _ANYWHERE)
            if confirm is None:
                point = logic.clipped_enter_point(rows, _content_columns(image)[1], "取消")
                confirm = _Text("确认切换（露出部分）", *point, *point)
            log.info("4399 云玩：确认切换到刚选的线路")
            self._click("switch_confirm", confirm, inputs)
            return True

        waits = logic.line_waits(rows)
        if "请选择队列" in text or len(waits) >= 2:
            choice = logic.choose_line({name: minutes for name, (_, minutes) in waits.items()})
            if choice is None or len(waits) < 2:
                return True  # 等待时间还没读全，下一轮再看
            # 面板滑出过程中坐标还在变，连续两轮位置一致才点，避免点到别的线路
            seen, self._line_seen = self._line_seen, (choice, waits[choice][0].point[1])
            if seen is None or seen[0] != choice or abs(seen[1] - self._line_seen[1]) > 12:
                return True
            log.info("4399 云玩线路选择：" + "，".join(
                f"{name}={'未读到' if minutes is None else minutes}" for name, (_, minutes) in waits.items())
                + f" → {choice}")
            self._line_seen = None
            self._line_chosen = True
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
            # 往下翻过之后「云游戏」页签会滚出屏幕，不能因此反复点「即玩」
            if not self._scrolls and not any(row.text in ("云游戏", "闪玩") for row in rows):
                tab = _find(rows, ("即玩",), _ANYWHERE)  # 停在「全部游戏」等别的页签上
                if tab:
                    self._click("play_tab", tab, inputs)
                    return True
            self._scroll_list(rows, inputs)
            return True

        entry = _find(rows, ("我的即玩",), _ANYWHERE)
        if entry:
            self._click("my_game", entry, inputs)
            return True
        # 虚拟屏里首页只露出顶部，「我的即玩」看不到：走底部「我」→「我的游戏」
        card = logic.find_my_games_card(rows)
        if card:
            self._click("my_games_card", card, inputs)
            return True
        me = logic.find_me_tab(rows)
        if me:
            self._state("lobby", "4399 云玩：从「我」进入「我的游戏」")
            self._click("me_tab", me, inputs)
            return True
        return False

    def timeout_error(self):
        if self.queue_deadline is not None and not self.queue_finished:
            return AdbError("cloud_queue_timeout", tr("4399 云玩排队超时，本次任务已中断"))
        return AdbError("cloud_app_start_timeout", tr("4399 云玩启动超时，本次任务已中断，请在设备上检查游戏盒的登录、网络和云玩提示"))
