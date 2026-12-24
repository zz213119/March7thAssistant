"""4399 游戏盒「云玩」入口的文字判断。只依赖标准库，不碰 OCR 和控制器，方便单元测试。
文件名必须以 adb 开头，安卓构建只打包 module/game/adb*.py。

rows 是 OCR 行：需要 text、left、top、right、bottom 属性。
"""
import re

APP_PACKAGE = "com.m4399.gamecenter"
LINE_TITLES = ("普通线路一", "普通线路二", "普通线路三")
MEMBER_LINE = "会员专属线路"
# 等待时间相同时的先后：线路二的说明提到可能不定期需要重新登录，放最后。
_TIE_ORDER = {"普通线路一": 0, "普通线路三": 1, "普通线路二": 2}


def _center_y(row):
    return (row.top + row.bottom) / 2


def parse_wait_minutes(text):
    """线路卡片上的等待时间（分钟）。「无需排队」为 0，读不出来返回 None。"""
    text = re.sub(r"\s+", "", text or "")
    if "无需排队" in text:
        return 0
    start = text.find("预计")
    if start < 0:
        return None
    # 「开通会员省 54 分钟」是广告，不能算进等待时间。
    rest = re.split(r"开通|省", text[start + 2:])[0]
    hours = re.search(r"(\d+)小时", rest)
    minutes = re.search(r"(\d+)分钟", rest)
    if not hours and not minutes:
        return None
    return (int(hours[1]) * 60 if hours else 0) + (int(minutes[1]) if minutes else 0)


def line_waits(rows):
    """{线路名: (标题行, 等待分钟或 None)}，只包含屏幕上出现的普通线路。

    等待时间文字归给竖向最近的标题，且不能离开该卡片太远，会员专属线路的「无需排队」不会串到普通线路上。
    """
    anchors = {}
    for row in rows:
        for name in (*LINE_TITLES, MEMBER_LINE):
            if name in row.text:
                anchors[name] = row
    waits = {}
    for row in rows:
        if "无需排队" not in row.text and "预计" not in row.text:
            continue
        nearest = min(anchors.items(), key=lambda item: abs(_center_y(item[1]) - _center_y(row)), default=None)
        if nearest is None or nearest[0] not in LINE_TITLES:
            continue
        name, title = nearest
        reach = max(title.bottom - title.top, 20) * 3
        if abs(_center_y(title) - _center_y(row)) > reach:
            continue
        minutes = parse_wait_minutes(row.text)
        if minutes is not None and (name not in waits or minutes < waits[name]):
            waits[name] = minutes
    return {name: (anchors[name], waits.get(name)) for name in LINE_TITLES if name in anchors}


def choose_line(waits):
    """waits: {线路名: 分钟或 None}。选等待最短的普通线路；并列时按 一、三、二。读不出时间的线路不参与。"""
    known = [(minutes, _TIE_ORDER[name], name) for name, minutes in waits.items()
             if name in _TIE_ORDER and minutes is not None]
    return min(known)[2] if known else None


def is_game_row(text):
    """「我的游戏」列表里的星穹铁道那一行；先锋服、版本预约等行不算。

    窄屏下标题会被截成「崩坏：星穹铁···」，看不到「官服」；小字号下「穹」常被认错。
    """
    if any(word in text for word in ("先锋", "预约", "版本")):
        return False
    return re.search(r"崩坏.{0,2}星.铁", text) is not None


def is_my_game_page(text):
    return "全部游戏" in text and "即玩" in text


def find_game_play_button(rows):
    """列表里星穹铁道那一行右侧的「云玩」按钮；标题里带「官服」的行优先。"""
    titles = sorted((row for row in rows if is_game_row(row.text)), key=lambda row: "官服" not in row.text)
    for title in titles:
        reach = max(title.bottom - title.top, 20) * 3
        buttons = [row for row in rows
                   if re.fullmatch(r".{0,2}云玩", row.text) and abs(_center_y(row) - _center_y(title)) <= reach]
        if buttons:
            return min(buttons, key=lambda row: abs(_center_y(row) - _center_y(title)))
    return None


def find_me_tab(rows):
    """首页底部导航的「我」：要和「找游戏」在同一行，避免点到别处的单个「我」字。"""
    nav = next((row for row in rows if row.text == "找游戏"), None)
    if nav is None:
        return None
    reach = max(nav.bottom - nav.top, 20)
    return next((row for row in rows if row.text == "我" and abs(_center_y(row) - _center_y(nav)) <= reach), None)


def find_my_games_card(rows):
    """「我」页面上的「我的游戏」卡片。两行排版时 OCR 会分成「我的」和「游戏」。"""
    if not any("我的钱包" in row.text or "我的礼包" in row.text for row in rows):
        return None
    for row in rows:
        if row.text == "我的游戏":
            return row
        if row.text == "我的" and any(
                other.text == "游戏" and 0 <= _center_y(other) - _center_y(row) <= (row.bottom - row.top) * 2
                and other.left < row.right and other.right > row.left for other in rows):
            return row
    return None


def clipped_enter_point(rows, content_right):
    """排队相关弹窗比竖屏窗口宽时，右侧的绿色确认按钮只露出左边一小条、读不到字。

    它和左边的「放弃」在同一行，返回该行最右侧露出部分的坐标；没有「放弃」时返回 None。
    """
    give_up = next((row for row in rows if row.text == "放弃"), None)
    if give_up is None:
        return None
    return content_right - 16, _center_y(give_up)


def needs_login(rows):
    """是否停在登录或安全验证界面。

    加载页和选线路面板固定带一句提示「因游戏自身安全机制……请大家保存好游戏账号密码」，不能当成登录页。
    """
    words = ("账号密码", "短信验证码", "安全验证", "手机号登录")
    return any(word in row.text for row in rows if "安全机制" not in row.text and "保存好" not in row.text
               for word in words)


def find_restart_confirm(rows):
    """游戏内热更新完成的提示「更新成功，游戏即将重启」上的确认按钮；其他确认框一律不点。"""
    if not any("即将重启" in row.text for row in rows):
        return None
    return next((row for row in rows if row.text in ("确认", "确定")), None)


def find_enter_prompt(rows, screen_height):
    """标题画面底部的「点击进入」。云游戏里界面比模板小（实测约 0.8 倍），图片匹配认不出，改用文字。"""
    return next((row for row in rows
                 if row.text == "点击进入" and _center_y(row) > screen_height * 0.75), None)


def queue_summary(joined_text):
    """从排队面板拼接后的文字里取「预计 N 分钟，第 M 位」；都读不到返回 None。"""
    text = re.sub(r"\s+", "", joined_text or "")
    parts = []
    if wait := re.search(r"预计(?:(\d+)小时)?(\d+)分钟", text):
        parts.append(wait[0])
    if place := re.search(r"第(\d+)位", text):
        parts.append(place[0])
    return "，".join(parts) or None


_KEYWORDS = ("我的即玩", "全部游戏", "云游戏", "请选择队列", "普通线路", "排队成功", "排队中", "取消排队",
             "最小化排队", "云玩", "找游戏")


def to_frame_point(x, y, frame_height):
    """把顺时针转正后画面里的坐标换回原画面坐标。输入注入用的是原画面（横屏虚拟屏）坐标。"""
    return y, frame_height - x


def looks_sideways(rows):
    """游戏盒是竖屏应用：虚拟屏转向后画面是横躺的，长一点的文字框会变成竖条；也可能一个字都读不出。"""
    words = [row for row in rows if len(row.text) >= 3]
    if not words:
        return True
    tall = sum((row.bottom - row.top) > (row.right - row.left) for row in words)
    return tall * 2 > len(words)


def has_box_text(rows):
    return any(word in row.text for row in rows for word in _KEYWORDS)
