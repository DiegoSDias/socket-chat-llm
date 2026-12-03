import io
import json
import unittest
from unittest.mock import patch

import bot


class BotResponseTests(unittest.TestCase):
    def test_name_remains_in_context_after_five_follow_up_questions(self):
        requests = []
        def response(request, **kwargs):
            requests.append(json.loads(request.data.decode('utf-8')))
            return io.BytesIO(b'{"message":{"content":"Resposta"}}')
        with patch.dict(bot.conversation_history, clear=True), \
                patch('bot.urllib.request.urlopen', side_effect=response):
            bot.ask_ollama(('diego', 'session'), 'Meu nome é Diego.')
            for index in range(5):
                bot.ask_ollama(('diego', 'session'), f'Pergunta {index + 1}')
            bot.ask_ollama(('diego', 'session'), 'Qual é meu nome?')
            self.assertTrue(any(message['content'] == 'Meu nome é Diego.'
                                for message in requests[-1]['messages']))
            bot.ask_ollama(('ana', 'other-session'), 'Qual é meu nome?')
            self.assertFalse(any(message['content'] == 'Meu nome é Diego.'
                                 for message in requests[-1]['messages']))

    def test_history_and_stored_sessions_are_bounded(self):
        def response(*args, **kwargs):
            return io.BytesIO(b'{"message":{"content":"Resposta"}}')
        with patch.object(bot, 'BOT_HISTORY_LIMIT', 2), \
                patch.object(bot, 'BOT_SESSION_HISTORY_LIMIT', 2), \
                patch.dict(bot.conversation_history, clear=True), \
                patch('bot.urllib.request.urlopen', side_effect=response):
            for index in range(3):
                bot.ask_ollama(('alice', 'first'), str(index))
            self.assertEqual(len(bot.conversation_history[('alice', 'first')]), 4)
            self.assertEqual(bot.conversation_history[('alice', 'first')][0]['content'], '1')
            bot.ask_ollama(('bob', 'second'), 'Outra pergunta')
            bot.ask_ollama(('carol', 'third'), 'Nova pergunta')
            self.assertEqual(len(bot.conversation_history), 2)
            self.assertNotIn(('alice', 'first'), bot.conversation_history)

    def test_unexpected_json_is_reported_as_an_invalid_response(self):
        for data in (None, [], {'message': None}, {'message': []}):
            with self.subTest(data=data):
                response = io.BytesIO(json.dumps(data).encode())
                with patch('bot.urllib.request.urlopen', return_value=response):
                    with self.assertRaises(ValueError):
                        bot.ask_ollama(('diego', 'session'), 'Pergunta')

    def test_answer_is_returned_with_limited_or_unlimited_history(self):
        for limit in (None, 5):
            with self.subTest(limit=limit):
                response = io.BytesIO(json.dumps({
                    'message': {'content': 'Resposta de teste'}
                }).encode())
                with patch.object(bot, 'BOT_HISTORY_LIMIT', limit), \
                        patch.dict(bot.conversation_history, clear=True), \
                        patch('bot.urllib.request.urlopen', return_value=response):
                    answer = bot.ask_ollama(('diego', 'session'), 'Pergunta')
                    self.assertEqual(answer, 'Resposta de teste')


if __name__ == '__main__':
    unittest.main()
