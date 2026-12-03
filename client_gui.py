import queue
import re
import socket
import threading
import tkinter as tk
from datetime import datetime
from tkinter import ttk
from tkinter.scrolledtext import ScrolledText

from client import connect_to_server, identify_client, prepare_message
from config import HOST, PORT, ENCODING, TLS_ENABLED, BOT_NAME, USERNAME_PATTERN, CHAT_HISTORY_LIMIT
from gui_style import (
    apply_style, BACKGROUND, TEXT, MUTED, SELECTED, BOT_COLOR
)
from protocol import create_message, send_json, receive_json


COMMANDS = {
    '/users': 'Atualizar os participantes na lateral',
    '/exit': 'Desconectar do chat'
}


class ClientGUI:
    def __init__(self, root):
        self.root = root
        root.title('Socket Chat - Cliente')
        root.geometry('1020x730')
        root.minsize(760, 560)
        apply_style(root)
        self.closed = False
        self.session = 0
        self.connection = None
        self.outgoing = None
        self.disconnecting = False
        self.events = queue.Queue()
        self.username = ''
        self.selected = 'all'
        self.histories = {'all': [], BOT_NAME.casefold(): []}
        self.names = {'all': 'Público', BOT_NAME.casefold(): 'Bot'}
        self.unread = {}
        self.online = set()
        self.previous_users = None
        self.pending = {}
        self.waiting_for_bot = set()
        self.command_matches = []
        self.status = tk.StringVar(value='Desconectado')
        self.destination = tk.StringVar(value='Destino: Público')
        self.feedback = tk.StringVar(value='Informe seus dados para conectar.')
        self.profile = tk.StringVar(value='Nenhum usuário conectado')
        self.build_interface()
        root.protocol('WM_DELETE_WINDOW', self.on_close)
        self.event_job = root.after(100, self.process_events)
        self.users_job = root.after(3000, self.refresh_users)

    def build_interface(self):
        header = ttk.Frame(self.root, padding=(20, 14))
        header.pack(fill='x')
        ttk.Label(header, text='Socket Chat', style='Title.TLabel').pack(side='left')
        ttk.Label(header, text='Cliente', style='Muted.TLabel').pack(side='left', padx=14)
        self.disconnect_button = ttk.Button(header, text='Desconectar',
                                            command=self.disconnect, state='disabled')
        self.disconnect_button.pack(side='right')
        ttk.Label(header, textvariable=self.status).pack(side='right', padx=16)
        ttk.Separator(self.root).pack(fill='x')

        self.login_frame = ttk.Frame(self.root, padding=(20, 12))
        self.login_frame.pack(fill='x')
        self.login_frame.columnconfigure((0, 1), weight=1)
        ttk.Label(self.login_frame, text='Nome de exibição').grid(row=0, column=0, sticky='w')
        ttk.Label(self.login_frame, text='Nome de usuário').grid(row=0, column=1, sticky='w', padx=(12, 0))
        self.display_entry = ttk.Entry(self.login_frame)
        self.username_entry = ttk.Entry(self.login_frame)
        self.display_entry.grid(row=1, column=0, sticky='ew')
        self.username_entry.grid(row=1, column=1, sticky='ew', padx=(12, 0))
        self.connect_button = ttk.Button(self.login_frame, text='Conectar',
                                        style='Accent.TButton', command=self.connect)
        self.connect_button.grid(row=1, column=2, padx=(12, 0))
        self.username_entry.bind('<Return>', lambda event: self.connect())

        composer = ttk.Frame(self.root, padding=(20, 12))
        composer.pack(side='bottom', fill='x')
        composer.columnconfigure(0, weight=1)
        ttk.Label(composer, text='Enviar mensagem', style='Heading.TLabel').grid(row=0, column=0, sticky='w')
        ttk.Label(composer, textvariable=self.destination, style='Muted.TLabel',
                  wraplength=300).grid(row=0, column=1, sticky='e')
        self.command_list = tk.Listbox(
            composer, height=2, font=('Segoe UI', 10), background=BACKGROUND,
            foreground=TEXT, selectbackground=SELECTED, selectforeground=TEXT,
            relief='solid', borderwidth=1, highlightthickness=0,
            exportselection=False, activestyle='none', takefocus=False
        )
        self.command_list.grid(row=1, column=0, columnspan=2, sticky='ew', pady=(7, 0))
        self.command_list.grid_remove()
        self.command_list.bind('<ButtonRelease-1>', self.complete_command)
        self.message_input = tk.Text(composer, height=3, wrap='word',
                                     font=('Segoe UI', 10), background=BACKGROUND,
                                     foreground=TEXT, relief='solid', borderwidth=1,
                                     highlightthickness=0, padx=10, pady=9,
                                     state='disabled')
        self.message_input.grid(row=2, column=0, sticky='ew', pady=(8, 0))
        self.message_input.bind('<<Modified>>', self.update_destination)
        self.message_input.bind('<Return>', self.on_enter)
        self.message_input.bind('<Up>', self.move_command_selection)
        self.message_input.bind('<Down>', self.move_command_selection)
        self.message_input.bind('<Tab>', self.complete_command)
        self.message_input.bind('<Escape>', self.hide_command_suggestions)
        self.send_button = ttk.Button(composer, text='Enviar', style='Accent.TButton',
                                      command=self.on_send, state='disabled')
        self.send_button.grid(row=2, column=1, sticky='se', padx=(10, 0))
        ttk.Label(composer, text='Texto comum → público     @usuario mensagem → privado     @bot pergunta → bot',
                  style='Muted.TLabel', wraplength=680).grid(row=3, column=0, columnspan=2, sticky='w', pady=(7, 0))
        ttk.Label(composer, text='Comandos: /users — atualizar participantes · /exit — desconectar',
                  style='Muted.TLabel', wraplength=680).grid(row=4, column=0, columnspan=2, sticky='w', pady=(4, 0))
        ttk.Label(composer, text='Enter envia · Shift+Enter quebra linha · / mostra comandos',
                  style='Muted.TLabel', wraplength=380).grid(row=5, column=0, sticky='w', pady=(7, 0))
        ttk.Label(composer, textvariable=self.feedback, style='Muted.TLabel',
                  wraplength=340).grid(row=5, column=1, sticky='e', pady=(7, 0))
        ttk.Separator(self.root).pack(side='bottom', fill='x')

        self.body = ttk.Frame(self.root)
        self.body.pack(fill='both', expand=True)
        sidebar = ttk.Frame(self.body, style='Side.TFrame', width=230, padding=(12, 16))
        sidebar.pack(side='left', fill='y')
        sidebar.pack_propagate(False)
        ttk.Label(sidebar, text='VISUALIZAR CONVERSAS', style='Side.TLabel').pack(anchor='w', padx=8, pady=(0, 12))
        ttk.Label(sidebar, textvariable=self.profile, style='Side.TLabel',
                  wraplength=200).pack(side='bottom', anchor='w', padx=8, pady=(12, 0))
        self.conversations = ttk.Treeview(sidebar, columns=('name',), show='', selectmode='browse')
        self.conversations.column('name', width=205, stretch=True)
        self.conversations.tag_configure('offline', foreground=MUTED)
        self.conversations.pack(fill='both', expand=True)
        self.conversations.bind('<<TreeviewSelect>>', self.select_conversation)
        ttk.Separator(self.body, orient='vertical').pack(side='left', fill='y')
        history = ttk.Frame(self.body)
        history.pack(fill='both', expand=True)
        heading = ttk.Frame(history, padding=(20, 14))
        heading.pack(fill='x')
        self.history_title = ttk.Label(heading, text='Mensagens públicas', style='Heading.TLabel')
        self.history_title.pack(anchor='w')
        self.history_subtitle = ttk.Label(heading, text='Histórico da conversa com todos', style='Muted.TLabel')
        self.history_subtitle.pack(anchor='w', pady=(3, 0))
        ttk.Separator(history).pack(fill='x')
        self.messages_box = ScrolledText(history, wrap='word', state='disabled',
                                         font=('Segoe UI', 10), background=BACKGROUND,
                                         foreground=TEXT, relief='flat', borderwidth=0,
                                         highlightthickness=0, padx=20, pady=14)
        self.messages_box.pack(fill='both', expand=True)
        self.messages_box.tag_configure('header', foreground=MUTED, font=('Segoe UI', 9, 'bold'))
        self.messages_box.tag_configure('own_header', foreground=MUTED, justify='right', font=('Segoe UI', 9, 'bold'))
        self.messages_box.tag_configure('own', justify='right', background=SELECTED)
        self.messages_box.tag_configure('pending', justify='right', foreground=MUTED)
        self.messages_box.tag_configure('failed', justify='right', foreground='#ac4046')
        self.messages_box.tag_configure('bot', foreground=BOT_COLOR)
        self.messages_box.tag_configure('error', foreground='#ac4046')
        self.refresh_sidebar()

    def connect(self):
        if self.connection is not None or str(self.connect_button['state']) == 'disabled':
            return
        display_name = self.display_entry.get().strip()
        username = self.username_entry.get().strip()
        if not display_name or not username:
            self.feedback.set('Informe o nome de exibição e o nome de usuário.')
            return
        if not re.fullmatch(USERNAME_PATTERN, username):
            self.feedback.set('Use um usuário de 3 a 20 caracteres, começando por uma letra.')
            return
        if username.casefold() in ('all', 'server', BOT_NAME.casefold()):
            self.feedback.set('Esse nome de usuário é reservado.')
            return
        self.session += 1
        self.disconnecting = False
        self.outgoing = queue.Queue()
        self.status.set('Conectando...')
        self.connect_button.configure(state='disabled')
        threading.Thread(target=self.connection_worker,
                         args=(self.session, display_name, username, self.outgoing),
                         name='client-connection', daemon=True).start()

    def connection_worker(self, session, display_name, username, outgoing):
        reason = 'Servidor desconectado.'
        identified = False
        try:
            with connect_to_server() as connection:
                try:
                    with connection.makefile('r', encoding=ENCODING) as reader:
                        identify_client(connection, reader, display_name, username)
                        identified = True
                        if self.closed:
                            return
                        connection.settimeout(None)
                        self.events.put((session, 'connected', (connection, username, display_name)))
                        threading.Thread(target=self.send_worker,
                                         args=(session, connection, outgoing),
                                         name='client-sender', daemon=True).start()
                        while True:
                            message = receive_json(reader)
                            if message is None:
                                break
                            self.events.put((session, 'message', message))
                finally:
                    outgoing.put(None)
                    try:
                        connection.shutdown(socket.SHUT_RDWR)
                    except OSError:
                        pass
        except ValueError as error:
            reason = str(error) if identified else f'Entrada recusada: {error}'
        except OSError as error:
            reason = f'Não foi possível manter a conexão: {error}'
        finally:
            self.events.put((session, 'disconnected', reason))

    def send_worker(self, session, connection, outgoing):
        while True:
            message = outgoing.get()
            if message is None:
                return
            try:
                send_json(connection, message)
                if message['message_type'] != 'disconnection':
                    continue
            except (OSError, ValueError) as error:
                self.events.put((session, 'send_error', (message, str(error))))
            try:
                connection.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            return

    def process_events(self):
        if self.closed:
            return
        for _ in range(100):
            try:
                session, event_type, data = self.events.get_nowait()
            except queue.Empty:
                break
            if session != self.session:
                continue
            if event_type == 'connected':
                self.connection, username, display_name = data
                if self.username.casefold() != username.casefold():
                    self.histories = {'all': [], BOT_NAME.casefold(): []}
                    self.names = {'all': 'Público', BOT_NAME.casefold(): 'Bot'}
                    self.unread.clear()
                    self.selected = 'all'
                self.username = username
                self.profile.set(f'{display_name}\n@{username}')
                self.status.set('Conectado · TLS' if TLS_ENABLED else 'Conectado · TCP simples')
                self.feedback.set(f'Conectado a {HOST}:{PORT}.')
                self.login_frame.pack_forget()
                self.message_input.configure(state='normal')
                self.disconnect_button.configure(state='normal')
                self.outgoing.put(create_message('list_users', username, 'server', ''))
                self.show_history()
                self.update_destination()
                self.message_input.focus_set()
            elif event_type == 'message':
                self.handle_message(data)
            elif event_type == 'send_error':
                message, error = data
                self.update_message_status(message['request_id'], 'failed')
                self.feedback.set(f'Falha no envio: {error}')
            elif event_type == 'disconnected':
                was_connected = self.connection is not None
                self.connection = None
                self.outgoing = None
                self.online.clear()
                self.previous_users = None
                for _, entry in self.pending.values():
                    entry[3] = 'failed'
                self.pending.clear()
                self.waiting_for_bot.clear()
                self.status.set('Desconectado' if was_connected else 'Não conectado')
                self.feedback.set('Desconectado.' if self.disconnecting else data)
                self.connect_button.configure(state='normal')
                self.disconnect_button.configure(state='disabled')
                self.message_input.configure(state='disabled')
                self.hide_command_suggestions()
                self.send_button.configure(state='disabled')
                self.login_frame.pack(fill='x', before=self.body)
                self.refresh_sidebar()
                self.show_history()
        self.event_job = self.root.after(100, self.process_events)

    def update_message_status(self, request_id, status, keep_pending=False):
        pending = self.pending.get(request_id)
        if pending is None:
            return None
        key, entry = pending
        entry[3] = status
        if not keep_pending:
            self.pending.pop(request_id)
        if key == self.selected:
            self.show_history()
        return key

    def handle_message(self, message):
        if not isinstance(message, dict):
            return
        message_type = message.get('message_type')
        content = message.get('content')
        request_id = message.get('request_id')
        if message_type == 'users' and isinstance(content, list):
            if content == self.previous_users:
                return
            self.previous_users = content
            self.online = {user['username'].casefold() for user in content}
            for user in content:
                key = user['username'].casefold()
                if key not in ('all', BOT_NAME.casefold(), self.username.casefold()):
                    self.names[key] = f"{user['display_name']} (@{user['username']})"
                    self.histories.setdefault(key, [])
            self.refresh_sidebar()
        elif message_type == 'message' and isinstance(content, dict):
            sender = message.get('sender', '')
            self.online.add(sender.casefold())
            key = 'all' if content.get('scope') == 'public' else sender.casefold()
            author = 'Bot' if key == BOT_NAME.casefold() else content.get('display_name', sender)
            if key not in self.names:
                self.names[key] = f'{author} (@{sender})'
            if sender.casefold() == BOT_NAME.casefold():
                self.waiting_for_bot.discard(request_id)
                self.update_message_status(request_id, 'own')
                self.feedback.set('Resposta do bot recebida.')
            self.add_message(key, author, content.get('text', ''),
                             'bot' if sender.casefold() == BOT_NAME.casefold() else 'message')
        elif message_type == 'response':
            pending = self.pending.get(request_id)
            if pending is not None:
                self.update_message_status(request_id, 'own',
                                           keep_pending=pending[0] == BOT_NAME.casefold())
                self.feedback.set(str(content))
        elif message_type == 'error':
            key = self.update_message_status(request_id, 'failed')
            self.waiting_for_bot.discard(request_id)
            self.feedback.set(str(content))
            if key is not None:
                self.add_message(key, 'Servidor', str(content), 'error')

    def refresh_sidebar(self):
        self.conversations.delete(*self.conversations.get_children())
        keys = ['all', BOT_NAME.casefold()] + sorted(
            key for key in self.histories if key not in ('all', BOT_NAME.casefold()))
        for key in keys:
            label = self.names.get(key, '@' + key)
            if self.unread.get(key):
                label += f'  ({self.unread[key]})'
            offline = key != 'all' and key not in self.online
            if offline:
                label += ' · offline'
            self.conversations.insert('', 'end', iid=key, values=(label,),
                                      tags=('offline',) if offline else ())
        self.conversations.selection_set(self.selected)

    def select_conversation(self, event=None):
        selection = self.conversations.selection()
        if not selection or selection[0] == self.selected:
            return
        self.selected = selection[0]
        self.unread[self.selected] = 0
        self.refresh_sidebar()
        self.show_history()

    def add_message(self, key, author, text, kind='message'):
        entry = [author, text, datetime.now().strftime('%H:%M'), kind]
        history = self.histories.setdefault(key, [])
        history.append(entry)
        del history[:-CHAT_HISTORY_LIMIT]
        if key != self.selected and kind not in ('own', 'pending', 'failed'):
            self.unread[key] = self.unread.get(key, 0) + 1
        self.refresh_sidebar()
        if key == self.selected:
            self.show_history()
        return entry

    def show_history(self):
        key = self.selected
        self.history_title.configure(text='Mensagens públicas' if key == 'all' else self.names.get(key, '@' + key))
        subtitle = 'Histórico da conversa com todos' if key == 'all' else 'Histórico de mensagens privadas'
        if key == BOT_NAME.casefold() and self.waiting_for_bot:
            subtitle = 'Aguardando resposta do bot...'
        self.history_subtitle.configure(text=subtitle)
        self.messages_box.configure(state='normal')
        self.messages_box.delete('1.0', 'end')
        for author, text, time, kind in self.histories.get(key, []):
            own = kind in ('own', 'pending', 'failed')
            status = {'own': ' · Enviada', 'pending': ' · Enviando...', 'failed': ' · Falhou'}.get(kind, '')
            self.messages_box.insert('end', f'{author}  {time}{status}\n',
                                     'own_header' if own else 'header')
            self.messages_box.insert('end', text + '\n\n', kind)
        self.messages_box.configure(state='disabled')
        self.messages_box.see('end')

    def update_destination(self, event=None):
        if self.message_input.edit_modified():
            self.message_input.edit_modified(False)
        raw_text = self.message_input.get('1.0', 'end-1c')
        self.update_command_suggestions(raw_text)
        text = raw_text.strip()
        valid = bool(text)
        self.destination.set('Destino: Público')
        if text:
            try:
                message = prepare_message(self.username, text)
                if message['message_type'] != 'message':
                    self.destination.set('Comando do chat')
                elif message['recipient'] != 'all':
                    self.destination.set('Destino: @' + message['recipient'] + ' · privado')
            except ValueError as error:
                valid = False
                if self.command_list.grid_info():
                    self.destination.set('Comando do chat')
                    self.feedback.set('↑/↓ escolhem · Tab completa · Esc fecha')
                else:
                    self.destination.set('Destino: inválido')
                    self.feedback.set(str(error))
        self.send_button.configure(state='normal' if self.connection is not None and valid and not self.disconnecting else 'disabled')

    def update_command_suggestions(self, text):
        prefix = text.lstrip().casefold()
        self.command_matches = []
        if self.connection is not None and not self.disconnecting and prefix.startswith('/') and not any(char.isspace() for char in prefix):
            self.command_matches = [command for command in COMMANDS if command.startswith(prefix)]
        self.command_list.delete(0, 'end')
        if not self.command_matches:
            self.hide_command_suggestions()
            return
        for command in self.command_matches:
            self.command_list.insert('end', f'{command}    {COMMANDS[command]}')
        self.command_list.configure(height=len(self.command_matches))
        self.command_list.selection_set(0)
        self.command_list.grid()

    def hide_command_suggestions(self, event=None):
        self.command_list.grid_remove()
        return 'break'

    def move_command_selection(self, event):
        if not self.command_list.grid_info():
            return None
        current = self.command_list.curselection()
        index = ((current[0] if current else 0) + (1 if event.keysym == 'Down' else -1)) % len(self.command_matches)
        self.command_list.selection_clear(0, 'end')
        self.command_list.selection_set(index)
        self.command_list.activate(index)
        return 'break'

    def complete_command(self, event=None):
        if not self.command_list.grid_info():
            return None
        selection = self.command_list.curselection()
        if selection:
            self.message_input.delete('1.0', 'end')
            self.message_input.insert('1.0', self.command_matches[selection[0]] + ' ')
            self.update_destination()
            self.message_input.focus_set()
            self.message_input.mark_set('insert', 'end-1c')
        return 'break'

    def on_enter(self, event):
        if event.state & 1:
            return None
        if self.command_list.grid_info() and self.message_input.get('1.0', 'end-1c').strip().casefold() not in COMMANDS:
            return self.complete_command()
        self.on_send()
        return 'break'

    def on_send(self):
        if self.connection is None or self.disconnecting:
            return
        try:
            message = prepare_message(self.username, self.message_input.get('1.0', 'end-1c'))
        except ValueError as error:
            self.feedback.set(str(error))
            return
        if message['message_type'] == 'disconnection':
            self.disconnect()
        else:
            if message['message_type'] == 'message':
                key = message['recipient'].casefold()
                self.names.setdefault(key, '@' + message['recipient'])
                if key == BOT_NAME.casefold():
                    self.waiting_for_bot.add(message['request_id'])
                entry = self.add_message(key, 'Você', message['content'], 'pending')
                self.pending[message['request_id']] = (key, entry)
            self.outgoing.put(message)
            self.feedback.set('Mensagem enviada. Aguardando confirmação do servidor.')
        self.message_input.delete('1.0', 'end')

    def refresh_users(self):
        if self.closed:
            return
        if self.connection is not None and not self.disconnecting:
            self.outgoing.put(create_message('list_users', self.username, 'server', ''))
        self.users_job = self.root.after(3000, self.refresh_users)

    def disconnect(self):
        if self.connection is None or self.disconnecting:
            return
        self.disconnecting = True
        self.hide_command_suggestions()
        self.status.set('Desconectando...')
        self.send_button.configure(state='disabled')
        self.disconnect_button.configure(state='disabled')
        self.outgoing.put(create_message('disconnection', self.username, 'server', ''))

    def on_close(self):
        if self.closed:
            return
        self.closed = True
        self.root.after_cancel(self.event_job)
        self.root.after_cancel(self.users_job)
        if self.connection is not None:
            try:
                self.connection.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
        self.root.destroy()


def main():
    root = tk.Tk()
    ClientGUI(root)
    root.mainloop()


if __name__ == '__main__':
    main()
