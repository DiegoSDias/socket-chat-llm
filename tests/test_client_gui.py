import gc
import socket
import threading
import time
import tkinter as tk
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import client
import client_gui
import server


class ClientGUITests(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as error:
            self.skipTest(f'Tk indisponível: {error}')
        self.root.withdraw()
        self.callback_errors = []
        self.root.report_callback_exception = lambda *args: self.callback_errors.append(args[1])
        self.clients = []
        with socket.socket() as probe:
            probe.bind(('127.0.0.1', 0))
            port = probe.getsockname()[1]
        self.enterContext(patch.object(server, 'PORT', port))
        self.enterContext(patch.object(client, 'PORT', port))
        self.enterContext(patch.object(server, 'TLS_ENABLED', False))
        self.enterContext(patch.object(client, 'TLS_ENABLED', False))
        self.enterContext(patch.object(client_gui, 'TLS_ENABLED', False))
        self.enterContext(patch('server.publish_event', side_effect=lambda kind, text: server.ui_events.put((kind, text))))
        while not server.ui_events.empty():
            server.ui_events.get_nowait()
        self.listener = threading.Thread(target=server.start_server, daemon=True)
        self.listener.start()
        deadline = time.monotonic() + 5
        while server.ui_events.get(timeout=max(.01, deadline - time.monotonic())) != ('status', 'Rodando'):
            pass
        self.alice = self.make_client('alice')
        self.alice.connect()
        self.wait_for(lambda: self.alice.connection is not None)

    def tearDown(self):
        for gui in self.clients:
            gui.on_close()
        server.stop_server()
        self.listener.join(timeout=5)
        for thread in threading.enumerate():
            if thread.name in ('client-connection', 'client-sender'):
                thread.join(timeout=5)
        self.clients.clear()
        self.alice = None
        del gui
        gc.collect()
        self.root.destroy()

    def wait_for(self, predicate):
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            self.root.update()
            if self.callback_errors:
                raise self.callback_errors[-1]
            if predicate():
                return
            time.sleep(.01)
        self.fail('A interface não atingiu o estado esperado.')

    def make_client(self, username):
        window = tk.Toplevel(self.root)
        window.withdraw()
        gui = client_gui.ClientGUI(window)
        gui.display_entry.insert(0, username)
        gui.username_entry.insert(0, username)
        self.clients.append(gui)
        return gui

    def fill(self, text):
        self.alice.message_input.delete('1.0', 'end')
        self.alice.message_input.insert('1.0', text)
        self.root.update()

    def test_duplicate_login_does_not_disconnect_original(self):
        original = self.alice.connection
        other = self.make_client('alice')
        other.connect()
        self.wait_for(lambda: str(other.connect_button['state']) == 'normal')
        self.assertIs(self.alice.connection, original)
        self.assertIsNone(other.connection)
        self.assertEqual(other.status.get(), 'Não conectado')
        self.assertIn('Nome de usuário já está em uso', other.feedback.get())

    def test_reconnect_with_draft_enables_send(self):
        self.fill('Rascunho preservado.')
        self.alice.disconnect()
        self.wait_for(lambda: self.alice.connection is None)
        self.alice.connect()
        self.wait_for(lambda: self.alice.connection is not None)
        self.assertEqual(self.alice.message_input.get('1.0', 'end-1c'), 'Rascunho preservado.')
        self.assertEqual(str(self.alice.send_button['state']), 'normal')

    def test_reserved_public_alias_is_not_shown_as_private(self):
        self.fill('@all Mensagem privada')
        self.assertEqual(str(self.alice.send_button['state']), 'disabled')
        self.assertNotIn('privado', self.alice.destination.get())

    def test_rejected_message_is_marked_failed(self):
        self.fill('@naoexiste Mensagem privada')
        self.alice.on_send()
        self.wait_for(lambda: not self.alice.pending)
        self.assertEqual(self.alice.histories['naoexiste'][0][3], 'failed')

    def test_successful_message_is_confirmed(self):
        self.fill('Mensagem pública')
        self.alice.on_send()
        self.wait_for(lambda: not self.alice.pending)
        self.assertEqual(self.alice.histories['all'][-1][3], 'own')

    def test_history_is_bounded(self):
        with patch.object(client_gui, 'CHAT_HISTORY_LIMIT', 3, create=True):
            for index in range(5):
                self.alice.add_message('bruno', 'Bruno', str(index))
        self.assertEqual(len(self.alice.histories['bruno']), 3)
        self.assertEqual(self.alice.histories['bruno'][0][1], '2')

    def test_slash_shows_available_commands(self):
        self.fill('/')
        self.assertTrue(self.alice.command_list.grid_info())
        options = self.alice.command_list.get(0, 'end')
        self.assertEqual(len(options), 2)
        self.assertTrue(options[0].startswith('/users'))
        self.assertTrue(options[1].startswith('/exit'))

    def test_command_suggestions_follow_the_prefix(self):
        self.fill('/u')
        self.assertEqual(self.alice.command_list.size(), 1)
        self.assertTrue(self.alice.command_list.get(0).startswith('/users'))

    def test_selecting_exit_does_not_disconnect_until_sent(self):
        self.fill('/e')
        connection = self.alice.connection
        self.alice.complete_command()
        self.assertEqual(self.alice.message_input.get('1.0', 'end-1c'), '/exit ')
        self.assertFalse(self.alice.command_list.grid_info())
        self.assertIs(self.alice.connection, connection)
        self.alice.on_enter(SimpleNamespace(state=0))
        self.wait_for(lambda: self.alice.connection is None)

    def test_arrows_choose_a_command_and_escape_preserves_text(self):
        self.fill('/')
        self.alice.move_command_selection(SimpleNamespace(keysym='Down'))
        self.assertEqual(self.alice.command_list.curselection(), (1,))
        self.alice.hide_command_suggestions()
        self.assertFalse(self.alice.command_list.grid_info())
        self.assertEqual(self.alice.message_input.get('1.0', 'end-1c'), '/')

    def test_normal_message_does_not_show_command_suggestions(self):
        self.fill('Você pode usar /users.')
        self.assertFalse(self.alice.command_list.grid_info())


if __name__ == '__main__':
    unittest.main()
