from tkinter import ttk


BACKGROUND = '#ffffff'
SIDEBAR = '#f6f7f9'
TEXT = '#28303e'
MUTED = '#677184'
BORDER = '#e3e7ed'
ACCENT = '#455dce'
SELECTED = '#eaf0ff'
BOT_COLOR = '#6c4baa'


def apply_style(root):
    root.configure(background=BACKGROUND)
    style = ttk.Style(root)
    style.theme_use('clam')
    style.configure('TFrame', background=BACKGROUND)
    style.configure('Side.TFrame', background=SIDEBAR)
    style.configure('TLabel', background=BACKGROUND, foreground=TEXT,
                    font=('Segoe UI', 10))
    style.configure('Title.TLabel', font=('Segoe UI', 17, 'bold'))
    style.configure('Heading.TLabel', font=('Segoe UI', 11, 'bold'))
    style.configure('Muted.TLabel', foreground=MUTED, font=('Segoe UI', 9))
    style.configure('Side.TLabel', background=SIDEBAR)
    style.configure('TButton', font=('Segoe UI', 10), padding=(12, 7))
    style.configure('Accent.TButton', background=ACCENT, foreground=BACKGROUND)
    style.map('Accent.TButton', background=[('active', '#354bb5'),
                                          ('disabled', '#e3e7ed')],
              foreground=[('disabled', MUTED)])
    style.configure('Danger.TButton', foreground='#ac4046')
    style.configure('TEntry', padding=6, font=('Segoe UI', 10))
    style.configure('Treeview', background=SIDEBAR, fieldbackground=SIDEBAR,
                    foreground=TEXT, rowheight=42, borderwidth=0,
                    font=('Segoe UI', 10))
    style.map('Treeview', background=[('selected', SELECTED)],
              foreground=[('selected', ACCENT)])
