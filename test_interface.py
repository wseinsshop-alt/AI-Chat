"""Navigation and reply tests with real SQLite and serialized Telegram controls."""
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from main import AIChat, DEFAULTS, Job, SHORTCUTS


class InterfaceTests(unittest.TestCase):
    def test_usage_charged_once_for_reservation_owner(self):
        self.store.write("INSERT INTO reservations VALUES('ticket',1,'2026-01-02',10,1.0)")
        def charge(uid):
            return self.app.charge(uid,'ticket','chat','demo',6,3,0.2,False)
        self.assertFalse(charge(2))
        self.assertTrue(charge(1))
        self.assertFalse(charge(1))
        self.assertEqual(self.store.rows('SELECT owner,day FROM usage'),[dict(owner=1,day='2026-01-02')])

    def test_backup_retention_keeps_newest_and_manual_files(self):
        folder=self.store.data/'backups'
        folder.mkdir(exist_ok=True)
        manual=folder/'private.enc'
        manual.write_bytes(b'owner file')
        previous=self.store.automatic_backup(keep=1,force=True)
        newest=self.store.automatic_backup(keep=1,force=True)
        self.assertFalse(previous.exists())
        self.assertTrue(self.store.decode_backup(newest.read_bytes()))
        self.assertTrue(manual.exists())

    def test_backup_matches_all_tables_with_unicode(self):
        self.connect()
        self.store.write("UPDATE panels SET token=?", (self.store.cipher.encrypt(b"mock").decode(),))
        self.store.write("UPDATE panels SET name=? WHERE owner=1", ('Чат "✨"\nтест',))
        payload = self.store.decode_backup(self.store.backup())
        for table in self.store.TABLES:
            self.assertEqual(payload[table], self.store.rows('SELECT * FROM ' + table))

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.bot = Mock()
        self.bot.send_message.return_value = SimpleNamespace(message_id=100)
        self.app = AIChat(dict(DEFAULTS, data_path=Path(tmp.name), telegram_token='123:example',
                               admin_ids=[1]), bot=self.bot)
        self.addCleanup(self.app.pool.shutdown)
        self.store = self.app.store
        self.app.gate(1)
        self.user = SimpleNamespace(id=1)

    def connect(self):
        pid = self.store.write('INSERT INTO panels(owner,name,url,token,model) VALUES(?,?,?,?,?)',
                               (1, 'API', 'https://example.org/v1', 'mock', 'model-a'))
        self.app.prepare_panel(1)
        return pid

    def send(self, text):
        message = SimpleNamespace(text=text, content_type='text', chat=SimpleNamespace(type='private', id=1),
                                  from_user=self.user, message_id=101)
        self.app.message(message)

    def tap(self, data, mid=100):
        self.app.callback(SimpleNamespace(id='callback', data=data, from_user=self.user,
                          message=SimpleNamespace(chat=SimpleNamespace(type='private'), message_id=mid)))

    def options(self):
        call = self.bot.method_calls[-1]
        markup = call.kwargs['reply_markup']
        rows = markup.to_dict()['inline_keyboard']
        return {b['callback_data']: b['text'] for row in rows for b in row}

    def test_setup_wizard_and_cancel(self):
        self.send('/start')
        self.assertIn('addpanel', self.options())
        self.tap('addpanel')
        self.assertIn('1 из 3', self.bot.edit_message_text.call_args.args[0])
        self.assertEqual(self.app.states[1]['step'], 'panel_name')
        self.send('Основная')
        self.assertEqual(self.app.states[1]['step'], 'panel_url')
        self.tap('home')
        self.assertNotIn(1, self.app.states)

    def test_setup_retry_back_and_help_do_not_save_a_key(self):
        import requests
        self.app.provider = Mock()
        lookup = self.app.provider.return_value.model_records
        lookup.side_effect = [requests.Timeout('hidden-detail'), [{'id': 'demo-chat'}]]
        self.send('/start')
        self.tap('providerhelp')
        self.assertIn('Base URL', self.bot.edit_message_text.call_args.args[0])
        self.tap('addpanel')
        self.tap('defaultname')
        self.assertEqual(self.app.states[1], {'step': 'panel_url', 'name': 'Основной'})
        with patch('main.public_host') as resolve:
            for bad in ('https://api.example.com/v1', 'https://provider.test/v1/models',
                        'https://provider.test/v1/chat/completions', 'ftp://provider.test'):
                self.send(bad)
                self.assertEqual(self.app.states[1]['step'], 'panel_url')
            resolve.assert_not_called()
            self.send('https://first.test/v1')
            self.send('/help')
            self.assertIn('changeurl', self.options())
            self.tap('changeurl')
            self.assertNotIn('url', self.app.states[1])
            self.send('https://second.test/v1')
        self.send('test-private-key')
        self.assertNotIn('hidden-detail', str(self.bot.method_calls))
        self.assertNotIn('test-private-key', str(self.bot.method_calls))
        self.assertEqual(self.app.states[1], {'step': 'panel_token', 'name': 'Основной',
                                              'url': 'https://second.test/v1'})
        self.assertIn('changeurl', self.options())
        self.assertEqual(self.store.rows('SELECT id FROM panels'), [])
        self.send('new-key')
        self.assertNotIn(1, self.app.states)
        self.assertIn('Список моделей получен', self.bot.send_message.call_args.args[1])
        self.assertEqual(self.store.panel(1)['url'], 'https://second.test/v1')
        self.assertEqual(self.store.chat(1)['model'], 'demo-chat')
        self.assertEqual(lookup.call_count, 2)

    def test_telegram_token_never_goes_to_provider(self):
        self.app.provider = Mock()
        self.app.launch = Mock()
        self.send('/start')
        self.tap('addpanel')
        self.tap('defaultname')
        with patch('main.public_host'):
            self.send('https://first.test/v1')
        self.send('123:example')
        self.assertEqual(self.app.states[1]['step'], 'panel_token')
        self.assertIn('токен Telegram', self.bot.send_message.call_args.args[1])
        self.app.provider.assert_not_called()
        self.bot.delete_message.assert_called_with(1, 101)
        self.send('/cancel')
        self.assertNotIn(1, self.app.states)
        self.connect()
        self.send('Вот мой токен 123:example')
        self.send('sk-' + 'X' * 24)
        self.app.launch.assert_not_called()

    def test_id_before_invitation_and_grant_workflow(self):
        pid = self.connect()
        self.user.id = 42
        self.send('/id')
        self.assertIn('42', self.bot.send_message.call_args.args[1])
        self.assertIsNone(self.store.user(42))
        self.user.id = 1
        self.send('☰ Меню')
        self.tap('admin')
        self.assertEqual(self.options()['panels'], 'Провайдеры')
        self.tap('friends')
        self.assertEqual(self.options()['addfriend'], 'Добавить по ID')
        self.tap('addfriend')
        self.send('42')
        self.tap('grant:42:7')
        self.assertEqual(self.options()['shares:42'], 'Провайдеры пользователя')
        self.user.id = 42
        self.send('/start')
        self.assertIn('checkaccess', self.options())
        self.assertNotIn('admin', self.options())
        self.user.id = 1
        self.tap('shares:42')
        self.tap(f'sharetoggle:42:{pid}:0')
        self.user.id = 42
        self.send('/start')
        self.assertEqual(self.store.panel(42)['id'], pid)
        self.assertIn('keyboard', json.loads(self.bot.send_message.call_args.kwargs['reply_markup'].to_json()))
        self.send('/help')
        self.assertIn('Мои чаты', self.options().values())
        self.assertNotIn('addpanel', self.options())
        self.tap('defaultname')
        self.assertNotIn(42, self.app.states)

    def test_provider_rejection_and_success_follow_only_the_models_endpoint(self):
        rejected = Mock(status_code=401)
        accepted = Mock(status_code=200)
        accepted.iter_content.return_value = [b'{"data":[{"id":"demo-chat"}]}']
        self.send('/start')
        self.tap('addpanel')
        self.tap('defaultname')
        with patch('main.public_host', return_value='192.0.2.1'), \
                patch('main.requests.Session.request', side_effect=[rejected, accepted]) as http:
            self.send('https://provider.test/v1/')
            self.send('fake-rejected')
            self.assertIn('HTTP 401', self.bot.send_message.call_args.args[1])
            self.assertNotIn('fake-rejected', str(self.bot.method_calls))
            self.assertFalse(self.store.available_panels(1))
            self.send('fake-accepted')
        self.assertEqual(self.store.chat(1)['model'], 'demo-chat')
        self.assertEqual([call.args for call in http.call_args_list],
                         [('GET', 'https://provider.test/v1/models')] * 2)
        self.assertNotIn('fake-accepted', str(self.bot.method_calls))
        self.assertNotIn('fake-accepted', self.store.panel(1)['token'])

    def test_api_diagnostic_has_navigation(self):
        pid = self.connect()
        self.app.provider = Mock()
        self.app.provider.return_value.models.return_value = ['demo-chat']
        self.send('☰ Меню')
        self.tap(f'check:{pid}')
        self.assertIn(f'panelcfg:{pid}', self.options())
        self.assertIn('resume', self.options())
        self.assertIn('/models', self.bot.edit_message_text.call_args.args[0])

    def test_shortcuts_and_in_place_menu(self):
        self.connect()
        self.send('/start')
        rows = json.loads(self.bot.send_message.call_args.kwargs['reply_markup'].to_json())['keyboard']
        self.assertEqual([len(r) for r in rows], [2, 2])
        self.assertEqual([b['text'] for r in rows for b in r], list(SHORTCUTS))
        self.send('☰ Меню')
        self.assertIn('settings', self.options())
        self.tap('settings')
        self.assertIn('styles', self.options())
        self.tap('styles')
        self.tap('style:short')
        self.assertEqual(self.store.answer_style(1), 'short')
        self.assertEqual(self.bot.send_message.call_count, 2)
        self.assertEqual(self.bot.edit_message_text.call_count, 3)
        self.bot.answer_callback_query.assert_called_with('callback')

    def test_legacy_keyboard_text_never_goes_to_a_model(self):
        self.connect()
        old = '🧠 Прежняя модель · API'
        self.store.write('INSERT INTO ui_sessions VALUES(?,?,?)', (1, json.dumps({old: 'choose:1:test'}), 0))
        self.app.launch = Mock()
        self.send(old)
        self.app.launch.assert_not_called()
        self.assertIn('keyboard', json.loads(self.bot.send_message.call_args.kwargs['reply_markup'].to_json()))

    def test_plain_question_without_provider_opens_setup(self):
        self.app.launch = Mock()
        self.send('Как начать?')
        self.app.launch.assert_not_called()
        self.assertIn('addpanel', self.options())

    def test_setup_connects_without_an_extra_model_request(self):
        self.app.provider = Mock()
        self.app.provider.return_value.model_records.return_value = [{'id': 'gpt-4o-mini'}]
        self.send('/start')
        self.tap('addpanel')
        self.send('Основная')
        with patch('main.public_host'):
            self.send('https://example.org/v1')
        self.send('dummy-for-tests')
        self.assertNotIn(1, self.app.states)
        self.assertEqual(self.store.chat(1)['model'], 'gpt-4o-mini')
        self.send('🧠 Модели')
        self.app.provider.return_value.models.assert_not_called()
        self.assertTrue(any(key.startswith('model:') for key in self.options()))

    def test_long_models_and_stale_catalog(self):
        pid = self.connect()
        long_model = 'provider/' + 'модель-' * 35
        self.app.panel_models = Mock(return_value=[long_model, 'model-a'])
        self.send('🧠 Модели')
        opts = self.options()
        self.assertTrue(all(len(key.encode()) <= 64 for key in opts))
        key = next(k for k, v in opts.items() if 'модель' in v)
        self.tap('refreshmodels')
        self.tap(key)
        self.assertEqual(self.store.chat(1)['model'], 'model-a')
        self.app.models(1)
        self.tap(next(k for k, v in self.options().items() if 'модель' in v))
        self.assertEqual(self.store.chat(1)['model'], long_model)
        self.assertEqual(self.store.chat(1)['panel'], pid)

    def test_empty_chat_reuse_search_and_resume(self):
        self.connect()
        self.send('✚ Новый чат')
        first = self.store.chat(1)['id']
        self.send('✚ Новый чат')
        self.assertEqual(first, self.store.chat(1)['id'])
        self.store.append(first, 'Куда поехать?', 'На Байкал')
        self.store.write('UPDATE chats SET title=? WHERE id=?', ('Отпуск', first))
        self.send('✚ Новый чат')
        second = self.store.chat(1)['id']
        self.assertNotEqual(first, second)
        self.send('💬 Чаты')
        self.tap('searchchat')
        self.send('отп')
        self.assertIn(f'chat:{first}', self.options())
        self.assertNotIn(f'chat:{second}', self.options())
        self.tap(f'chat:{first}')
        self.assertIn('На Байкал', self.bot.edit_message_text.call_args.args[0])
        self.assertEqual(self.store.user(1)['current_chat'], first)
        self.send('☰ Меню')
        self.tap(f'answer:{first}')
        self.assertIn(f'saveformats:{first}', self.options())

    def test_pins_and_private_message_search(self):
        self.connect()
        cid = self.store.chat(1)['id']
        self.store.append(cid, [{'type': 'text', 'text': 'Байкал 50%'},
                                {'type': 'image_url', 'image_url': {'url': 'hidden-payload'}}], 'Зима')
        current = self.store.new_chat(1)['id']
        self.app.chats(1)
        self.tap(f'chatcfg:{cid}')
        self.assertIn(f'pinchat:{cid}', self.options())
        self.tap(f'pinchat:{cid}')
        self.assertEqual(next(iter(self.options())), f'chat:{cid}')
        self.assertEqual(self.store.user(1)['current_chat'], current)
        self.assertEqual(self.store.find_chats(1, 'байКАЛ 50%')[0]['id'], cid)
        self.assertFalse(self.store.find_chats(1, 'hidden-payload'))
        self.assertFalse(self.store.find_chats(1, 'image_url'))
        self.tap(f'unpinchat:{cid}')
        self.assertFalse(self.store.find_chats(1, 'зима')[0]['pinned'])
        self.store.write("UPDATE chats SET owner=2 WHERE id=?", (cid,))
        self.assertFalse(self.store.find_chats(1, 'зима'))
        self.tap(f'pinchat:{cid}')
        self.assertFalse(self.store.one('SELECT pinned FROM chats WHERE id=?', (cid,))['pinned'])

    def test_reader_search_preserves_active_chat_and_never_uses_model(self):
        self.connect()
        target = self.store.chat(1)['id']
        self.store.append(target, 'Первый вопрос', 'Ответ с <БАЙКАЛ> & 90%_')
        for n in range(7):
            self.store.append(target, f'Вопрос {n}', f'Ответ {n}')
        current = self.store.new_chat(1)['id']
        self.app.launch = Mock()
        self.send('💬 Чаты')
        self.tap(f'chatcfg:{target}')
        self.assertIn(f'reader:{target}', self.options())
        self.tap(f'reader:{target}')
        self.assertIn(f'readpage:{target}:1', self.options())
        self.tap(f'readpage:{target}:1')
        self.assertIn(f'readpage:{target}:0', self.options())
        self.assertIn(f'readpage:{target}:2', self.options())
        self.tap(f'findmsg:{target}')
        self.send('байКАЛ> & 90%_')
        results = [key for key in self.options() if key.startswith('msg:')]
        self.assertEqual(len(results), 1)
        self.tap(results[0])
        self.assertIn('&lt;БАЙКАЛ&gt; &amp; 90%_', self.bot.edit_message_text.call_args.args[0])
        self.tap(next(key for key in self.options() if key.startswith('msgtxt:')))
        doc = self.bot.send_document.call_args.args[1]
        self.assertEqual(doc.getvalue().decode(), 'Ответ с <БАЙКАЛ> & 90%_')
        self.tap(f'readpage:{target}:0')
        self.assertIn('найдено 1', self.bot.edit_message_text.call_args.args[0])
        self.tap(f'reader:{target}')
        self.assertIn(f'readpage:{target}:1', self.options())
        self.assertEqual(self.store.user(1)['current_chat'], current)
        self.app.launch.assert_not_called()

    def test_reader_redacts_attachments_and_exports_large_transcripts_in_order(self):
        self.connect()
        cid = self.store.chat(1)['id']
        self.store.append(cid, [{'type': 'image_url', 'image_url': {'url': 'private-payload'}},
                                {'type': 'text', 'text': 'Заголовок'},
                                {'type': 'text', 'text': 'Описание'}], 'Я' * 80000)
        self.store.append(cid, [], 'Б' * 65000)
        self.app.chats(1)
        self.tap(f'findmsg:{cid}')
        self.send('private-payload')
        self.assertFalse(any(key.startswith('msg:') for key in self.options()))
        self.tap(f'history:{cid}')
        data = self.bot.send_document.call_args.args[1].getvalue().decode()
        self.assertIn('Заголовок\nОписание', data)
        self.assertLess(data.index('Заголовок'), data.index('Я' * 20))
        self.assertTrue(data.endswith('Б' * 65000))
        self.assertNotIn('private-payload', data)

    def test_reader_rechecks_message_owner_chat_and_revoked_access(self):
        panel = self.connect()
        first = self.store.chat(1)['id']
        self.store.append(first, 'A', 'private answer')
        mid = self.store.one('SELECT MAX(id) AS mid FROM messages')['mid']
        second = self.store.new_chat(1)['id']
        self.app.chats(1)
        self.tap(f'msgtxt:{second}:{mid}')
        self.store.write('UPDATE chats SET owner=22 WHERE id=?', (first,))
        self.tap(f'msgtxt:{first}:{mid}')
        self.tap(f'reader:{first}')
        self.store.write('UPDATE chats SET owner=1 WHERE id=?', (first,))
        self.store.write('UPDATE panels SET owner=22 WHERE id=?', (panel,))
        self.tap(f'msg:{first}:{mid}:0:0')
        self.tap(f'msgtxt:{first}:{mid}')
        self.bot.send_document.assert_not_called()
        self.assertNotIn('private answer', str(self.bot.method_calls))

    def test_reading_pages_keep_html_and_unicode_without_truncation(self):
        from main import reading_pages
        import html

        original = '👩‍💻 & <1> "😀"\n' * 530 + 'д' * 4600
        parts = list(reading_pages(original))
        self.assertEqual(''.join(parts), original)
        self.assertTrue(all(0 < len(html.escape(p).encode('utf-16-le')) <= 6900 for p in parts))
        self.connect()
        cid = self.store.chat(1)['id']
        self.store.append(cid, 'Вопрос', original)
        self.send('☰ Меню')
        self.tap(f'reader:{cid}')
        self.tap(next(key for key in self.options() if key.startswith('msg:')))
        for page, part in enumerate(parts):
            text = self.bot.edit_message_text.call_args.args[0]
            self.assertEqual(html.unescape(text.split('\n\n', 1)[1]), part)
            self.assertLessEqual(len(text.encode('utf-16-le')), 8000)
            if page < len(parts) - 1:
                self.tap(next(k for k, label in self.options().items() if label == 'Далее ›'))

    def test_reader_empty_search_cancel_stale_and_trimmed_message(self):
        self.connect()
        cid = self.store.chat(1)['id']
        self.send('☰ Меню')
        self.tap(f'reader:{cid}')
        self.assertIn('пока нет', self.bot.edit_message_text.call_args.args[0])
        self.store.append(cid, 'one', 'two')
        self.tap(f'findmsg:{cid}')
        self.send('x' * 101)
        self.assertEqual(self.app.states[1]['step'], 'findmsg')
        self.tap(f'readpage:{cid}:0')
        self.assertNotIn(1, self.app.states)
        key = next(k for k in self.options() if k.startswith('msg:'))
        self.store.write('DELETE FROM messages WHERE chat=?', (cid,))
        self.tap(key)
        self.assertIn('недоступно', self.bot.send_message.call_args.args[1])
        self.tap(f'msg:{cid}:1:0:1', 42)
        self.assertIn('старое меню', self.bot.send_message.call_args.args[1])

    def test_stale_menu_does_not_change_active_chat(self):
        self.connect()
        old = self.store.chat(1)['id']
        current = self.store.new_chat(1)['id']
        self.send('💬 Чаты')
        self.tap(f'chat:{old}', 99)
        self.assertEqual(self.store.user(1)['current_chat'], current)

    def test_stop_matches_only_one_job(self):
        self.app.pool.submit = Mock()
        self.app.launch(1, Mock())
        job = self.app.jobs[1]
        self.assertIn('stop:'+job.token, self.options())
        self.tap('stop:previous')
        self.assertFalse(job.cancel.is_set())
        self.tap('stop:'+job.token)
        self.assertTrue(job.cancel.is_set())
        self.app.pool.submit.call_args.args[0]()
        self.assertNotIn(1, self.app.jobs)
        self.bot.delete_message.assert_called_with(1, 100)

    def test_preview_has_no_attachment_payload(self):
        job = Job(status_id=17)
        with patch('main.time.monotonic', return_value=33):
            self.app.preview(1, job, 'Текст\n' + chr(96)*3 + 'ai-files\n{"name":"secret.txt"}', None)
            self.app.preview(1, job, 'Второе обновление', None)
        self.bot.edit_message_text.assert_called_once()
        self.assertEqual(self.bot.edit_message_text.call_args.args[0], 'Текст …')

    def test_code_and_headings_survive_telegram_splitting(self):
        fence = chr(96) * 3
        text = '## Тема\n- **пример**\n' + fence + 'python\n' + 'if a < b:\n' * 1500 + fence
        parts = list(self.app.reply_parts(text))
        self.assertIn('<b>Тема</b>\n• <b>пример</b>', parts[0])
        self.assertGreater(len(parts), 1)
        self.assertEqual(sum(p.count('if a &lt; b:') for p in parts), 1500)
        self.assertTrue(all(p.count('<pre>') == p.count('</pre>') for p in parts))

    def test_no_admin_menu_for_regular_user(self):
        self.app.admins.clear()
        self.send('/start')
        self.assertNotIn('admin', self.options())
        self.tap('database')
        self.assertIn('администратора', self.bot.send_message.call_args.args[1])
