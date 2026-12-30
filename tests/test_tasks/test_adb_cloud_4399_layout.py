import importlib
from types import SimpleNamespace
from unittest.mock import Mock

import cv2
import numpy as np
from PIL import Image
import pytest

from module.game import adb_cloud_4399_layout as layout
from module.game.adb import AdbGameController, _pixel_crop
from tasks.touch import daily, power


def test_letterboxed_lobby_is_left_alone():
    image = np.zeros((720, 1280, 3), np.uint8)
    image[:, 438:843] = 200
    converted, mode = layout.convert(image)
    assert mode is None and converted is image


def test_stream_frame_keeps_size_and_maps_clicks_back():
    image = np.full((720, 1280, 3), 60, np.uint8)
    converted, mode = layout.convert(image)
    assert converted.shape == (720, 1280, 3) and mode == layout.CENTER
    assert layout.to_device(640, 500, layout.CENTER) == (640, 500)
    assert layout.to_device(1240, 40, layout.CENTER) == (1248, 40)  # 顶部栏的关闭按钮贴着右边
    assert layout.to_device(1237, 227, layout.EDGES) == (1245.6, 227)
    assert layout.to_device(10, 20, None) == (10, 20)


def test_team_screen_keeps_more_of_the_right_side():
    assert layout.to_device(300, 600, layout.TEAM) == (240, 600)
    assert layout.to_device(560, 640, layout.TEAM) == ((560 + 320) * 0.8, 640)  # 「支援」开关


def _stream(wide):
    # 先压扁并有损编码，再走实际的 4399 还原与裁剪。
    image = cv2.resize(wide, (1280, 720), interpolation=cv2.INTER_AREA)
    encoded = cv2.imencode(".jpg", image, [cv2.IMWRITE_JPEG_QUALITY, 65])[1]
    return cv2.imdecode(encoded, cv2.IMREAD_COLOR)


def _paste(wide, path, x, y, scale=1):
    template = cv2.cvtColor(cv2.imread(path), cv2.COLOR_BGR2RGB)
    if scale != 1:
        template = cv2.resize(template, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
    h, w = template.shape[:2]
    wide[y:y + h, x:x + w] = template
    return template


@pytest.mark.parametrize("page", ["calyx", "cavern"])
def test_detail_title_alone_restores_edges_and_keeps_the_name(page):
    wide = np.full((720, 1600, 3), 48, np.uint8)
    wide[78:102, 1010:1110] = 219  # 副本名在拼接后从 x=690 开始
    _paste(wide, f"assets/touch_720/images/4399/{page}.png", 1140, 78)
    controller = Mock(_layout_mode=None)
    frame = AdbGameController._adapt_cloud_frame(
        controller, Image.fromarray(_stream(wide)), _pixel_crop(power.CLOUD_INSTANCE_TITLE))
    left, top, right, bottom = layout.INSTANCE_TITLE_BOX
    assert frame.info[layout.MODE_KEY] == controller._layout_mode == layout.EDGES
    assert frame.size == (right - left, bottom - top)
    assert frame.getpixel((690 - left + 2, 90 - top))[0] > 200
    assert layout.to_device(1214, 577, controller._layout_mode) == ((1214 + 320) * 0.8, 577)


def test_4399_screen_recheck_reads_the_wide_title_and_requires_challenge(monkeypatch):
    module = importlib.import_module("module.screen.screen")
    screen = object.__new__(module.Screen)
    screen.__init__("assets/touch_720/screens.json", Mock())
    frame = Image.new("RGB", (1280, 720), "white")
    monkeypatch.setattr(module, "cfg", SimpleNamespace(control_backend="adb", ui_profile="touch_720"))
    monkeypatch.setattr(module.auto, "screenshot", frame)
    lines = [
        ([(20, 5), (60, 5), (60, 25), (20, 25)], ("回忆", 0.99)),
        ([(61, 5), (101, 5), (101, 25), (61, 25)], ("之蕾", 0.99)),
    ]
    recognize = Mock(side_effect=[[], lines, [], lines, [(None, ("挑战", 1.0))]])
    monkeypatch.setattr(module.ocr, "recognize_multi_lines", recognize)
    definition = screen.screen_map["calyx"]
    assert not screen._matches_text_fallback(definition)
    assert recognize.call_args.args[0].shape[:2] == (46, 431)
    frame.info[layout.MODE_KEY] = layout.EDGES
    assert not screen._matches_text_fallback(definition)
    assert recognize.call_args_list[1].args[0].shape[:2] == (45, 567)
    assert screen._matches_text_fallback(definition)


@pytest.mark.parametrize("background,x,y,mode", [
    ("mail", 50, 636, layout.EDGES),
    ("pass_header", 1395, 116, layout.EDGES),
    ("dispatch", 370, 125, layout.CENTER),
])
def test_reward_overrides_background_and_preserves_icon_across_top_bar(background, x, y, mode):
    wide = np.full((720, 1600, 3), 48, np.uint8)
    _paste(wide, f"assets/touch_720/images/4399/{background}.png", x, y)
    assert layout.convert(_stream(wide))[1] == mode
    icon = _paste(wide, daily.REWARD_POPUP, 768, 52)
    converted, mode = layout.convert(_stream(wide))
    assert mode == layout.REWARD
    left, top, width, height = _pixel_crop(daily.REWARD_POPUP_CROP)
    region = converted[top:top + height, left:left + width]
    assert cv2.matchTemplate(region, icon, cv2.TM_CCOEFF_NORMED).max() >= 0.84
    assert layout.to_device(640, 52, mode) == (640, 52)
    assert layout.to_device(640, 569, mode) == (640, 569)


def test_material_title_can_lose_first_character_but_not_the_left_list(monkeypatch):
    module = importlib.import_module("module.screen.screen")
    wide = np.full((720, 1600, 3), 48, np.uint8)
    wide[100:200, 130:160] = 212
    _paste(wide, "assets/touch_720/images/screen/material.png", 80, 34)
    wide[:70, :101] = 99
    frame = AdbGameController._adapt_cloud_frame(
        Mock(_layout_mode=None), Image.fromarray(_stream(wide)), (0, 0, 1280, 720))
    assert frame.info[layout.MODE_KEY] == layout.EDGES
    assert frame.getpixel((148, 140))[0] > 200
    assert layout.to_device(148, 662, layout.EDGES) == (118.4, 662)
    monkeypatch.setattr(module.auto, "screenshot", frame)
    screen = object.__new__(module.Screen)
    assert screen._matches_text_fallback({"name": "材料合成"})
    frame.info.clear()
    assert not screen._matches_text_fallback({"name": "材料合成"})


def test_hidden_synthesis_title_needs_both_controls_and_ignores_dimmed_background():
    wide = np.full((720, 1600, 3), 90, np.uint8)
    _paste(wide, "assets/images/share/synthesis/filter.png", 136, 650, 0.75)
    assert layout.convert(_stream(wide))[1] == layout.CENTER
    _paste(wide, "assets/images/zh_CN/synthesis/synthesis_button.png", 1150, 650, 0.8)
    assert layout.convert(_stream(wide))[1] == layout.EDGES
    assert layout.convert(_stream(wide // 2))[1] == layout.CENTER
