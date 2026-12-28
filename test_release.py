import ctypes
import json
import os
import queue
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

import app
import chrome_translate as chrome
from verification import run_checks
import network
import rename_ops
import test_review
from filenames import invalid_windows_name
from search_tools import SearchToolsWindow


class NameAndTransactionTests(unittest.TestCase):
    def setUp(self):
        test_review.FileSafetyTests.setUp(self)

    def test_windows_names_and_utf16_limit(self):
        for name in ('CON.txt', 'COM¹.zip', 'LPT².dat', 'NUL.backup.txt', 'bad?.txt', 'bad\x00.txt', 'bad.', 'bad ', 'a' * 256):
            self.assertIsNotNone(invalid_windows_name(name), name)
        for name in ('日本語 テスト 😀.txt', 'COM10.txt', 'a' * 255):
            self.assertIsNone(invalid_windows_name(name), name)
        self.assertIsNotNone(invalid_windows_name('😀' * 128))

    def test_duplicate_plan_rejected_before_mutation(self):
        a, b, _ = self.paths
        for plans in ([('x', a, b), ('x', b, a)], [('x', a, b), ('y', a, b)],
                      [('x', a, self.base / 'CON.txt')]):
            with self.assertRaises(rename_ops.RenameFailure):
                rename_ops.execute_renames(plans)
            self.assertEqual(a.read_text(), 'a')
            self.assertEqual(b.read_text(), 'b')

    def test_unicode_paths_and_large_batch(self):
        directory = self.base / '日本語 空白 😀'
        directory.mkdir()
        plans = []
        for n in range(100):
            source = directory / f'元の名前 {n}.txt'
            source.write_text(str(n))
            plans.append((str(n), source, directory / f'変更後 {n}.txt'))
        rename_ops.execute_renames(plans)
        self.assertEqual([p.read_text() for _, _, p in plans], [str(n) for n in range(100)])
        self.assertEqual(len(list(directory.iterdir())), 100)

    def test_destination_created_during_transaction_is_preserved(self):
        a, _, _ = self.paths
        target = self.base / 'new.txt'
        real_move = rename_ops.move_no_replace
        def conflict(source, destination):
            if destination == target:
                target.write_text('external')
            real_move(source, destination)
        with patch.object(rename_ops, 'move_no_replace', side_effect=conflict):
            with self.assertRaises(rename_ops.RenameFailure):
                rename_ops.execute_renames([('a', a, target)])
        self.assertEqual(a.read_text(), 'a')
        self.assertEqual(target.read_text(), 'external')

    def test_permission_failure_during_staging_restores_previous_file(self):
        a, b, _ = self.paths
        real_move = rename_ops.move_no_replace
        def fail(source, target):
            if source == b:
                raise PermissionError('injected denied access')
            real_move(source, target)
        with patch.object(rename_ops, 'move_no_replace', side_effect=fail):
            with self.assertRaises(rename_ops.RenameFailure) as caught:
                rename_ops.execute_renames([('a', a, self.base / 'x.txt'), ('b', b, self.base / 'y.txt')])
        self.assertFalse(caught.exception.recovery_errors)
        self.assertEqual(a.read_text(), 'a')
        self.assertEqual(b.read_text(), 'b')

    @unittest.skipUnless(os.name == 'nt', 'Windows sharing lock')
    def test_actual_windows_locked_file(self):
        kernel = ctypes.WinDLL('kernel32', use_last_error=True)
        kernel.CreateFileW.argtypes = [ctypes.c_wchar_p, ctypes.c_ulong, ctypes.c_ulong,
                                      ctypes.c_void_p, ctypes.c_ulong, ctypes.c_ulong, ctypes.c_void_p]
        kernel.CreateFileW.restype = ctypes.c_void_p
        kernel.CloseHandle.argtypes = [ctypes.c_void_p]
        a = self.paths[0]
        handle = kernel.CreateFileW(str(a), 0x80000000, 1, None, 3, 0x80, None)
        self.assertNotEqual(handle, ctypes.c_void_p(-1).value)
        try:
            with self.assertRaises(rename_ops.RenameFailure):
                rename_ops.execute_renames([('a', a, self.base / 'locked.txt')])
        finally:
            kernel.CloseHandle(handle)
        self.assertEqual(a.read_text(), 'a')


class NetworkTests(unittest.TestCase):
    def response(self, body=b'{"query":{"pages":[]}}', status=200):
        response = network.requests.Response()
        response.status_code = status
        response._content = body
        response._content_consumed = True
        response.encoding = 'utf-8'
        return response

    def test_timeout_redirect_policy_and_wikipedia_parser(self):
        with network.ServiceSession() as session:
            with patch.object(network.requests.Session, 'get', return_value=self.response()) as get:
                self.assertEqual(network.wikipedia_pages(session, {}), [])
                self.assertEqual(get.call_args.kwargs['timeout'], (5, 15))
                self.assertFalse(get.call_args.kwargs['allow_redirects'])

    def test_http_errors_redirects_and_timeouts(self):
        for status in (403, 429, 500, 503, 302):
            with self.subTest(status=status), network.ServiceSession() as session:
                response = self.response(status=status)
                if status == 302:
                    response.headers['Location'] = 'https://example.org'
                with patch.object(network.requests.Session, 'get', return_value=response):
                    with self.assertRaises((network.requests.RequestException, network.ServiceError)):
                        session.get(network.WIKIPEDIA_API_URL)
        with network.ServiceSession() as session:
            with patch.object(network.requests.Session, 'get', side_effect=network.requests.Timeout()):
                with self.assertRaises(network.requests.Timeout):
                    session.get(network.WIKIPEDIA_API_URL)

    def test_wikipedia_rejects_malformed_and_api_error_responses(self):
        for body in (b'not JSON', b'[]', b'{"error":{"code":"maxlag"}}',
                     b'{"query":[]}', b'{"query":{"pages":{}}}',
                     b'{"query":{"pages":[{"langlinks":[1]}]}}'):
            with self.subTest(body=body):
                session = MagicMock()
                session.get.return_value = self.response(body)
                with self.assertRaises(network.ServiceError):
                    network.wikipedia_pages(session, {})

    def test_rate_limit_and_cancellation_prevent_request(self):
        event = threading.Event()
        with network.ServiceSession(event) as session:
            with patch.object(network.time, 'monotonic', return_value=10), \
                 patch.object(event, 'wait', return_value=False) as wait, \
                 patch.object(network.requests.Session, 'get', return_value=self.response()):
                session.get(network.WIKIPEDIA_API_URL)
                session.get(network.WIKIPEDIA_API_URL)
                self.assertEqual(wait.call_args.args[0], 1.0)
            event.set()
            with patch.object(network.requests.Session, 'get') as get:
                with self.assertRaises(network.ServiceError):
                    session.get(network.WIKIPEDIA_API_URL)
                get.assert_not_called()

    def test_unexpected_host_is_rejected(self):
        with network.ServiceSession() as session, patch.object(network.requests.Session, 'get') as get:
            with self.assertRaises(network.ServiceError):
                session.get('https://example.org')
            get.assert_not_called()

    def test_oversized_response_is_rejected(self):
        with network.ServiceSession() as session:
            with patch.object(network.requests.Session, 'get', return_value=self.response(b'x' * 2_000_001)):
                with self.assertRaises(network.ServiceError):
                    session.get(network.WIKIPEDIA_API_URL)

    def test_loopback_bridge(self):
        with chrome.Job(["private name"]) as job, network.requests.Session() as session:
            job.timeout = 3
            session.trust_env = False
            headers = {"Origin": job.origin, "X-EasyRename": job.token}
            def request(path="/next", data=None, **changes):
                thread = threading.Thread(target=job.handle_request)
                thread.start()
                try:
                    if path == "/":
                        return session.get(job.origin, timeout=3)
                    return session.post(job.origin + path, json=data or {}, headers=headers | changes, timeout=3)
                finally:
                    thread.join(3)
            html = request("/").text
            self.assertNotIn("private name", html)
            self.assertNotIn(job.token, html)
            for change in [{"Host": "bad.invalid"}, {"Origin": "https://bad.invalid"}, {"X-EasyRename": ""}]:
                self.assertEqual(request(**change).status_code, 403)
            self.assertEqual(request().json()["text"], "private name")
            for index, value in [(1, "bad"), (False, "bad"), (0, None), (0, "a"*2049)]:
                self.assertEqual(request(data={"index": index, "value": value}).status_code, 400)
            self.assertFalse(job.results)
            self.assertIsNone(request(data={"index": 0, "value": "日本語"}).json()["text"])
            self.assertEqual(job.run(threading.Event()), {"private name": "日本語"})

    def test_chrome_unavailable_and_timeout(self):
        with patch.object(chrome, "chrome_path", return_value=None):
            with self.assertRaises(chrome.TranslationError):
                chrome.translate_in_chrome(["Title"], threading.Event())
        with chrome.Job(["Title"]) as job:
            job.deadline = 0
            with self.assertRaises(chrome.TranslationError):
                job.run(threading.Event())


class TranslationAndSearchTests(unittest.TestCase):
    def setUp(self):
        test_review.AppTests.setUp(self)

    def test_denied_consent_sends_nothing(self):
        self.ui.lookup_games.set(True)
        with patch.object(app.messagebox, 'askokcancel', return_value=False), patch.object(app, 'ServiceSession') as session:
            self.ui.translate_titles_to_japanese()
            self.assertFalse(self.ui.translation_in_progress)
            session.assert_not_called()

    def test_network_failure_keeps_names_and_allows_rename(self):
        targets = [(row, item.new_stem) for row, item in self.ui.items.items()]
        with patch.object(app, 'translate_in_chrome', return_value={}):
            self.ui._translate_worker(targets)
        _, translated, failures, error = self.ui.result_queue.get_nowait()
        self.ui._finish_translation(translated, failures, error)
        self.assertEqual(failures, 2)
        self.assertFalse(self.ui.translation_in_progress)
        self.assertEqual(self.ui.items[self.rows[0]].new_stem, 'First')
        self.ui.name_var.set('offline rename')
        with patch.object(app.messagebox, 'askyesno', return_value=True):
            self.ui.rename_files()
        self.assertTrue((self.base / 'offline rename.txt').exists())

    def test_repeated_titles_use_cache(self):
        with patch.object(self.ui, '_resolve_game_title_match', return_value=app.GameTitleMatch(True, 'ゲーム')) as lookup:
            self.ui._translate_worker([('a', 'Same'), ('b', 'Same')], True)
        self.assertEqual(lookup.call_count, 1)
        self.assertEqual(self.ui.result_queue.get_nowait()[1], {'a': 'ゲーム', 'b': 'ゲーム'})

    def test_wiki_failure_switches_to_local(self):
        with patch.object(self.ui, '_resolve_game_title_match', side_effect=network.requests.Timeout()) as lookup, \
             patch.object(app, 'translate_in_chrome', return_value={"Title 1": "題名１"}):
            self.ui._translate_worker([(str(n), f'Title {n}') for n in range(20)], True)
        self.assertEqual(lookup.call_count, 1)
        self.assertEqual(self.ui.result_queue.get_nowait()[0], "progress")
        _, translated, failures, warning = self.ui.result_queue.get_nowait()
        self.assertEqual((translated, failures), ({"1": "題名１"}, 19))
        self.assertIn("Wikipedia", warning)

    def test_local_only_deduplication(self):
        self.assertFalse(self.ui.lookup_games.get())
        with patch.object(app, 'ServiceSession') as session, \
             patch.object(app, 'translate_in_chrome', return_value={"Family photo": "家族写真"}) as translate:
            self.ui._translate_worker([("a", "Family_photo"), ("b", "Family.photo")])
            session.assert_not_called()
            translate.assert_called_once_with(["Family photo"], self.ui.translation_cancel)
        self.assertEqual(self.ui.result_queue.get_nowait()[1], {"a": "家族写真", "b": "家族写真"})

    def test_no_path_in_translation(self):
        self.ui.name_var.set("C:/private/file")
        with patch.object(app.messagebox, "showwarning") as warning, patch.object(app.threading, "Thread") as worker:
            self.ui.translate_titles_to_japanese()
            warning.assert_called_once()
            worker.assert_not_called()

    def test_self_check_is_isolated(self):
        with patch.object(network.requests.Session, "request") as request:
            report = run_checks(self.ui)
            request.assert_not_called()
        self.assertIn("全項目OK", report, report)
        self.assertNotIn(str(self.base), report)
        self.assertEqual([p.read_text() for p in self.paths], ["First", "Second"])

    def test_cancel_protects_partial_results(self):
        self.ui.translation_snapshot = {
            row: (item.source_path, item.new_stem) for row, item in self.ui.items.items()
        }
        self.ui.translation_cancel.set()
        self.ui._finish_translation({self.rows[0]: "変更後"}, 1, None)
        self.assertEqual(self.ui.items[self.rows[0]].new_stem, "First")

    def test_cancel_before_translation_sends_nothing(self):
        self.ui.translation_cancel.set()
        with patch.object(self.ui, '_resolve_game_title_match') as lookup:
            self.ui._translate_worker([('a', 'Title')])
        lookup.assert_not_called()
        self.assertEqual(self.ui.result_queue.get_nowait()[1], {})

    def test_normal_rename_sends_no_network_requests(self):
        self.ui.name_var.set('local only')
        with patch.object(network.requests.Session, 'request') as request, \
             patch.object(app.messagebox, 'askyesno', return_value=True):
            self.ui.rename_files()
        request.assert_not_called()
        self.assertTrue((self.base / 'local only.txt').exists())

    def test_unreadable_folder_is_not_treated_as_empty(self):
        self.ui.open_search_tools()
        search = self.ui.search_tools_window
        search.withdraw()
        with patch('search_tools.os.scandir', side_effect=PermissionError()):
            self.assertEqual(search._inspect_empty_folder(str(self.base)), ([], False))

    def test_duplicate_destination_and_existing_file_are_rejected(self):
        self.ui.items[self.rows[0]].new_stem = 'Second'
        self.assertTrue(self.ui._build_plan()[1])
        (self.base / 'exists.txt').write_text('external')
        self.ui.items[self.rows[0]].new_stem = 'exists'
        self.assertTrue(self.ui._build_plan()[1])
        self.assertEqual((self.base / 'exists.txt').read_text(), 'external')

    def test_drag_drop_unicode_path(self):
        path = self.base / '日本語 空白 😀.txt'
        path.write_text('test')
        event = type('Drop', (), {'data': self.root.tk.call('list', str(path))})()
        self.ui._handle_file_drop(event)
        self.assertIn(path, self.ui.path_index)
        self.assertTrue(self.ui.dragdrop_enabled)

    def test_search_duplicate_empty_extension_and_transfer(self):
        self.ui.open_search_tools()
        search = self.ui.search_tools_window
        search.withdraw()
        (self.base / 'copy.txt').write_text('First')
        (self.base / 'empty').mkdir()
        search._duplicate_search_worker([str(self.base)], True)
        events = []
        while not search.result_queue.empty():
            events.append(search.result_queue.get_nowait())
        groups = next(payload for kind, payload in events if kind == 'duplicate_done')
        self.assertEqual(len(groups), 1)
        self.assertEqual(len(groups[0][2]), 2)
        children, empty = search._inspect_empty_folder(str(self.base / 'empty'))
        self.assertTrue(empty)
        self.assertFalse(children)
        self.assertEqual(len(list(search._iter_files([str(self.base)], True))), 3)
        target = self.base / 'out'
        search._file_operation_worker([str(self.paths[0])], str(target), 'copy', False, [str(self.base)])
        self.assertEqual((target / 'First.txt').read_text(), 'First')
        search._file_operation_worker([str(self.paths[0])], str(target), 'move', False, [str(self.base)])
        self.assertFalse(self.paths[0].exists())
        self.assertEqual((target / 'First (1).txt').read_text(), 'First')


if __name__ == '__main__':
    unittest.main()
