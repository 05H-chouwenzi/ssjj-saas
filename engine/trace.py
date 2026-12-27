"""Fixed, non-secret automation trace vocabulary shared by runtime and adapters."""
from dataclasses import dataclass
from core.model import Action, Screen

SCREEN_NAMES = {
    Screen.UNKNOWN: '未确认画面', Screen.CLOSED: '游戏未打开',
    Screen.FOCUS_REQUIRED: '游戏焦点提示', Screen.LOGIN: '游戏登录页',
    Screen.SERVER: '选服页', Screen.ACTIVITY: '活动弹窗', Screen.NAVIGATION: '模式导航',
    Screen.MAP: '地图选关', Screen.DIFFICULTY_MENU: '难度菜单', Screen.ROOMS: '房间列表',
    Screen.ENTRY_TRANSITION: '进入对局过渡页', Screen.LOADING: '加载页',
    Screen.BATTLE: '对局中', Screen.CONFIRM: '结算确认弹窗', Screen.EXIT: '结算退出页',
    Screen.DISCONNECTED: '掉线提示',
}
ACTION_NAMES = {
    Action.WAIT: '继续观察', Action.START_CLIENT: '打开游戏客户端',
    Action.RESTORE_FOCUS: '点击游戏继续提示', Action.LOGIN: '填写游戏登录表单',
    Action.SELECT_SERVER: '选择联通四区', Action.CLOSE_ACTIVITY: '关闭活动弹窗',
    Action.NAVIGATE: '进入冒险主线', Action.SELECT_PAGE: '切换地图页',
    Action.SELECT_LEVEL: '选择目标关卡', Action.SELECT_EXPERT: '展开难度菜单',
    Action.CHOOSE_EXPERT: '选择专家类别', Action.OPEN_ROOMS: '打开房间列表',
    Action.CLOSE_ROOMS: '关闭房间列表', Action.SCROLL_ROOMS: '滚动房间列表',
    Action.JOIN_ROOM: '双击进入合格房间', Action.CONFIRM: '点击结算确定',
    Action.EXIT: '点击结算退出', Action.RETURN_LOBBY: '点击返回游戏大厅',
    Action.RESTART_CLIENT: '重启已核实的游戏客户端', Action.COMPLETE: '完成任务',
}
DIAGNOSTICS = {
    'window_missing': '未找到安装目录对应的游戏或启动器窗口',
    'client_starting': '客户端进程存在但窗口尚未就绪，等待窗口出现',
    'client_closed': '确认客户端未运行',
    'focus_backoff': '上次置前失败，正在短暂退避',
    'focus_failed': '无法让游戏处于前台；请恢复窗口并检查权限',
    'window_covered': '游戏画面被遮挡(含本工具自己的窗口),请把遮挡的窗口移开或切到游戏',
    'focus_lost': '游戏失去焦点，无法读取画面',
    'window_moved': '游戏窗口位置或大小变了，本轮不操作',
    'capture_failed': '截图失败或窗口位置/焦点变化；本轮不操作',
    'unsupported_geometry': '窗口比例不在当前支持范围，未执行点击',
    'recognition_unknown': '截图成功，但页面公共字段未确认',
    'frame_read': '已取得游戏窗口图像（不保存画面）',
    'map_unknown': '地图关卡、难度或列表按钮未识别完整',
    'map_error': '地图识别组件报错（保留其他已确认结果）',
    'map_unsupported_geometry': '地图识别不支持当前窗口比例',
    'stage_ocr_error': '公共阶段文字识别组件出错',
    'stage_low_confidence': '公共阶段文字置信度不足',
    'stage_error': '公共阶段识别组件出错',
    'stage_unknown': '未匹配到加载、对局或结算特征',
    'stage_action_unavailable': '阶段已确认，但按钮位置尚未确认',
    'modal_uncertain': '可能存在荣耀确认弹窗，阻止点击底层退出',
    'stage_modal_uncertain': '荣耀弹窗文字不确定，暂停后续点击',
    'stage_unsupported_geometry': '公共阶段识别不支持此窗口尺寸',
    'login_unknown': '未确认游戏登录或模式导航控件',
    'login_error': '游戏登录或导航识别组件出错',
    'dispatch_unknown': '所有候选识别器都未确认当前页面',
    'dispatch_error': '界面分发错误，已撤销本轮坐标',
    'room_header_unknown': '房间列表的难度/人数/状态表头未完整确认',
}
# Never print arbitrary exception text, OCR strings, window titles or credentials.
BLOCK_REASONS = frozenset((
    '游戏或启动器状态无法确认', '重启触发状态未确认', '重启前状态已变化',
    '加载仍有进展，不重启', '无法确认并重启指定游戏客户端',
    '尚未确认游戏登录表单控件', '登录画面已变化', '登录输入框位置无法确认',
    '登录输入框无法确认', '游戏登录输入框未处于焦点窗口', '游戏登录按钮无法确认',
    '登录导航画面或目标控件未确认', '登录导航画面已变化', '该操作的画面尚未确认',
    '游戏画面已变化', '房间列表状态已变化', '尚未确认专家类别和剩余次数',
    '难度选择按钮尚未确认', '专家选项尚未确认', '房间条件已变化',
    '无需滚动房间列表', '目标不清楚、游戏未在前台或按钮被遮挡',
    '导航按钮尚未确认', '导航按钮被遮挡或游戏未在前台',
))


def blocked_reason(error):
    value = str(error)
    return value if value in BLOCK_REASONS else '目标或输入条件未获确认，本轮未发送操作'


@dataclass(frozen=True)
class ActionReceipt:
    """Input API returned; this is NOT proof that the game accepted the action."""
    kind: str
    point: object = None

    def summary(self):
        labels = {'click': '鼠标单击已发送', 'double_click': '鼠标双击已发送',
                  'scroll': '滚轮已发送', 'launch': '启动请求已发送',
                  'restart': '客户端重启请求已发送', 'login': '游戏登录输入已发送'}
        label = labels.get(self.kind, '动作请求已发送')
        if (self.kind in ('click', 'double_click', 'scroll') and isinstance(self.point, tuple)
                and len(self.point) == 2 and all(type(n) is int for n in self.point)):
            label += f'，屏幕坐标={self.point}'
        return label + '；等待下一帧确认结果'


def observation_summary(obs):
    parts = [SCREEN_NAMES.get(obs.screen, '未确认画面')]
    if obs.selected_level is not None:
        parts.append('识别关卡=' + obs.selected_level.name)
    if type(obs.attempts) is int:
        parts.append('挑战次数=' + str(obs.attempts))
    if obs.expert_selected is not None:
        parts.append('专家类别=' + ('是' if obs.expert_selected is True else '否'))
    if obs.screen is Screen.ROOMS:
        rooms = obs.rooms
        parts.append(f'可识别行={len(rooms)}，合格行={sum(room.eligible() for room in rooms)}')
        parts.append('未确认字段行=' + str(sum(
            room.difficulty is None or room.players is None or room.locked is None
            or room.just_started is None for room in rooms)))
    return ' | '.join(parts)


def action_confirmed(decision, before, current):
    action = decision.action
    if action is Action.SELECT_LEVEL:
        return current.selected_level == decision.target and current.screen is Screen.MAP
    if action is Action.SELECT_PAGE:
        return current.screen is Screen.MAP and (current.chapter, current.page) != (before.chapter, before.page)
    if action is Action.JOIN_ROOM:
        return current.screen in (Screen.ENTRY_TRANSITION, Screen.LOADING, Screen.BATTLE)
    if action is Action.OPEN_ROOMS:
        return current.screen is Screen.ROOMS and current.selected_level == before.selected_level
    if action is Action.CLOSE_ROOMS:
        return current.screen is Screen.MAP and current.selected_level == before.selected_level
    if action is Action.SELECT_EXPERT:
        return current.screen is Screen.DIFFICULTY_MENU
    if action is Action.CHOOSE_EXPERT:
        return current.screen is Screen.MAP and current.expert_selected is True
    if action is Action.CONFIRM:
        return current.screen is Screen.EXIT
    if action in (Action.EXIT, Action.RETURN_LOBBY):
        return current.screen in (Screen.LOADING, Screen.MAP)
    if action is Action.RESTORE_FOCUS:
        return current.screen not in (Screen.FOCUS_REQUIRED, Screen.UNKNOWN)
    if action is Action.LOGIN:
        return current.screen in (Screen.SERVER, Screen.ACTIVITY, Screen.NAVIGATION, Screen.MAP)
    return False
