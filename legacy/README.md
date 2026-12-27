# 旧实现(不再维护)

这里是改版前的代码,保留下来只为查阅,**不会被程序加载**:

- `auto_lobby.py` / `gvision.py` —— 靠固定坐标和模板匹配找房间的旧机器人。
- `app.py` / `gui.py` / `main.py` / `agent.py` / `actions.py` / `vision.py` / `config.py` / `capture.py`
  —— 靠外部视觉模型判断画面的旧控制台。
- `attempt_ocr.py` / `battle_screen.py` / `map_screen.py` / `room_ocr.py` / `field_ocr.py`
  —— 上一版识别层的零散模块。
- `diag*.py` / `check_*.py` / `make_*.py` / `verify_*.py` / `calibrate.py` —— 一次性调试脚本。
- `lobby_calib.json` / `scripts.json` —— 旧坐标标定。

这些文件**不受测试保护**,也不参与打包。确认不再需要后可以整个删掉这个目录。
