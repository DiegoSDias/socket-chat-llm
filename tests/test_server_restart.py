import socket
import threading
import time
import unittest
from unittest.mock import patch

import server
from protocol import create_message, send_json, receive_json


class ServerRestartTests(unittest.TestCase):
    def test_unidentified_connection_times_out(self):
        with socket.socket() as probe:
            probe.bind(('127.0.0.1', 0))
            port = probe.getsockname()[1]
        with patch.object(server, 'PORT', port), \
                patch.object(server, 'TLS_ENABLED', False), \
                patch.object(server, 'IDENTIFICATION_TIMEOUT', .1):
            while not server.ui_events.empty():
                server.ui_events.get_nowait()
            listener = threading.Thread(target=server.start_server, daemon=True)
            listener.start()
            try:
                deadline = time.monotonic() + 5
                while server.ui_events.get(timeout=max(.01, deadline - time.monotonic())) != ('status', 'Rodando'):
                    pass
                with socket.create_connection(('127.0.0.1', port), timeout=3) as connection:
                    self.assertEqual(connection.recv(1), b'')
            finally:
                server.stop_server()
                listener.join(timeout=5)
            self.assertEqual(server.active_connections, set())

    def test_stop_cleans_up_sessions_before_restarting_on_same_port(self):
        with socket.socket() as probe:
            probe.bind(('127.0.0.1', 0))
            port = probe.getsockname()[1]

        with patch.object(server, 'PORT', port), \
                patch.object(server, 'TLS_ENABLED', False):
            for _ in range(2):
                while not server.ui_events.empty():
                    server.ui_events.get_nowait()
                listener = threading.Thread(target=server.start_server, daemon=True)
                listener.start()
                connection = None
                reader = None
                try:
                    deadline = time.monotonic() + 5
                    while True:
                        event = server.ui_events.get(timeout=max(.01, deadline - time.monotonic()))
                        if event == ('status', 'Rodando'):
                            break
                    if hasattr(socket, 'SO_EXCLUSIVEADDRUSE'):
                        with socket.socket() as other:
                            other.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                            with self.assertRaises(OSError):
                                other.bind(('127.0.0.1', port))
                                other.listen()
                    connection = socket.create_connection(('127.0.0.1', port), timeout=3)
                    reader = connection.makefile('r', encoding='utf-8')
                    send_json(connection, create_message('identification', 'alice', 'server', {
                        'display_name': 'Alice', 'role': 'human'
                    }))
                    self.assertEqual(receive_json(reader)['message_type'], 'confirmation')
                    send_json(connection, create_message('list_users', 'alice', 'server', ''))
                    self.assertEqual(receive_json(reader)['content'][0]['username'], 'alice')
                    server.stop_server()
                    listener.join(timeout=5)
                    self.assertFalse(listener.is_alive(), 'Server did not finish stopping')
                    self.assertIsNone(receive_json(reader))
                    self.assertEqual(server.list_connected_clients(), [])
                    self.assertEqual(server.active_connections, set())
                    self.assertEqual(server.pending_bot_requests, {})
                finally:
                    server.stop_server()
                    if reader is not None:
                        reader.close()
                    if connection is not None:
                        connection.close()
                    listener.join(timeout=5)


if __name__ == '__main__':
    unittest.main()
