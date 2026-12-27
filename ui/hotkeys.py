"""F8/F9 control bridge. Regular keys are ignored and never stored or logged."""


class GameHotkeys:
    def __init__(self, request_control, keyboard_module=None):
        self.request_control = request_control
        self.keyboard = keyboard_module
        self.listener = None
        self._pressed = set()

    def start(self):
        if self.keyboard is None:
            from pynput import keyboard
            self.keyboard = keyboard
        self.listener = self.keyboard.Listener(on_press=self._press, on_release=self._release,
                                                suppress=False)
        self.listener.daemon = True
        self.listener.start()

    def _press(self, key):
        if key not in (self.keyboard.Key.f8, self.keyboard.Key.f9):
            return
        if key in self._pressed:
            return
        self._pressed.add(key)
        self.request_control('start' if key == self.keyboard.Key.f8 else 'pause')

    def _release(self, key):
        if key in (self.keyboard.Key.f8, self.keyboard.Key.f9):
            self._pressed.discard(key)

    def stop(self):
        if self.listener is not None:
            self.listener.stop()
        self._pressed.clear()
