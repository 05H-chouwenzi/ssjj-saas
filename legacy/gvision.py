# -*- coding: utf-8 -*-
"""
gvision.py —— 《生死狙击》界面的局部识别（模板匹配 + 自动定位）

设计要点：
  * 不使用视觉大模型、不使用 OpenCV；只用 Pillow + numpy，CPU 占用极低。
  * 所有坐标基于"参考分辨率" REF_W x REF_H（= 用户截图尺寸 1920x1077）。
    运行时把实际截图缩放到该尺寸后再识别，因此与实际屏幕分辨率无关。
  * 关键1：先做【局部照明归一化】(减去局部均值)，消除行背景色(土黄/亮黄/灰蓝)差异，
    只留文字/图标的形状信息，再做归一化互相关(NCC)匹配 —— 跨背景也能匹配。
  * 关键2：【自动定位】房间面板的水平位置会变（对局失败回大厅等少见情况下会偏移），
    所以运行时先用「人数」表头模板搜索出人数列的实际 x，其余各列按相对偏移推算。
"""
import os

import numpy as np
from PIL import Image

HERE = os.path.dirname(os.path.abspath(__file__))
TPL_DIR = os.path.join(HERE, "templates")

# ---------------- 参考坐标系 ----------------
REF_W, REF_H = 1920, 1077

# 当前截图经 to_ref 处理时，为保持比例而填充的黑边偏移 (pad_x, pad_y)。
# 行/列坐标需补偿此偏移（仅纵向会影响行 y；横向 pad_x 一般=0）。
_PAD = (0, 0)

# 房间列表面板（基于参考坐标）
PANEL_X0, PANEL_X1 = 898, 1195
ROW0_Y = 319          # 第 1 行数据中心的 y（自动检测得出）
ROW_H = 20.1          # 行高（自动检测得出；实测另一布局 ~23，故有 detect_row_grid 动态检测）
MAX_ROWS = 10         # 面板最多可见行数

# 基准列位置（取自 samples/lobby.jpg）
BASE_COUNT_X = 1111   # 「人数」列中心 x（基准）

# 各列相对「人数」列的 x 偏移（2026-09-12 晚按实机截图 0912-165411 重标）
COL_OFFSET = {
    "id": 1123 - 1290,        # -167
    "lock": 1141 - 1290,      # -149（锁图标中心）
    "map": 1230 - 1290,
    "difficulty": 1240 - 1290,  # -50
    "count": 0,
    "status": 1353 - 1290,    # +63
}

# 锁检测区域（旧方法：ID 数字右侧亮度的标准差；v2 改用 lock_icon 模板匹配）
LOCK_OFF_X0 = 953 - BASE_COUNT_X
LOCK_OFF_X1 = 975 - BASE_COUNT_X
LOCK_HALF_H = 9
LOCK_STD_THR = 28.0   # 亮度标准差阈值：超过视为有锁（锁图标纹理复杂）

THR_TEXT = 0.40       # 文字类模板匹配阈值
THR_V2 = 0.45         # v2 最近邻分类的最低可信分

# v2 模板集（2026-09-12 从实机截图重裁；判定=最近邻分类，抗字体渲染变化）
DIFF_TPLS = ["d_nightmare", "d_speed", "d_expert", "d_common"]
CNT_TPLS = ["n_%d" % n for n in range(1, 7)]
# 最近邻必须同时超过阈值并明显领先其他类别；缺少任何类别时不能排除误分类。
CLASS_MARGIN = 0.08
LOCK_CX_OFF = -149    # 锁图标中心相对人数列的偏移

# 「人数」表头模板在基准图中的位置（make_templates.py 裁的是 1078..1152）
HDR_X0 = 1078

_tpl_cache = {}


# ---------------- 基础图像工具 ----------------
def box_blur(a, k):
    """均值滤波（积分图实现，向量化、快）。"""
    h, w = a.shape
    ii = np.cumsum(np.cumsum(a, axis=0), axis=1)
    ii = np.pad(ii, ((1, 0), (1, 0)), mode="constant")
    r = k // 2
    ys = np.arange(h)
    xs = np.arange(w)
    y0 = np.clip(ys - r, 0, h)
    y1 = np.clip(ys + r + 1, 0, h)
    x0 = np.clip(xs - r, 0, w)
    x1 = np.clip(xs + r + 1, 0, w)
    Y0, X0 = np.meshgrid(y0, x0, indexing="ij")
    Y1, X1 = np.meshgrid(y1, x1, indexing="ij")
    s = ii[Y1, X1] - ii[Y0, X1] - ii[Y1, X0] + ii[Y0, X0]
    cnt = ((Y1 - Y0) * (X1 - X0)).astype(np.float32)
    return s / cnt


def local_norm(a, k=11):
    """局部照明归一化：减去局部均值并除以标准差，消除背景亮度/色差影响。"""
    m = box_blur(a, k)
    d = a - m
    s = float(d.std())
    if s < 1e-6:
        return d
    return d / s


def to_ref(img):
    """把截图保持比例缩放到参考分辨率（居中填充黑边，避免拉伸变形导致模板失配）。"""
    global _PAD
    if img.size == (REF_W, REF_H):
        _PAD = (0, 0)
        return img
    iw, ih = img.size
    scale = min(REF_W / iw, REF_H / ih)
    nw, nh = int(round(iw * scale)), int(round(ih * scale))
    im = img.resize((nw, nh), Image.LANCZOS)
    px = (REF_W - nw) // 2
    py = (REF_H - nh) // 2
    _PAD = (px, py)
    canvas = Image.new("RGB", (REF_W, REF_H), (0, 0, 0))
    canvas.paste(im, (px, py))
    return canvas


def gray_of(img):
    if isinstance(img, np.ndarray):
        return img.astype(np.float32)
    return np.asarray(img.convert("L"), dtype=np.float32)


def prep_full(gray):
    return local_norm(gray)


# ---------------- 模板 ----------------
def load_tpl(name):
    if name not in _tpl_cache:
        path = os.path.join(TPL_DIR, name + ".png")
        im = Image.open(path).convert("L")
        arr = np.asarray(im, dtype=np.float32)
        _tpl_cache[name] = local_norm(arr, k=9)
    return _tpl_cache[name]


def _ncc(a, b):
    a = a - a.mean()
    b = b - b.mean()
    da = float(np.sqrt(np.sum(a * a)))
    db = float(np.sqrt(np.sum(b * b)))
    if da < 1e-6 or db < 1e-6:
        return -1.0
    return float(np.sum(a * b) / (da * db))


def match_score(prepped, tpl_name, cx, cy, search=22):
    """在 (cx,cy) 附近 ±search 内搜索模板，返回最高 NCC。"""
    tpl = load_tpl(tpl_name)
    th, tw = tpl.shape
    h, w = prepped.shape
    best = -1.0
    for dy in range(-search, search + 1):
        for dx in range(-search, search + 1):
            x0 = int(round(cx + dx - tw / 2.0))
            y0 = int(round(cy + dy - th / 2.0))
            if x0 < 0 or y0 < 0 or x0 + tw > w or y0 + th > h:
                continue
            s = _ncc(prepped[y0:y0 + th, x0:x0 + tw], tpl)
            if s > best:
                best = s
    return best


def _max_of(names, prepped, cx, cy, search=22):
    return max(match_score(prepped, n, cx, cy, search=search) for n in names)


# ---------------- 自动定位 ----------------
def locate_count_col(prepped, x_range=(880, 1730), y_range=None, scales=None):
    """多尺度搜索「人数」表头，返回 (count_col_x, score, scale)；失败返回 None。

    房间面板位置会变，运行时先调用本函数校准，再据此推算各列 x。
    优先使用 v2 表头模板 hdr_count2（模板中心即人数列中心，换算与基准解耦）；
    无 v2 模板时回退旧 hdr_count + HDR_X0 换算。
    """
    if y_range is None:
        y_range = (272 + _PAD[1], 336 + _PAD[1])
    path2 = os.path.join(TPL_DIR, "hdr_count2.png")
    use_v2 = os.path.exists(path2)
    path = path2 if use_v2 else os.path.join(TPL_DIR, "hdr_count.png")
    if not os.path.exists(path):
        return None
    tpl = Image.open(path).convert("L")
    scales = scales or [0.90, 0.93, 0.96, 0.98, 1.00, 1.02, 1.04, 1.07, 1.10]
    h, w = prepped.shape
    best = None
    for sc in scales:
        tw, th = int(round(tpl.width * sc)), int(round(tpl.height * sc))
        if tw < 8 or th < 6:
            continue
        t = tpl.resize((tw, th), Image.LANCZOS)
        ta = local_norm(np.asarray(t, dtype=np.float32), 9)
        for y in range(y_range[0], y_range[1], 2):
            for x in range(x_range[0], x_range[1], 2):
                if y + th > h or x + tw > w:
                    continue
                s = _ncc(prepped[y:y + th, x:x + tw], ta)
                if best is None or s > best[0]:
                    best = (s, x, y, sc)
    if best is None or best[0] < 0.5:
        return None
    score, x, y, sc = best
    if use_v2:
        tw = int(round(tpl.width * sc))
        count_x = x + tw / 2.0 - 1.0     # 模板中心即人数列中心（裁剪时对准，-1 修正）
    else:
        count_x = x + (BASE_COUNT_X - HDR_X0) * sc
    return (count_x, round(float(score), 3), sc)


# ---------------- 行判定 ----------------
def detect_row_grid(prepped, count_x, scale=1.0, rows=10,
                    h_range=(19.0, 26.0), r0_span=8):
    """自动检测行格 (row0_y, row_h)：网格搜索使各行「刚开始」状态模板分数之和最大。

    背景：面板行高随游戏 UI 布局变化（实测出现过 20.1 与 ~23 两种），
    固定行高会导致越往后行越错位、人数/难度全部误判。
    每行状态列必有「刚开始」字样（跨背景 NCC 已验证），对齐时分数高、
    错位时骤降 —— 以 10 行总分为目标函数，粗(步长0.5/2)+细(0.125/0.5)两轮搜索。
    坐标体系与 ROW0_Y 相同（不含 _PAD，judge_row 内部会加）。
    失败返回 (None, None)，调用方回退 ROW0_Y/ROW_H。
    """
    st_x = count_x + COL_OFFSET["status"] * scale
    st_tpls = [t for t in ("status2", "status2_g", "status_y")
               if os.path.exists(os.path.join(TPL_DIR, t + ".png"))]
    if not st_tpls:
        return None, None

    def _total(r0, rh, n):
        s = 0.0
        for i in range(n):
            y = r0 + i * rh + _PAD[1]
            s += _max_of(st_tpls, prepped, st_x, y, search=2)
        return s / n

    best = None
    # 粗搜
    for rh in np.arange(h_range[0], h_range[1] + 0.01, 0.5):
        for r0 in np.arange(ROW0_Y - r0_span, ROW0_Y + r0_span + 0.01, 2.0):
            t = _total(r0, rh, rows)
            if best is None or t > best[0]:
                best = (t, r0, rh)
    # 细搜
    _, r0b, rhb = best
    for rh in np.arange(rhb - 0.5, rhb + 0.51, 0.125):
        for r0 in np.arange(r0b - 2.0, r0b + 2.01, 0.5):
            t = _total(r0, rh, rows)
            if t > best[0]:
                best = (t, r0, rh)
    if best is None or best[0] < 0.45:
        return None, None
    return float(best[1]), float(best[2])


def lock_std(rgb, row_y, count_x=None, scale=1.0):
    """ID 数字右侧区域的亮度标准差。有锁（锁图标纹理复杂）时显著偏高。"""
    cx = count_x if count_x is not None else BASE_COUNT_X
    sc = scale if scale else 1.0
    x0 = int(round(cx + LOCK_OFF_X0 * sc))
    x1 = int(round(cx + LOCK_OFF_X1 * sc))
    y0 = int(round(row_y - LOCK_HALF_H))
    y1 = int(round(row_y + LOCK_HALF_H))
    reg = rgb[y0:y1, x0:x1].astype(np.float32)
    r, g, b = reg[:, :, 0], reg[:, :, 1], reg[:, :, 2]
    lum = 0.299 * r + 0.587 * g + 0.114 * b
    return float(lum.std())


def _template_exists(name):
    return os.path.isfile(os.path.join(TPL_DIR, name + ".png"))


def _classify_templates(prepped, names, cx, cy, search=5):
    """仅在类别模板完整且最高分有足够优势时返回类别。"""
    if not all(_template_exists(name) for name in names):
        return None, {}
    try:
        scores = {name: match_score(prepped, name, cx, cy, search=search)
                  for name in names}
    except (OSError, ValueError):
        return None, {}
    if not all(np.isfinite(score) for score in scores.values()):
        return None, scores
    ranked = sorted(scores, key=scores.get, reverse=True)
    if scores[ranked[0]] < THR_V2 or scores[ranked[0]] - scores[ranked[1]] < CLASS_MARGIN:
        return None, scores
    return ranked[0], scores


def _recognize_count(prepped, cx, y):
    """未能可靠验证分母时保持未知，即使 n_1..n_6 模板齐全也不分类。

    实际列表还出现 1/3 和 1/12；只在六个人数模板间选最近邻，
    无法证明分母是 6。需先有验证过的分母识别和充分的反例。
    """
    return None, {}


def _recognize_expert_level(rgb, prepped, row_y, count_x, scale):
    """尚无可验证的专家编号位置和模板，不能从“专家”二字推测编号。"""
    return None


def _recognize_lock(prepped, cx, y):
    """锁模板只提供有锁的正向证据，未命中并不能证明无锁。"""
    names = [n for n in ("lock_icon", "lock_icon2") if _template_exists(n)]
    if not names:
        return None, None
    try:
        score = _max_of(names, prepped, cx, y, search=5)
    except (OSError, ValueError):
        return None, None
    if not np.isfinite(score):
        return None, None
    return (True if score >= 0.55 else None), score


def _recognize_starting(prepped, cx, y):
    names = [n for n in ("status2", "status2_g") if _template_exists(n)]
    if not names:
        return None, None
    try:
        score = _max_of(names, prepped, cx, y, search=6)
    except (OSError, ValueError):
        return None, None
    if not np.isfinite(score):
        return None, None
    return (True if score >= THR_V2 else None), score


def _eligible_room(difficulty, expert_level, count, has_lock, starting):
    # 身份检查避免 False 被当成数字 0，以及未知状态被当成无锁。
    return (difficulty == "expert" and type(expert_level) is int
            and expert_level in (4, 6, 7) and type(count) is int
            and count in (3, 4, 5) and has_lock is False
            and starting is True)


def judge_row(rgb, prepped, row_idx, count_x=None, scale=1.0, row0_y=None, row_h=None):
    """识别单个可见行；任何无法可靠识别的关键字段均保持未知。"""
    cx = count_x if count_x is not None else BASE_COUNT_X
    sc = scale if scale else 1.0
    r0 = row0_y if row0_y is not None else ROW0_Y
    rh = row_h if row_h is not None else ROW_H
    y = r0 + (row_idx - 1) * rh + _PAD[1]
    dx = cx + COL_OFFSET["difficulty"] * sc
    sx = cx + COL_OFFSET["status"] * sc

    best_d, d_scores = _classify_templates(prepped, DIFF_TPLS, dx, y)
    difficulty = {"d_nightmare": "nightmare", "d_speed": "speed",
                  "d_expert": "expert", "d_common": "common"}.get(best_d, "unknown")
    best_n, n_scores = _recognize_count(prepped, cx, y)
    count = int(best_n[2:]) if best_n is not None else None
    expert_level = _recognize_expert_level(rgb, prepped, y, cx, sc)
    has_lock, lock_score = _recognize_lock(prepped, cx + LOCK_CX_OFF * sc, y)
    starting, status_score = _recognize_starting(prepped, sx, y)

    # 保留现有调用方打印用的分数字段，缺失时用 -1 表示没有有效分数。
    def score(scores, name):
        return round(float(scores.get(name, -1.0)), 3)

    return {
        "row": row_idx, "y": y,
        "scores": {
            "lock": round(lock_score, 3) if lock_score is not None else -1.0,
            "nightmare": score(d_scores, "d_nightmare"),
            "hard": max(score(d_scores, "d_speed"), score(d_scores, "d_common")),
            "count1": score(n_scores, "n_1"), "count6": score(n_scores, "n_6"),
            "status": round(status_score, 3) if status_score is not None else -1.0,
            "diff_best": best_d, "count_best": best_n,
        },
        "has_lock": has_lock, "difficulty": difficulty,
        "expert_level": expert_level, "count": count, "starting": starting,
        # 未定位人数表头时，基准坐标不能证明当前确实是房间列表。
        "ok": count_x is not None and _eligible_room(
            difficulty, expert_level, count, has_lock, starting),
    }


def scan_rooms(rgb, prepped, rows=None, count_x=None, scale=1.0, row0_y=None, row_h=None):
    """扫描当前可见行，合格行按人数降序排列，同人数保持原行顺序。

    现有大厅调用方直接选扫描结果中的第一个合格行，因此排序也在此处执行。
    """
    rows = MAX_ROWS if rows is None else max(0, min(rows, MAX_ROWS))
    result = [judge_row(rgb, prepped, i, count_x, scale, row0_y, row_h)
              for i in range(1, rows + 1)]
    return sorted(result, key=lambda r: (not r["ok"], -r["count"] if r["ok"] else 0))


def pick_room(rgb, prepped, rows=None, count_x=None, scale=1.0, row0_y=None, row_h=None):
    """返回当前可见合格房间中人数最多的一行，同人数取最靠前行。"""
    rooms = scan_rooms(rgb, prepped, rows=rows, count_x=count_x, scale=scale,
                       row0_y=row0_y, row_h=row_h)
    return next((room for room in rooms if room["ok"]), None)


def click_x(count_x=None, scale=1.0):
    """点击整行时使用的 x（取地图列附近，避开锁和数字）。"""
    cx = count_x if count_x is not None else BASE_COUNT_X
    sc = scale if scale else 1.0
    return int(round(cx + COL_OFFSET["map"] * sc))


if __name__ == "__main__":
    import sys
    path = sys.argv[1] if len(sys.argv) > 1 else os.path.join(HERE, "samples", "lobby.jpg")
    im = to_ref(Image.open(path).convert("RGB"))
    rgb = np.asarray(im, dtype=np.float32)
    prepped = prep_full(gray_of(im))
    loc = locate_count_col(prepped)
    print("自动定位:", loc)
    cxx = loc[0] if loc else None
    for r in scan_rooms(rgb, prepped, count_x=cxx):
        print(r)
