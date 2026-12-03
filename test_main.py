import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from main import configuration, provider_token_count, telegram_command


class ChatRegressionTests(unittest.TestCase):
    def test_paths_and_start_links(self):
        self.assertEqual(telegram_command('/etc/nginx/nginx.conf вопрос'), ('', ''))
        self.assertEqual(telegram_command('\u200b /START@Example_bot invite'), ('/start', 'invite'))
        self.assertEqual(telegram_command('/help'), ('/help', ''))

    def test_partial_or_malformed_token_counts(self):
        fields = ('prompt_tokens', 'input_tokens')
        for value in (None, [], {'prompt_tokens': None}, {'prompt_tokens': -1}, {'prompt_tokens': True}):
            with self.subTest(value=value):
                self.assertIsNone(provider_token_count(value, *fields))
        self.assertEqual(provider_token_count({'prompt_tokens': None, 'input_tokens': '15'}, *fields), 15)
        self.assertEqual(provider_token_count({'prompt_tokens': 0}, *fields), 0)

    def test_credential_rotation_and_overrides(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            config = root / 'config.json'
            config.write_text(json.dumps({'telegram_token': 'legacy', 'admin_ids': [1]}), encoding='utf-8')
            sandbox = {k: v for k, v in os.environ.items() if not k.startswith('AI_CHAT_')}
            sandbox.update(AI_CHAT_CONFIG=str(config), AI_CHAT_DATA_DIR=str(root / 'data'))
            token = '123:' + 'T' * 24
            with patch.dict(os.environ, sandbox, clear=True):
                self.assertEqual(configuration()['telegram_token'], 'legacy')
                with patch('main.os.isatty', return_value=True), patch('main.getpass.getpass', return_value=token), patch('builtins.input', return_value='2'):
                    configuration(setup=True)
                saved = configuration()
                self.assertEqual((saved['telegram_token'], saved['admin_ids']), (token, [2]))
                with patch.dict(os.environ, AI_CHAT_TOKEN='override', AI_CHAT_ADMIN_IDS='3'):
                    explicit = configuration()
                    self.assertEqual((explicit['telegram_token'], explicit['admin_ids']), ('override', [3]))
