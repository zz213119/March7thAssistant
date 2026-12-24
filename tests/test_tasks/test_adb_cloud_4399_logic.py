from collections import namedtuple

from module.game import adb_cloud_4399_logic as logic

Row = namedtuple("Row", "text left top right bottom")


def row(text, x, y, w=200, h=50):
    return Row(text, x, y - h / 2, x + w, y + h / 2)


def picker(one="无需排队", two="预计排队55分钟", three="预计排队21分钟"):
    # 取自 4399 游戏盒「请选择队列」界面，纵坐标沿用截图
    return [
        row("请选择队列", 50, 1180),
        row("普通线路二", 100, 1466), row(two, 450, 1440), row("开通会员省54分钟", 450, 1497),
        row("因游戏自身安全机制，可能不定期需要重登账号", 100, 1610, w=900),
        row("普通线路三", 100, 1846), row(three, 450, 1820), row("开通会员省21分钟", 450, 1877),
        row("普通线路一", 100, 2053), row(one, 450, 2053),
        row("会员专属线路", 100, 2260), row("无需排队", 450, 2260),
    ]


def test_parse_wait_minutes():
    assert logic.parse_wait_minutes("无需排队") == 0
    assert logic.parse_wait_minutes("预计排队55分钟") == 55
    assert logic.parse_wait_minutes("预计排队1小时5分钟") == 65
    # 广告里的时间不算
    assert logic.parse_wait_minutes("预计排队55分钟开通会员省1小时54分钟") == 55
    assert logic.parse_wait_minutes("开通会员省54分钟") is None
    assert logic.parse_wait_minutes("") is None


def test_picker_prefers_no_queue_and_ignores_member_line():
    waits = logic.line_waits(picker())
    assert {name: minutes for name, (_, minutes) in waits.items()} == {
        "普通线路一": 0, "普通线路二": 55, "普通线路三": 21}
    assert logic.choose_line({n: m for n, (_, m) in waits.items()}) == "普通线路一"


def test_picker_picks_shortest_when_all_queue():
    waits = logic.line_waits(picker(one="预计排队30分钟"))
    assert logic.choose_line({n: m for n, (_, m) in waits.items()}) == "普通线路三"


def test_member_line_no_queue_is_not_credited_to_normal_lines():
    # 去掉线路一自己的「无需排队」，只剩会员专属线路那一条
    rows = [r for r in picker() if not (r.text == "无需排队" and r.top < 2200)]
    waits = logic.line_waits(rows)
    assert waits["普通线路一"][1] is None
    assert logic.choose_line({n: m for n, (_, m) in waits.items()}) == "普通线路三"


def test_tie_goes_to_line_one_then_three_then_two():
    assert logic.choose_line({"普通线路一": 10, "普通线路二": 10, "普通线路三": 10}) == "普通线路一"
    assert logic.choose_line({"普通线路二": 10, "普通线路三": 10}) == "普通线路三"
    assert logic.choose_line({"普通线路一": None, "普通线路二": None}) is None


def test_find_game_play_button_uses_the_star_rail_official_row():
    rows = [
        row("崩坏：星穹铁道(官服)", 280, 1300, w=600), row("云玩", 950, 1318),
        row("鸣潮(官服)-「绯雪」复刻", 280, 980, w=600), row("云玩", 950, 995),
        row("崩坏：星穹铁道-先锋服", 280, 1700, w=600), row("云玩", 950, 1715),
    ]
    button = logic.find_game_play_button(rows)
    assert button is not None and abs((button.top + button.bottom) / 2 - 1318) < 1
    assert logic.find_game_play_button([row("崩坏：星穹铁道-先锋服", 280, 1700, w=600)]) is None


def test_page_and_queue_text():
    assert logic.is_my_game_page("我的游戏\n全部游戏\n即玩\n云游戏")
    assert not logic.is_my_game_page("首页\n找游戏")
    assert logic.queue_summary("排队中\n预计 24 分钟\n第399位") == "预计24分钟，第399位"
    assert logic.queue_summary("加载中") is None


def test_sideways_frames_are_detected():
    # 横躺画面里的文字框是竖条（取自实机截图的版面）
    sideways = [Row("我的即玩", 935, 605, 955, 675), Row("PC游戏", 935, 115, 955, 172)]
    upright = [row("我的即玩", 45, 940, w=90, h=22), row("PC游戏", 500, 940, w=60, h=22)]
    assert logic.looks_sideways(sideways)
    assert logic.looks_sideways([])
    assert not logic.looks_sideways(upright)
    assert logic.has_box_text(upright)
    assert not logic.has_box_text([row("开始游戏", 0, 0)])


def test_turned_point_maps_back_into_the_landscape_frame():
    # 实机反馈：「我的即玩」在 1280x720 原画面的 (945, 640)，转正后在 (80, 945)
    assert logic.to_frame_point(80, 945, 720) == (945, 640)


def test_path_through_me_tab_to_my_games():
    nav = [row("首页", 450, 690, w=30, h=16), row("找游戏", 520, 690, w=40, h=16), row("我", 800, 690, w=14, h=16)]
    assert logic.find_me_tab(nav).text == "我"
    assert logic.find_me_tab([row("我", 640, 200, w=14, h=16)]) is None
    assert logic.find_my_games_card(nav) is None  # 首页右上角的「我的游戏」不在这里处理
    me = [row("我的", 470, 290, w=40, h=18), row("游戏", 470, 310, w=40, h=18), row("我的钱包", 465, 380, w=60, h=18)]
    assert logic.find_my_games_card(me).text == "我的"
    assert logic.is_game_row("崩坏：星弯铁道(官服)")


def test_truncated_title_in_the_narrow_list():
    # 实机 OCR：标题被截断，看不到「官服」
    rows = [
        row("鸣潮(官服)-「...", 520, 200, w=110, h=18), row("←云玩", 660, 205, w=50, h=18),
        row("崩坏：星穹铁···", 520, 328, w=120, h=18), row("←云玩", 660, 332, w=50, h=18),
    ]
    button = logic.find_game_play_button(rows)
    assert button is not None and abs((button.top + button.bottom) / 2 - 332) < 1
    assert not logic.is_game_row("崩坏：星穹铁道-先锋服")


def test_enter_button_cut_off_by_the_narrow_window():
    # 实机：窗口占 438..843，「立即进入」只露出一小条，读到的只有「放弃」
    rows = [row("排队成功，可进", 700, 580, w=110, h=18), row("放弃", 625, 656, w=30, h=18)]
    assert logic.clipped_enter_point(rows, 843) == (827, 656)
    assert logic.clipped_enter_point(rows[:1], 843) is None


def test_loading_notice_is_not_a_login_page():
    # 实机加载页：任务在这里被误判为需要登录
    notice = row("因游戏自身安全机制，可能不定期需要重登账号，请大家保存好游戏账号密码！", 300, 400, w=600, h=18)
    assert not logic.needs_login([notice, row("加载中7%", 60, 520, w=80, h=18)])
    assert logic.needs_login([row("账号密码登录", 500, 300, w=100, h=18)])


def test_confirm_only_the_update_restart_dialog():
    button = row("确认", 620, 500, w=40, h=20)
    assert logic.find_restart_confirm([row("更新成功，游戏即将重启", 540, 420, w=200, h=20), button]) is button
    assert logic.find_restart_confirm([row("是否购买？", 540, 420, w=100, h=20), button]) is None


def test_enter_prompt_only_near_the_bottom():
    bottom = row("点击进入", 605, 660, w=70, h=18)
    assert logic.find_enter_prompt([bottom], 720) is bottom
    assert logic.find_enter_prompt([row("点击进入", 605, 200, w=70, h=18)], 720) is None
