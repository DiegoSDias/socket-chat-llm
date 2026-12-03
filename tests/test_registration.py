
import socket
import threading
import unittest

from server import (
    connected_clients,
    clients_lock,
    register_client,
    unregister_client
)


class RegistrationTests(unittest.TestCase):

    def test_duplicate_username(self):
        results = []
        results_lock = threading.Lock()
        start_event = threading.Event()
        attempts_finished = threading.Barrier(2)

        def attempt_registration():
            with socket.socket() as connection:
                start_event.wait()

                registered = register_client(
                    'diego',
                    'Diego Santos',
                    connection
                )

                with results_lock:
                    results.append(registered)

                attempts_finished.wait(timeout=5)
                if registered:
                    unregister_client('diego', connection)

        threads = [
            threading.Thread(target=attempt_registration)
            for _ in range(2)
        ]

        for thread in threads:
            thread.start()

        start_event.set()

        for thread in threads:
            thread.join()

        self.assertEqual(results.count(True), 1)
        self.assertEqual(results.count(False), 1)


if __name__ == '__main__':
    unittest.main()
