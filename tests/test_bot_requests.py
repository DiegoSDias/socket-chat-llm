import json
import unittest
from unittest.mock import patch

import server
from protocol import create_message


class Connection:
    def __init__(self):
        self.messages = []

    def sendall(self, data):
        self.messages.append(json.loads(data))


class BotRequestTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(server.connected_clients, clear=True))
        self.enterContext(patch.dict(server.pending_bot_requests, clear=True))
        self.enterContext(patch('server.publish_event'))
        self.alice, self.bob, self.bot = Connection(), Connection(), Connection()
        for name, connection in [('alice', self.alice), ('bob', self.bob), ('bot', self.bot)]:
            server.register_client(name, name, connection, 'bot' if name == 'bot' else 'human')
            server.mark_client_ready(name, connection)

    def ask(self, name, connection, request_id):
        server.forward_bot_request(connection, name, name,
                                   create_message('message', name, 'bot', 'Pergunta', request_id))

    def test_one_user_does_not_take_all_pending_slots(self):
        self.ask('alice', self.alice, 'first')
        self.ask('alice', self.alice, 'second')
        self.assertEqual(self.alice.messages[-1]['message_type'], 'error')
        self.ask('bob', self.bob, 'third')
        self.assertEqual(len(server.pending_bot_requests), 2)
        self.assertEqual(len(self.bot.messages), 2)

    def test_oversized_server_response_does_not_raise_in_listener(self):
        message = create_message('error', 'server', 'alice', 'x' * 65536)
        self.assertFalse(server.send_to_client('alice', message))
        self.assertEqual(self.alice.messages, [])

    def test_oversized_private_message_is_not_forwarded(self):
        server.handle_chat_message(self.alice, 'alice', 'Alice',
                                   create_message('message', 'alice', 'bob', 'x' * 4001))
        self.assertEqual(self.alice.messages[-1]['message_type'], 'error')
        self.assertEqual(self.bob.messages, [])

    def test_oversized_question_does_not_take_a_pending_slot(self):
        server.forward_bot_request(self.alice, 'alice', 'Alice',
                                   create_message('message', 'alice', 'bot', 'x' * 2001))
        self.assertEqual(self.alice.messages[-1]['message_type'], 'error')
        self.assertEqual(self.bot.messages, [])
        self.assertEqual(server.pending_bot_requests, {})

    def test_expired_request_releases_the_user_slot(self):
        with patch('time.monotonic', return_value=0):
            self.ask('alice', self.alice, 'expired')
        with patch('time.monotonic', return_value=10000):
            self.ask('alice', self.alice, 'new')
        self.assertEqual(len(server.pending_bot_requests), 1)
        errors = [message for message in self.alice.messages if message['message_type'] == 'error']
        self.assertEqual(errors[0]['request_id'], 'expired')

    def test_late_answer_is_not_delivered_after_expiration(self):
        with patch('time.monotonic', return_value=0):
            self.ask('alice', self.alice, 'expired')
        response = create_message('message', 'bot', 'alice', 'Resposta atrasada', 'expired')
        response['recipient_session_id'] = server.connected_clients['alice']['session_id']
        with patch('time.monotonic', return_value=10000):
            server.forward_bot_response(self.bot, 'bot', 'Bot', response)
        self.assertFalse(any(message['message_type'] == 'message' for message in self.alice.messages))
        self.assertEqual(server.pending_bot_requests, {})


if __name__ == '__main__':
    unittest.main()
