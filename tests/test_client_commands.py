import unittest

from client import prepare_message


class ClientCommandTests(unittest.TestCase):
    def test_reserved_mentions_are_not_accepted_as_private(self):
        for recipient in ('all', 'ALL', 'server'):
            with self.subTest(recipient=recipient), self.assertRaises(ValueError):
                prepare_message('diego', f'@{recipient} Mensagem privada')

    def test_oversized_text_is_rejected(self):
        with self.assertRaises(ValueError):
            prepare_message('diego', 'x' * 4001)
        with self.assertRaises(ValueError):
            prepare_message('diego', '@bot ' + 'x' * 2001)

    def test_plain_text_is_public(self):
        message = prepare_message('diego', 'Olá, pessoal!')
        self.assertEqual(message['recipient'], 'all')
        self.assertEqual(message['content'], 'Olá, pessoal!')

    def test_mentions_choose_the_recipient(self):
        for target in ('ana', 'bot'):
            with self.subTest(target=target):
                message = prepare_message('diego', f'@{target} Olá!')
                self.assertEqual(message['recipient'], target)
                self.assertEqual(message['content'], 'Olá!')

    def test_incomplete_mention_does_not_become_public(self):
        for text in ('@', '@ mensagem', '@ana', '@ana   '):
            with self.subTest(text=text), self.assertRaises(ValueError):
                prepare_message('diego', text)


if __name__ == '__main__':
    unittest.main()
