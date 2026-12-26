import json
import os
import tempfile
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from main import AIChat, ProviderQuotaError, configuration, provider_token_count, telegram_command


class ChatRegressionTests(unittest.TestCase):
    def test_menu_network_failure_does_not_stop_polling(self):
        import requests
        chat = Mock()
        chat.store.rows.return_value = []
        chat.jobs = {}
        chat.bot.set_my_commands.side_effect = requests.Timeout()
        with patch('main.threading.Thread'), patch('builtins.print'):
            AIChat.run(chat)
        chat.bot.infinity_polling.assert_called_once()

    def test_config_error_offers_a_line_number_without_revealing_input(self):
        from main import ConfigurationError
        with tempfile.TemporaryDirectory() as temporary:
            config = Path(temporary) / 'config.json'
            with patch.dict(os.environ, {'AI_CHAT_CONFIG': str(config)}, clear=True):
                with self.assertRaisesRegex(ConfigurationError, 'config.example.json'):
                    configuration(interactive=False)
                config.write_text('{\n"telegram_token":"private-value",\n}', encoding='utf-8')
                # Python 3.13 points at the trailing comma, 3.12 at the closing brace.
                with self.assertRaises(json.JSONDecodeError) as parsed:
                    json.loads(config.read_text(encoding='utf-8'))
                expected = f'строка {parsed.exception.lineno}, столбец {parsed.exception.colno}'
                with self.assertRaisesRegex(ConfigurationError, expected) as problem:
                    configuration(interactive=False)
                self.assertNotIn('private-value', str(problem.exception))

    def test_offline_check_never_launches_the_bot_or_changes_the_database(self):
        from main import ConfigurationError, main
        with tempfile.TemporaryDirectory() as temporary:
            data = Path(temporary)
            config = data / 'config.json'
            token = '100:' + 'X' * 30
            config.write_text(json.dumps({'telegram_token': token, 'admin_ids': [42]}))
            env = {'AI_CHAT_CONFIG': str(config), 'AI_CHAT_DATA_DIR': temporary}
            with patch.dict(os.environ, env, clear=True), patch('sys.argv',['main.py','--check']), \
                    patch('main.AIChat') as bot, patch('builtins.print') as output:
                main()
                self.assertNotIn(token, str(output.call_args_list))
                self.assertFalse((data / 'bot.db').exists())
                (data / 'bot.db').write_bytes(b'existing')
                with self.assertRaisesRegex(ConfigurationError, 'secret.key'):
                    main()
                self.assertEqual((data / 'bot.db').read_bytes(), b'existing')
                self.assertFalse((data / 'secret.key').exists())
                bot.assert_not_called()

    def test_provider_errors_explain_how_to_recover(self):
        from main import api_error
        for code, hint in ((401,'Ключ'), (403,'права'), (404,'адрес'), (429,'лимиты'), (500,'позже')):
            self.assertIn(hint, api_error(code))

    def test_model_rates(self):
        rates = {}
        chat = SimpleNamespace(cfg={'prices': rates})
        panel = {'url': 'https://example.org'}
        def cost():
            return AIChat.price(chat, panel, 'model', 1000000, 0)
        self.assertIsNone(cost())
        rates['model'] = {'input': '2.5', 'output': 0}
        self.assertEqual(cost(), 2.5)
        for value in (True, 'NaN', 'inf', -1, None, [], 10**400):
            with self.subTest(value=value), self.assertRaisesRegex(ValueError, 'prices'):
                rates['https://example.org|model'] = {'input': 1, 'output': value}
                cost()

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

    def test_admin_ids_are_consistent_in_files_and_environment(self):
        from main import admin_ids
        self.assertEqual(admin_ids("12, 34, 56; 12"), [12, 34, 56])
        self.assertEqual(admin_ids(["12", 34]), [12, 34])
        for value in ([True], "12 34", [-1], [0], [1.5], [2**63], "4,invalid", {"1": True}):
            with self.subTest(value=value), self.assertRaisesRegex(ValueError, "Telegram ID"):
                admin_ids(value)

    def test_invalid_setup_preserves_settings(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            config = root / 'config.json'
            config.write_text('{}', encoding='utf-8')
            saved = root / 'settings.json'
            saved.write_text(json.dumps({'telegram_token': '123:' + 'T'*24, 'admin_ids': [1]}), encoding='utf-8')
            before = saved.read_bytes()
            with patch.dict(os.environ, AI_CHAT_CONFIG=str(config), AI_CHAT_DATA_DIR=temporary), \
                    patch('main.os.isatty', return_value=True), patch('main.getpass.getpass', return_value=''), \
                    patch('builtins.input', return_value='12 34'), self.assertRaises(ValueError):
                configuration(setup=True)
            self.assertEqual(saved.read_bytes(), before)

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


class FailoverTests(unittest.TestCase):
    def setUp(self):
        self.app = AIChat.__new__(AIChat)
        self.app.cfg = {'failover_priority': ['backup']}
        self.app.store = Mock()
        self.app.store.chat.return_value = {'id': 5, 'panel': 1, 'model': 'active'}
        self.app.store.available_panels.return_value = [{'id': 1}, {'id': 2}, {'id': 3}]
        self.app.require_subscription = Mock()
        self.app._generation_once = Mock()
        self.app.panel_models = Mock(side_effect=lambda uid, panel: {2: ['backup'], 3: ['active']}[panel['id']])
        self.job = SimpleNamespace(cancel=threading.Event())

    def test_primary_request_does_not_wait_for_other_catalogs(self):
        self.app.generation(1, self.job, 'Question')
        self.app._generation_once.assert_called_once()
        self.app.store.available_panels.assert_not_called()

    def test_quota_falls_back_to_same_model_before_priorities(self):
        self.app._generation_once.side_effect = [ProviderQuotaError(), ProviderQuotaError(), None]
        self.app.generation(1, self.job, 'Question')
        requested = [call.args[1] for call in self.app.store.write.call_args_list
                     if call.args[0].startswith('UPDATE chats ')]
        self.assertEqual(requested, [(1, 'active', 5, 1), (3, 'active', 5, 1), (2, 'backup', 5, 1)])
        self.assertEqual([call.args[1]['id'] for call in self.app.panel_models.call_args_list], [2, 3])

    def test_other_provider_errors_do_not_start_failover(self):
        self.app._generation_once.side_effect = ValueError('Provider returned an unknown error')
        with self.assertRaises(ValueError):
            self.app.generation(1, self.job, 'Question')
        self.app.store.available_panels.assert_not_called()


class ReplyTests(unittest.TestCase):
    def setUp(self):
        self.app = AIChat.__new__(AIChat)
        self.app.bot = Mock()
        self.app.bottom = Mock(return_value=None)
        self.app.menu_lock = threading.Lock()
        self.app.menu_ids = {}
        self.job = SimpleNamespace(cancel=threading.Event())

    def test_short_text_is_attached_to_the_first_file(self):
        self.app.send_reply(1, self.job, 'Готово **для тебя** <3', ['first.pdf', 'second.txt'])
        self.app.bot.send_message.assert_not_called()
        calls = self.app.bot.send_document.call_args_list
        self.assertEqual(calls[0].kwargs['caption'], 'Готово <b>для тебя</b> &lt;3')
        self.assertIsNone(calls[1].kwargs['caption'])

    def test_text_past_caption_limit_is_sent_in_full(self):
        text = '🙂' * 2050
        self.app.send_reply(1, self.job, text, ['file.pdf'])
        messages = [call.args[1] for call in self.app.bot.send_message.call_args_list]
        self.assertEqual(''.join(messages), text)
        self.assertTrue(all(len(item.encode('utf-16-le')) <= 8192 for item in messages))
        self.assertIsNone(self.app.bot.send_document.call_args.kwargs['caption'])

    def test_voice_caption_and_transcript_reach_the_same_request(self):
        self.app.cfg = {'transcription_backend': 'auto'}
        self.app.require_subscription = Mock()
        self.app.prepare_panel = Mock(return_value=True)
        self.app.download = Mock(return_value=b'fake audio')
        self.app.transcribe_api = Mock(side_effect=ValueError('Unavailable'))
        self.app.local_transcribe = Mock(return_value='Список покупок')
        self.app.route_input = Mock()
        message = SimpleNamespace(voice=SimpleNamespace(duration=20), audio=None, caption='Сделай PDF')
        self.app.transcribe(1, self.job, message)
        self.app.route_input.assert_called_once_with(1, self.job, 'Сделай PDF\n\nРасшифровка аудио:\nСписок покупок')
        self.app.bot.send_message.assert_not_called()

    def test_picture_file_with_no_extension_routes_by_mime_type(self):
        self.app.prepare_panel = Mock()
        self.app.download = Mock(return_value=b'fake picture')
        self.app.generation = Mock()
        message = SimpleNamespace(content_type='document', caption='Что на фото?',
                                  document=SimpleNamespace(file_name='upload', mime_type='image/png'))
        with patch('main.image_content', return_value=['image payload']) as image_content:
            self.app.attachment(1, self.job, message)
        image_content.assert_called_once_with(b'fake picture', 'Что на фото?')
        self.app.generation.assert_called_once_with(1, self.job, ['image payload'], fmt=None, notice='')

    def test_completed_model_reply_sends_text_with_the_requested_file(self):
        self.app.cfg = {'history_messages': 10, 'system_prompt': 'Test', 'max_output_tokens': 1024}
        self.app.require_subscription = Mock()
        self.app.store = Mock()
        self.app.store.chat.return_value = {'id': 5, 'title': 'Test', 'panel': 2, 'model': 'model'}
        self.app.store.panel.return_value = {'stream': False}
        self.app.store.history.return_value = []
        self.app.store.answer_style.return_value = 'balanced'
        self.app.price = Mock(return_value=None)
        self.app.reserve = Mock(return_value='reservation')
        self.app.charge = Mock()
        files = {'files': [{'name': 'result.txt', 'format': 'txt', 'content': 'Содержимое'}]}
        output = 'Вот файл.\n\n```ai-files\n' + json.dumps(files) + '\n```'
        response = Mock()
        response.iter_content.return_value = iter([json.dumps({'choices': [{'message': {'content': output}}]}).encode()])
        self.app.provider = Mock(return_value=Mock(request=Mock(return_value=response)))
        self.app._generation_once(1, self.job, 'Сделай TXT и поясни', fmt='txt')
        self.app.bot.send_message.assert_not_called()
        call = self.app.bot.send_document.call_args
        self.assertEqual(call.args[1].name, 'result.txt')
        self.assertEqual(call.kwargs['caption'], 'Вот файл.')
