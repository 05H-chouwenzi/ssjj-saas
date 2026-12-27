"""Single-window game credential editor, with no logging or storage of its own."""
import tkinter as tk
from tkinter import ttk


class GameLoginDialog:
    def __init__(self, parent, on_save, credential=None, secondary_password='', on_secondary_save=None):
        self.on_save = on_save
        self.on_secondary_save = on_secondary_save
        self.saved = False
        self.window = tk.Toplevel(parent)
        self.window.title('设置游戏登录')
        self.window.transient(parent)
        self.window.resizable(False, False)
        self.window.protocol('WM_DELETE_WINDOW', self.cancel)
        self.username = tk.StringVar(master=self.window, value=credential.username if credential else '')
        self.password = tk.StringVar(master=self.window, value=credential.password if credential else '')
        self.secondary_password = tk.StringVar(master=self.window, value=secondary_password)
        self.show_password = tk.BooleanVar(master=self.window, value=True)
        self.error = tk.StringVar(master=self.window)

        body = ttk.Frame(self.window, padding=22)
        body.grid(sticky='nsew')
        ttk.Label(body, text='游戏登录信息', font=('Microsoft YaHei UI', 14, 'bold')).grid(
            row=0, column=0, columnspan=2, sticky='w', pady=(0, 16))
        ttk.Label(body, text='账号').grid(row=1, column=0, sticky='w', padx=(0, 12), pady=8)
        self.username_entry = ttk.Entry(body, textvariable=self.username, width=30)
        self.username_entry.grid(row=1, column=1, sticky='ew', pady=8)
        ttk.Label(body, text='密码').grid(row=2, column=0, sticky='w', padx=(0, 12), pady=8)
        self.password_entry = ttk.Entry(body, textvariable=self.password, show='', width=30)
        self.password_entry.grid(row=2, column=1, sticky='ew', pady=8)
        ttk.Label(body, text='二级密码').grid(row=3, column=0, sticky='w', padx=(0, 12), pady=8)
        self.secondary_entry = ttk.Entry(body, textvariable=self.secondary_password, show='', width=30)
        self.secondary_entry.grid(row=3, column=1, sticky='ew', pady=8)
        self._entry_menus = {}
        for entry in (self.username_entry, self.password_entry, self.secondary_entry):
            self._attach_entry_menu(entry)
        ttk.Checkbutton(body, text='显示密码', variable=self.show_password,
                        command=self.toggle_password).grid(row=4, column=1, sticky='w')
        ttk.Label(body, text='保存后自动记住，下次打开可查看或修改。\n二级密码仅供备查，不参与自动化操作。\n保存在本机 Windows 凭据管理器。',
                  foreground='#666666').grid(row=5, column=0, columnspan=2, sticky='w', pady=(14, 4))
        ttk.Label(body, textvariable=self.error, foreground='#b42318', wraplength=340).grid(
            row=6, column=0, columnspan=2, sticky='w', pady=(4, 8))
        buttons = ttk.Frame(body)
        buttons.grid(row=7, column=0, columnspan=2, sticky='e')
        ttk.Button(buttons, text='取消', command=self.cancel).pack(side='left', padx=(0, 8))
        self.save_button = ttk.Button(buttons, text='保存', command=self.save)
        self.save_button.pack(side='left')
        self.window.bind('<Escape>', lambda event: self.cancel())
        self.window.bind('<Return>', lambda event: self.save())
        self.window.update_idletasks()
        x = parent.winfo_rootx() + max(0, (parent.winfo_width() - self.window.winfo_reqwidth()) // 2)
        y = parent.winfo_rooty() + max(0, (parent.winfo_height() - self.window.winfo_reqheight()) // 2)
        self.window.geometry(f'+{max(0, x)}+{max(0, y)}')
        self.window.grab_set()
        self.username_entry.focus_set()

    def _attach_entry_menu(self, entry):
        menu = tk.Menu(self.window, tearoff=False)
        for label, event in (('剪切', '<<Cut>>'), ('复制', '<<Copy>>'), ('粘贴', '<<Paste>>')):
            menu.add_command(label=label, command=lambda event=event: entry.event_generate(event))
        menu.add_separator()
        menu.add_command(label='全选', command=lambda: self._select_all(entry))
        self._entry_menus[entry] = menu

        def popup(event):
            entry.focus_set()
            selected = entry.selection_present()
            menu.entryconfigure(0, state='normal' if selected else 'disabled')
            menu.entryconfigure(1, state='normal' if selected else 'disabled')
            try:
                menu.tk_popup(event.x_root, event.y_root)
            finally:
                menu.grab_release()
                if self.window.winfo_exists():
                    self.window.grab_set()
            return 'break'
        entry.bind('<Button-3>', popup)

    @staticmethod
    def _select_all(entry):
        entry.focus_set()
        entry.selection_range(0, 'end')
        entry.icursor('end')

    def toggle_password(self):
        mask = '' if self.show_password.get() else '●'
        self.password_entry.configure(show=mask)
        self.secondary_entry.configure(show=mask)

    def save(self):
        username, password = self.username.get(), self.password.get()
        if not username.strip() or not password:
            self.error.set('请填写账号和密码。')
            return
        self.save_button.configure(state='disabled')
        try:
            self.on_save(username, password)
            if self.on_secondary_save is not None:
                self.on_secondary_save(self.secondary_password.get())
        except Exception:
            # A storage/backend exception can contain secrets; show a fixed error.
            self.error.set('设置未全部保存成功，请重试。')
            self.save_button.configure(state='normal')
            return
        finally:
            del username, password
        self.saved = True
        self.cancel()

    def cancel(self):
        self.username.set('')
        self.password.set('')
        self.secondary_password.set('')
        self.window.grab_release()
        self.window.destroy()

    def show(self):
        self.window.wait_window()
        return self.saved
