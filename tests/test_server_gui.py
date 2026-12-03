import tkinter as tk
import unittest
from unittest.mock import patch

import server_gui


class ServerGUITests(unittest.TestCase):
    def test_log_keeps_only_recent_lines(self):
        try:
            root = tk.Tk()
        except tk.TclError as error:
            self.skipTest(f'Tk indisponível: {error}')
        root.withdraw()
        with patch('server_gui.start_server'), patch.object(server_gui, 'SERVER_LOG_LINE_LIMIT', 8):
            gui = server_gui.ServerGUI(root)
            try:
                for index in range(10):
                    gui.append_text(gui.events_box, f'Evento {index}')
                text = gui.events_box.get('1.0', 'end-1c')
                self.assertLessEqual(int(gui.events_box.index('end-1c').split('.')[0]), 8)
                self.assertIn('Evento 9', text)
                self.assertNotIn('Evento 0', text)
            finally:
                gui.on_close()
                gui.server_thread.join(timeout=5)


if __name__ == '__main__':
    unittest.main()
