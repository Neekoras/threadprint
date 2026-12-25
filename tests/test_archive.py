import contextlib
import errno
import importlib.util
import io
import json
import os
from pathlib import Path
import re
import sqlite3
import stat
import subprocess
import sys
import tempfile
import unittest
from unittest import mock
import zipfile
from zoneinfo import ZoneInfo
from fiction import create


SITE = Path(__file__).resolve().parents[1] / 'site'
SPEC = importlib.util.spec_from_file_location('threadprint_exporter', SITE / 'wrapped.py')
wrapped = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(wrapped)


class ArchiveTests(unittest.TestCase):
    def test_run_at_local_midnight_keeps_prior_prompt_attribution(self):
        folder = self.root / 'boundary'
        create(folder, 2)
        with contextlib.closing(sqlite3.connect(folder / 'statev2.sqlite')) as db:
            db.execute("UPDATE orchestration_v2_projection_messages SET created_at = CASE run_id "
                       "WHEN 1 THEN '2026-01-01T04:59:59Z' ELSE '2026-01-01T05:01:00Z' END")
            db.execute("UPDATE orchestration_v2_projection_runs SET requested_at = CASE run_id "
                       "WHEN 1 THEN '2026-01-01T05:00:00Z' ELSE '2026-01-01T05:01:01Z' END")
            db.commit()
            result = wrapped.collect(db, 2026, ZoneInfo('America/New_York'), False)
            self.assertEqual(result['days'], {'2026-01-01': 1})
            self.assertEqual([result['counts'][key] for key in ('prompts', 'runs', 'personalRuns', 'switches')],
                             [1, 2, 2, 1])

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.db = self.root / 'synthetic-history.sqlite'
        self.home = self.root / 'isolated-t3'
        self.home.mkdir()
        self.output = self.root / 'outputs'
        self.output.mkdir()
        with contextlib.closing(sqlite3.connect(self.db)) as db, db:
            db.executescript('''
                CREATE TABLE projection_threads (
                    thread_id, project_id, created_at, settled_override, archived_at,
                    pinned_at, worktree_path, deleted_at
                );
                CREATE TABLE projection_turns (
                    turn_id, thread_id, state, requested_at, started_at, completed_at
                );
                INSERT INTO projection_threads VALUES (
                    'demo-thread', 'demo-project', '2026-06-01T12:00:00Z',
                    NULL, NULL, NULL, NULL, NULL
                );
                INSERT INTO projection_turns VALUES (
                    'demo-turn', 'demo-thread', 'completed', '2026-06-01T12:00:01Z',
                    '2026-06-01T12:00:02Z', '2026-06-01T12:00:04Z'
                );
            ''')

    def args(self, *args, year=2026, story=True):
        options = ['--db', str(self.db), '--year', str(year)]
        if story:
            options.extend(['--story', str(SITE / 'index.html')])
        return options + list(args)

    def run_cli(self, *args, **kwargs):
        return subprocess.run(
            [sys.executable, str(SITE / 'wrapped.py'), *self.args(*args, **kwargs)],
            cwd=self.output, env={**os.environ, 'T3_HOME': str(self.home), 'TZ': 'UTC'},
            capture_output=True, text=True,
        )

    def run_injected_failure(self, *args, code=2):
        argv = ['wrapped.py', *self.args('--zip', *args)]
        stdout, stderr = io.StringIO(), io.StringIO()
        with mock.patch.dict(os.environ, {'T3_HOME': str(self.home)}), mock.patch.object(sys, 'argv', argv):
            with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
                with self.assertRaises(SystemExit) as exc:
                    wrapped.main()
        self.assertEqual(exc.exception.code, code)
        self.assertEqual(stdout.getvalue(), '')
        self.assertNotIn(str(self.root), stderr.getvalue())
        return stderr.getvalue()

    def assert_archive(self, stem):
        paths = [self.output / (stem + ext) for ext in ('.json', '.html', '.zip')]
        json_path, html_path, archive_path = paths
        summary = json.loads(json_path.read_bytes())
        html = html_path.read_bytes()
        embedded = re.search(rb'<script id="local" type="application/json">(.*?)</script>', html)
        self.assertIsNotNone(embedded)
        self.assertEqual(embedded[1], json_path.read_bytes())
        self.assertEqual(summary['schema'], 'threadprint/1')
        self.assertEqual(summary['year'], 2026)
        self.assertEqual(summary['counts']['runs'], 1)
        with zipfile.ZipFile(archive_path) as package:
            self.assertEqual(package.namelist(), [html_path.name])
            self.assertIsNone(package.testzip())
            self.assertEqual(package.read(html_path.name), html)
        if os.name == 'posix':
            for path in paths:
                self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)

    def test_default_and_custom_archives(self):
        for stem, args in [('threadprint', []), ('custom recap.2026', ['--out', 'custom recap.2026.json'])]:
            with self.subTest(stem=stem):
                result = self.run_cli('--zip', *args)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn('ZIP', result.stdout)
                self.assert_archive(stem)
        self.assertEqual(len(list(self.output.iterdir())), 6)

    def test_archive_rebuild_is_independent_of_clock(self):
        archives = []
        for year in (2026, 2030):
            folder = self.output / str(year)
            folder.mkdir()
            story = folder / 'demo.html'
            with mock.patch('zipfile.time.localtime', return_value=(year, 1, 1, 0, 0, 0)):
                wrapped.write_outputs({story: b'fiction'}, story, folder / 'demo.zip')
            archives.append((folder / 'demo.zip').read_bytes())
        self.assertEqual(*archives)

    def test_old_cli(self):
        result = self.run_cli(story=False)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual({p.name for p in self.output.iterdir()}, {'threadprint.json'})
        result = self.run_cli('--out', 'offline.json')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual({p.name for p in self.output.iterdir()}, {'threadprint.json', 'offline.json', 'offline.html'})
        self.assertEqual((self.output / 'threadprint.json').read_bytes(), (self.output / 'offline.json').read_bytes())

    def test_zip_requires_story(self):
        result = self.run_cli('--zip', story=False)
        self.assertEqual(result.returncode, 2)
        self.assertIn('--zip requires --story', result.stderr)
        self.assertEqual(list(self.output.iterdir()), [])

    def test_template_cut_after_data_marker_never_reports_success(self):
        template = (SITE / 'index.html').read_text(encoding='utf-8')
        partial = self.root / 'partial.html'
        for cut in [template.index('function start('), template.rindex('</script>')]:
            partial.write_text(template[:cut], encoding='utf-8')
            for flags in [(), ('--zip',)]:
                result = self.run_cli('--story', str(partial), *flags, story=False)
                self.assertEqual(result.returncode, 2)
                self.assertIn('Incomplete story template', result.stderr)
                self.assertEqual(list(self.output.iterdir()), [])

    def test_standalone_allows_edited_player(self):
        copy = self.root / 'edited.html'
        template = (SITE / 'index.html').read_text(encoding='utf-8')
        copy.write_text('<!-- custom -->\n' + template.replace('</body>', '<!-- footer -->\n</body>')
                        + '<!-- end -->', encoding='utf-8')
        result = self.run_cli('--story', str(copy), story=False)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue((self.output / 'threadprint.html').read_bytes().startswith(b'<!-- custom -->'))

    def test_partial_player_with_intact_closing_tags(self):
        template = (SITE / 'index.html').read_text(encoding='utf-8')
        partial = self.root / 'missing-startup.html'
        partial.write_text(template[:template.index('if (local !== null)')] +
                           template[template.rindex('</script>'):], encoding='utf-8')
        for flags in [(), ('--zip',)]:
            result = self.run_cli('--story', str(partial), *flags, story=False)
            self.assertEqual(result.returncode, 2)
            self.assertIn('Incomplete story template', result.stderr)
            self.assertEqual(list(self.output.iterdir()), [])

    def test_year_matches_player(self):
        for year in [2019, 2100]:
            result = self.run_cli('--zip', year=year)
            self.assertEqual(result.returncode, 2)
            self.assertIn('2020 through 2099', result.stderr)
            self.assertEqual(list(self.output.iterdir()), [])

    def test_missing_play_button_is_rejected_before_history_access(self):
        template = (SITE / 'index.html').read_text(encoding='utf-8')
        broken = self.root / 'player.html'
        text, removed = re.subn(r'<button [^>]*id="playPrivate"[^>]*>.*?</button>', '', template)
        self.assertEqual(removed, 1)
        broken.write_text(text, encoding='utf-8')
        result = self.run_cli('--story', str(broken), story=False)
        self.assertEqual(result.returncode, 2)
        self.assertIn('Incomplete story template', result.stderr)
        self.assertEqual(list(self.output.iterdir()), [])
        with mock.patch.object(wrapped.sqlite3, 'connect') as connect:
            error = self.run_injected_failure('--story', str(broken), '--out', str(self.output / 'demo.json'))
        connect.assert_not_called()
        self.assertIn('Incomplete story template', error)
        self.assertEqual(list(self.output.iterdir()), [])

    def test_standalone_requires_working_private_gate(self):
        template = (SITE / 'index.html').read_text(encoding='utf-8')
        broken = self.root / 'player.html'
        handler = template[template.index('$("playPrivate").onclick = () =>'):template.index('$("ready").showModal();')]
        self.assertIn('start(d);', handler)
        self.assertIn('$("playPrivate").onclick = null;', template.replace(handler, ''))
        for text in [template.replace('id="playPrivate"', 'disabled id="playPrivate"'),
                     re.sub(r'<dialog id="ready".*?</dialog>', r'<!--\g<0>-->', template, flags=re.S),
                     template.replace(handler, ''),
                     template.replace(handler, '$("playPrivate").onclick = () => {};'),
                     template.replace(handler, handler.replace('start(d);', '')),
                     template.replace('$("ready").showModal();', '')]:
            with self.subTest(change=len(text)):
                broken.write_text(text, encoding='utf-8')
                result = self.run_cli('--story', str(broken), story=False)
                self.assertEqual(result.returncode, 2)
                self.assertIn('Incomplete story template', result.stderr)
                self.assertEqual(list(self.output.iterdir()), [])

    def test_windows_text_copy_works(self):
        template = (SITE / 'index.html').read_text(encoding='utf-8')
        copy = self.root / 'windows.html'
        copy.write_bytes(template.replace('\n', '\r\n').encode('utf-8-sig'))
        result = self.run_cli('--story', str(copy), '--zip', story=False)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assert_archive('threadprint')

    def test_interrupted_history_read_is_redacted(self):
        with mock.patch.object(wrapped, 'collect', side_effect=KeyboardInterrupt):
            error = self.run_injected_failure('--out', str(self.output / 'demo.json'), code=130)
        self.assertIn('Export interrupted', error)
        self.assertIn('--out NAME.json', error)
        self.assertNotIn('Traceback', error)
        self.assertEqual(list(self.output.iterdir()), [])

    def test_collisions_do_not_overwrite_or_create_siblings(self):
        for ext in ('.json', '.html', '.zip'):
            with self.subTest(ext=ext):
                stem = ext[1:]
                folder = self.output / stem
                folder.mkdir()
                target = folder / (stem + ext)
                target.write_bytes(b'keep')
                result = self.run_cli('--zip', '--out', str(folder / (stem + '.json')))
                self.assertEqual(result.returncode, 2)
                self.assertIn('Output exists', result.stderr)
                self.assertIn('--out NAME.json', result.stderr)
                self.assertNotIn(str(self.root), result.stderr)
                self.assertEqual(list(folder.iterdir()), [target])
                self.assertEqual(target.read_bytes(), b'keep')

    def test_empty_year_is_actionable_and_redacted(self):
        result = self.run_cli('--zip', year=2025)
        self.assertEqual(result.returncode, 2)
        self.assertIn('selected year', result.stderr)
        self.assertIn('--year', result.stderr)
        self.assertIn('--db', result.stderr)
        self.assertNotIn(str(self.root), result.stderr)
        self.assertEqual(list(self.output.iterdir()), [])

    def test_verification_rejects_bad_crc_wrong_name_and_wrong_bytes(self):
        writestr = zipfile.ZipFile.writestr

        def bad_crc(package, name, data):
            writestr(package, name, data)
            package.infolist()[0].CRC ^= 1

        def wrong_name(package, name, data):
            writestr(package, 'wrong.html', data)

        def wrong_bytes(package, name, data):
            writestr(package, name, b'not the generated HTML')

        for write in (bad_crc, wrong_name, wrong_bytes):
            with self.subTest(write=write.__name__):
                with mock.patch.object(zipfile.ZipFile, 'writestr', write):
                    error = self.run_injected_failure('--out', str(self.output / 'failed.json'))
                self.assertIn('Could not write or verify', error)
                self.assertIn('--out NAME.json', error)
                self.assertEqual(list(self.output.iterdir()), [])

    def test_interrupted_staging_leaves_no_outputs(self):
        with mock.patch.object(zipfile.ZipFile, 'writestr', side_effect=KeyboardInterrupt):
            error = self.run_injected_failure('--out', str(self.output / 'failed.json'), code=130)
        self.assertIn('Export interrupted', error)
        self.assertIn('--out NAME.json', error)
        self.assertEqual(list(self.output.iterdir()), [])

    def test_failed_write_leaves_no_outputs_and_redacts_error(self):
        out = self.output / 'failed.json'
        failure = OSError(errno.ENOSPC, 'device full', str(out))
        with mock.patch.object(zipfile.ZipFile, 'writestr', side_effect=failure):
            error = self.run_injected_failure('--out', str(out))
        self.assertIn('Check available space', error)
        self.assertEqual(list(self.output.iterdir()), [])

    def test_unsupported_hard_links_explain_zip_retry(self):
        out = self.output / 'failed.json'
        failure = OSError(errno.ENOTSUP, 'unsupported', str(out))
        with mock.patch.object(os, 'link', side_effect=failure):
            error = self.run_injected_failure('--out', str(out))
        self.assertIn('hard links', error)
        self.assertIn('with --story', error)
        self.assertIn('omitting --zip', error)
        self.assertIn('--out NAME.json', error)
        self.assertNotIn(str(out), error)
        self.assertEqual(list(self.output.iterdir()), [])

    def test_interrupted_publication_keeps_complete_files_and_allows_fresh_retry(self):
        link = os.link

        def interrupt_zip(source, target):
            if target.suffix == '.zip':
                raise KeyboardInterrupt
            link(source, target)

        out = self.output / 'interrupted.json'
        with mock.patch.object(os, 'link', side_effect=interrupt_zip):
            error = self.run_injected_failure('--out', str(out), code=130)
        self.assertIn('may be incomplete', error)
        self.assertEqual(json.loads(out.read_bytes())['counts']['runs'], 1)
        self.assertIn(out.read_bytes(), out.with_suffix('.html').read_bytes())
        self.assertEqual({p.suffix for p in self.output.iterdir()}, {'.json', '.html'})
        retry = self.run_cli('--zip')
        self.assertEqual(retry.returncode, 0, retry.stderr)
        self.assert_archive('threadprint')

    def test_late_destination_collision_preserves_competing_file(self):
        link = os.link

        def claim_zip(source, target):
            if target.suffix == '.zip':
                target.write_bytes(b'competing output')
            link(source, target)

        out = self.output / 'collision.json'
        with mock.patch.object(os, 'link', side_effect=claim_zip):
            error = self.run_injected_failure('--out', str(out))
        self.assertIn('Output exists', error)
        self.assertIn('may be incomplete', error)
        self.assertEqual(out.with_suffix('.zip').read_bytes(), b'competing output')


if __name__ == '__main__':
    unittest.main()
