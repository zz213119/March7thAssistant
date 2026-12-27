import numpy as np

from module.game import adb_cloud_4399_layout as layout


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
