import queue
import threading
import tkinter as tk
from datetime import datetime
from tkinter import ttk
from tkinter.scrolledtext import ScrolledText

from config import HOST, PORT, TLS_ENABLED, BOT_NAME, SERVER_LOG_LINE_LIMIT
from gui_style import apply_style, BACKGROUND, TEXT, MUTED, BOT_COLOR
from server import list_connected_clients, start_server, stop_server, ui_events


class ServerGUI:
    def __init__(self, root):
        self.root = root
        root.title('Socket Chat - Servidor')
        root.geometry('1020x730')
        root.minsize(760, 560)
        apply_style(root)
        self.closed = False
        self.running = False
        self.stopping = False
        self.server_thread = None
        self.previous_users = None
        self.status_text = tk.StringVar(value='Iniciando...')
        self.count_text = tk.StringVar(value='0 conexões ativas')
        self.helper_text = tk.StringVar(value='Preparando o servidor...')
        self.tls_text = tk.StringVar(value='TLS configurado' if TLS_ENABLED else 'Sem criptografia')
        self.build_interface()
        root.protocol('WM_DELETE_WINDOW', self.on_close)
        self.on_start()
        self.event_job = root.after(100, self.process_events)

    def build_interface(self):
        header = ttk.Frame(self.root, padding=(20, 14))
        header.pack(fill='x')
        ttk.Label(header, text='Socket Chat', style='Title.TLabel').pack(side='left')
        ttk.Label(header, text='Servidor', style='Muted.TLabel').pack(side='left', padx=14)
        ttk.Label(header, textvariable=self.status_text).pack(side='right')
        ttk.Separator(self.root).pack(fill='x')

        toolbar = ttk.Frame(self.root, padding=(20, 12))
        toolbar.pack(fill='x')
        self.control_button = ttk.Button(toolbar, text='Iniciando...',
                                         command=self.toggle_server, state='disabled')
        self.control_button.pack(side='right')
        settings = ttk.Frame(toolbar)
        settings.pack(anchor='w')
        ttk.Label(settings, text=f'{HOST}:{PORT}').pack(side='left')
        ttk.Label(settings, textvariable=self.tls_text, style='Muted.TLabel').pack(side='left', padx=20)
        ttk.Label(toolbar, textvariable=self.helper_text, style='Muted.TLabel').pack(anchor='w', pady=(5, 0))
        ttk.Separator(self.root).pack(fill='x')

        content = ttk.Frame(self.root)
        content.pack(fill='both', expand=True)
        sidebar = ttk.Frame(content, style='Side.TFrame', width=240, padding=(12, 17))
        sidebar.pack(side='left', fill='y')
        sidebar.pack_propagate(False)
        ttk.Label(sidebar, text='Participantes', style='Side.TLabel',
                  font=('Segoe UI', 11, 'bold')).pack(anchor='w', padx=8)
        ttk.Label(sidebar, textvariable=self.count_text, style='Side.TLabel').pack(anchor='w', padx=8, pady=(5, 12))
        self.users_tree = ttk.Treeview(sidebar, columns=('participant',), show='', selectmode='none')
        self.users_tree.column('participant', width=215, stretch=True)
        self.users_tree.tag_configure('bot', foreground=BOT_COLOR)
        self.users_tree.pack(fill='both', expand=True)
        self.empty_label = ttk.Label(sidebar, text='Nenhum participante conectado',
                                     style='Side.TLabel', wraplength=210)
        self.empty_label.pack(anchor='w', padx=8, pady=8)
        ttk.Separator(content, orient='vertical').pack(side='left', fill='y')

        panels = ttk.Panedwindow(content, orient='vertical')
        panels.pack(fill='both', expand=True)
        messages_frame = ttk.Frame(panels)
        events_frame = ttk.Frame(panels)
        panels.add(messages_frame, weight=3)
        panels.add(events_frame, weight=2)
        messages_heading = ttk.Frame(messages_frame, padding=(20, 14, 20, 9))
        messages_heading.pack(fill='x')
        ttk.Label(messages_heading, text='Mensagens do chat', style='Heading.TLabel').pack(anchor='w')
        ttk.Label(messages_heading, text='Públicas, privadas e interações com o bot',
                  style='Muted.TLabel').pack(anchor='w', pady=(3, 0))
        self.messages_box = ScrolledText(messages_frame, height=12, wrap='word',
                                         state='disabled', font=('Segoe UI', 10),
                                         background=BACKGROUND, foreground=TEXT,
                                         relief='flat', borderwidth=0,
                                         highlightthickness=0, padx=20, pady=8)
        self.messages_box.pack(fill='both', expand=True)
        self.messages_box.tag_configure('bot', foreground=BOT_COLOR)
        self.messages_box.tag_configure('private', foreground='#455dce')
        ttk.Separator(events_frame).pack(fill='x')
        ttk.Label(events_frame, text='Eventos do servidor', style='Heading.TLabel',
                  padding=(20, 12, 20, 6)).pack(anchor='w')
        self.events_box = ScrolledText(events_frame, height=8, wrap='word',
                                       state='disabled', font=('Segoe UI', 9),
                                       background=BACKGROUND, foreground=MUTED,
                                       relief='flat', borderwidth=0,
                                       highlightthickness=0, padx=20, pady=8)
        self.events_box.pack(fill='both', expand=True)

    def append_text(self, text_box, text, tag=''):
        text_box.configure(state='normal')
        text_box.insert('end', f"{datetime.now():%H:%M:%S}  {text}\n\n", tag)
        lines = int(text_box.index('end-1c').split('.')[0])
        if lines > SERVER_LOG_LINE_LIMIT:
            text_box.delete('1.0', f'{lines - SERVER_LOG_LINE_LIMIT + 1}.0')
        text_box.see('end')
        text_box.configure(state='disabled')

    def refresh_users(self):
        users = list_connected_clients()
        if users == self.previous_users:
            return
        self.previous_users = users
        self.users_tree.delete(*self.users_tree.get_children())
        for user in users:
            is_bot = user['username'].casefold() == BOT_NAME.casefold()
            name = 'Bot' if is_bot else user['display_name']
            self.users_tree.insert('', 'end', values=(f"{name}  (@{user['username']})",),
                                   tags=('bot',) if is_bot else ())
        self.count_text.set(f'{len(users)} participante(s) conectado(s)')
        if users:
            self.empty_label.pack_forget()
        else:
            self.empty_label.pack(anchor='w', padx=8, pady=8)

    def process_events(self):
        if self.closed:
            return
        for _ in range(100):
            try:
                event_type, text = ui_events.get_nowait()
            except queue.Empty:
                break
            if event_type == 'message':
                tag = 'bot' if '[PERGUNTA AO BOT]' in text or '[RESPOSTA DO BOT]' in text else 'private' if '[PRIVADO]' in text else ''
                self.append_text(self.messages_box, text, tag)
            elif event_type == 'event':
                self.append_text(self.events_box, text)
            elif event_type == 'status':
                self.running = text == 'Rodando'

        alive = self.server_thread is not None and self.server_thread.is_alive()
        if not alive:
            self.running = False
            self.stopping = False
            self.status_text.set('Parado')
            self.helper_text.set('Inicie o servidor para aceitar novas conexões.')
            self.tls_text.set('TLS configurado' if TLS_ENABLED else 'Sem criptografia')
            self.control_button.configure(text='Iniciar servidor', state='normal', style='Accent.TButton')
        elif self.running and not self.stopping:
            self.status_text.set('Em execução')
            self.helper_text.set('Aceitando conexões e encaminhando mensagens.')
            self.tls_text.set('TLS ativo' if TLS_ENABLED else 'Sem criptografia')
            self.control_button.configure(text='Parar servidor', state='normal', style='Danger.TButton')
        self.refresh_users()
        self.event_job = self.root.after(100, self.process_events)

    def toggle_server(self):
        if self.running:
            self.on_stop()
        else:
            self.on_start()

    def on_start(self):
        if self.server_thread is not None and self.server_thread.is_alive():
            return
        self.stopping = False
        self.status_text.set('Iniciando...')
        self.helper_text.set('Preparando o servidor para receber conexões...')
        self.control_button.configure(text='Iniciando...', state='disabled')
        self.server_thread = threading.Thread(target=start_server,
                                              name='server-listener', daemon=True)
        self.server_thread.start()

    def on_stop(self):
        self.stopping = True
        self.status_text.set('Parando...')
        self.helper_text.set('Encerrando as conexões dos participantes...')
        self.control_button.configure(text='Parando...', state='disabled')
        stop_server()

    def on_close(self):
        if self.closed:
            return
        self.closed = True
        self.root.after_cancel(self.event_job)
        stop_server()
        self.root.destroy()


def main():
    root = tk.Tk()
    ServerGUI(root)
    root.mainloop()


if __name__ == '__main__':
    main()
