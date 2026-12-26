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
