"""4399 云玩的画面换算。

云端按手机屏幕比例（20:9，即高 720 时宽 1600）渲染，塞进 1280x720 虚拟屏后被横向压成 0.8 倍。
这里先拉回 1600x720，再拼成脚本认识的 16:9 画面；点击坐标按同样的规则换回虚拟屏。

三种拼法：
- edges：图标贴着屏幕两侧的界面（主界面、手机菜单、邮件、副本详情、战斗、勋礼），左半 640 + 右半 640，裁掉中间；
- team：编队界面右下角按钮更宽，左 400 + 右 880；
- center：内容居中的弹窗和面板（指南、委托、结算、标题画面等），裁中间 1280，顶部栏仍取两侧。
"""
import cv2
import numpy as np

WIDTH, HEIGHT = 1280, 720
WIDE = 1600
_HALF = WIDTH // 2
_CUT = WIDE - WIDTH  # 320
_TOP_BAR = 70
EDGES, TEAM, CENTER = "edges", "team", "center"
_SEAMS = {EDGES: _HALF, TEAM: 400}  # 拼接缝左侧保留的宽度

# (模板, 在 1600x720 画面里的搜索区域 [左, 上, 右, 下], 拼法)；都没命中时按 center
_IMAGES = "assets/touch_720/images/"
_SIGNATURES = (
    (_IMAGES + "screen/main.png", (0, 30, 100, 110), EDGES),
    (_IMAGES + "screen/menu.png", (1390, 50, 1510, 160), EDGES),
    (_IMAGES + "4399/mail.png", (40, 615, 270, 700), EDGES),
    (_IMAGES + "4399/instance_detail.png", (975, 250, 1180, 500), EDGES),
    (_IMAGES + "4399/team_page.png", (130, 630, 260, 690), TEAM),
    (_IMAGES + "4399/pause.png", (1505, 10, 1600, 75), EDGES),
    (_IMAGES + "power/pause.png", (1505, 10, 1600, 75), EDGES),
    (_IMAGES + "4399/pass_header.png", (1370, 100, 1500, 155), EDGES),
)
_templates = {}


def is_stream_frame(image):
    """串流画面铺满整屏；游戏盒的竖屏大厅两侧是黑边。"""
    columns = np.flatnonzero((image[::4, :, :3] > 24).any(axis=(0, 2)))
    return len(columns) > 0 and columns[-1] - columns[0] + 1 >= image.shape[1] * 0.9


def _template(path):
    if path not in _templates:
        data = cv2.imread(path)
        _templates[path] = None if data is None else cv2.cvtColor(data, cv2.COLOR_BGR2RGB)
    return _templates[path]


def _detect_mode(wide):
    for path, (left, top, right, bottom), mode in _SIGNATURES:
        template = _template(path)
        if template is None:
            continue
        region = wide[top:bottom, left:right]
        if cv2.matchTemplate(region, template, cv2.TM_CCOEFF_NORMED).max() >= 0.8:
            return mode
    return CENTER


def convert(image):
    """image 是 1280x720 的 RGB 数组。返回 (换算后的画面, 模式)；不需要换算时模式为 None。"""
    if not is_stream_frame(image):
        return image, None
    wide = cv2.resize(image, (WIDE, HEIGHT), interpolation=cv2.INTER_CUBIC)
    mode = _detect_mode(wide)
    if mode in _SEAMS:
        seam = _SEAMS[mode]
        return np.hstack((wide[:, :seam], wide[:, seam + _CUT:])), mode
    output = wide[:, _CUT // 2:_CUT // 2 + WIDTH].copy()
    output[:_TOP_BAR, :_HALF] = wide[:_TOP_BAR, :_HALF]
    output[:_TOP_BAR, _HALF:] = wide[:_TOP_BAR, _HALF + _CUT:]
    return output, mode


def to_device(x, y, mode):
    """把换算后画面里的坐标换回虚拟屏坐标。"""
    if mode is None:
        return x, y
    if mode in _SEAMS or y < _TOP_BAR:
        wide_x = x if x < _SEAMS.get(mode, _HALF) else x + _CUT
    else:
        wide_x = x + _CUT // 2
    return wide_x * WIDTH / WIDE, y
