import io
import json
import unittest

from protocol import receive_json, send_json


class ProtocolLimitTests(unittest.TestCase):
    def test_oversized_incoming_frame_is_rejected(self):
        frame = json.dumps({'content': 'x' * 65536}) + '\n'
        with self.assertRaises(ValueError):
            receive_json(io.StringIO(frame))

    def test_frame_limit_counts_utf8_bytes(self):
        frame = json.dumps({'content': 'á' * 40000}, ensure_ascii=False) + '\n'
        with self.assertRaises(ValueError):
            receive_json(io.StringIO(frame))

    def test_oversized_outgoing_frame_is_not_sent(self):
        class Connection:
            def sendall(self, data):
                raise AssertionError('Oversized frame reached the socket')
        with self.assertRaises(ValueError):
            send_json(Connection(), {'content': 'x' * 65536})

    def test_several_messages_remain_separate(self):
        reader = io.StringIO('{"content":"Olá\\nmundo"}\n{"content":"Outra"}\n')
        self.assertEqual(receive_json(reader)['content'], 'Olá\nmundo')
        self.assertEqual(receive_json(reader)['content'], 'Outra')


if __name__ == '__main__':
    unittest.main()
