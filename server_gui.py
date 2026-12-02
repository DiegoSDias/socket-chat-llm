
import queue
import threading
import tkinter as tk

from tkinter import ttk
from tkinter.scrolledtext import ScrolledText

from config import HOST, PORT, TLS_ENABLED
from server import (
    list_connected_clients,
    start_server,
    stop_server,
    ui_events
)


class ServerGUI:
    def __init__(self, root):
        self.root = root

        self.root.title('Socket Chat - Server')
        self.root.geometry('940x600')
        self.root.minsize(720, 460)

        self.closed = False
        self.previous_users = []

        self.status_text = tk.StringVar(value='Starting...')
        self.count_text = tk.StringVar(value='Online: 0')

        self.build_interface()

        self.root.protocol('WM_DELETE_WINDOW', self.on_close)

        self.server_thread = threading.Thread(
            target=start_server,
            name='server-listener',
            daemon=True
        )

        self.server_thread.start()

        self.root.after(100, self.process_events)

    def build_interface(self):
        header = ttk.Frame(self.root, padding=12)
        header.pack(fill='x')

        ttk.Label(
            header,
            text='Socket Chat Server',
            font=('Segoe UI', 18, 'bold')
        ).pack(side='left')

        ttk.Label(
            header,
            textvariable=self.status_text
        ).pack(side='left', padx=20)

        ttk.Label(
            header,
            text=f'{HOST}:{PORT}'
        ).pack(side='left')
        
        ttk.Label(
            header,
            text='TLS ENABLED' if TLS_ENABLED else 'TLS DISABLED'
        ).pack(side='left', padx=12)

        self.stop_button = ttk.Button(
            header,
            text='Stop server',
            command=self.on_stop
        )
        self.stop_button.pack(side='right')

        content = ttk.Frame(
            self.root,
            padding=(12, 0, 12, 12)
        )
        content.pack(fill='both', expand=True)

        participants_frame = ttk.LabelFrame(
            content,
            text='Connected participants',
            padding=8
        )
        participants_frame.pack(
            side='left',
            fill='y',
            padx=(0, 10)
        )

        ttk.Label(
            participants_frame,
            textvariable=self.count_text
        ).pack(anchor='w', pady=(0, 8))

        self.users_tree = ttk.Treeview(
            participants_frame,
            columns=('display_name', 'username'),
            show='headings',
            height=15
        )

        self.users_tree.heading(
            'display_name',
            text='Display name'
        )

        self.users_tree.heading(
            'username',
            text='Username'
        )

        self.users_tree.column(
            'display_name',
            width=145
        )

        self.users_tree.column(
            'username',
            width=130
        )

        self.users_tree.pack(fill='both', expand=True)

        right_side = ttk.Frame(content)
        right_side.pack(
            side='left',
            fill='both',
            expand=True
        )

        messages_frame = ttk.LabelFrame(
            right_side,
            text='Chat messages',
            padding=8
        )
        messages_frame.pack(
            fill='both',
            expand=True,
            pady=(0, 8)
        )

        self.messages_box = ScrolledText(
            messages_frame,
            height=13,
            wrap='word',
            state='disabled'
        )
        self.messages_box.pack(
            fill='both',
            expand=True
        )

        events_frame = ttk.LabelFrame(
            right_side,
            text='Server events',
            padding=8
        )
        events_frame.pack(
            fill='both',
            expand=True
        )

        self.events_box = ScrolledText(
            events_frame,
            height=9,
            wrap='word',
            state='disabled'
        )
        self.events_box.pack(
            fill='both',
            expand=True
        )

    def append_text(self, text_box, text):
        text_box.configure(state='normal')
        text_box.insert('end', text + '\n')
        text_box.see('end')
        text_box.configure(state='disabled')

    def refresh_users(self):
        users = list_connected_clients()

        if users == self.previous_users:
            return

        self.previous_users = users

        for item in self.users_tree.get_children():
            self.users_tree.delete(item)

        for user in users:
            self.users_tree.insert(
                '',
                'end',
                values=(
                    user['display_name'],
                    '@' + user['username']
                )
            )

        self.count_text.set(f'Online: {len(users)}')

    def process_events(self):
        if self.closed:
            return

        for _ in range(100):
            try:
                event_type, text = ui_events.get_nowait()
            except queue.Empty:
                break

            if event_type == 'message':
                self.append_text(self.messages_box, text)

            elif event_type == 'event':
                self.append_text(self.events_box, text)

            elif event_type == 'status':
                self.status_text.set(text.capitalize())

                if text == 'stopped':
                    self.stop_button.configure(state='disabled')

        self.refresh_users()

        self.root.after(100, self.process_events)

    def on_stop(self):
        self.status_text.set('Parando...')
        self.stop_button.configure(state='disabled')
        stop_server()

    def on_close(self):
        self.closed = True
        stop_server()
        self.root.destroy()


def main():
    root = tk.Tk()
    ServerGUI(root)
    root.mainloop()


if __name__ == '__main__':
    main()
