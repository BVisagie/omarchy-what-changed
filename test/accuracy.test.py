#!/usr/bin/env python3
"""Accuracy acceptance tests. Fixtures and process shims never use the network."""
import datetime as dt
import json
import os
from pathlib import Path
import subprocess
import tempfile
import time
import unittest

ROOT = Path(__file__).resolve().parents[1]
CLI = ROOT / 'bin/what-changed'
BASE = int(dt.datetime(2026, 9, 16, 5, 57, 19, tzinfo=dt.timezone.utc).timestamp())
KEYRING = 'pacman -Sy --noconfirm archlinux-keyring'
SYSTEM = 'pacman -Syu --noconfirm --overwrite /usr/share/omarchy/*'


def stamp(second):
    return dt.datetime.fromtimestamp(BASE + second, dt.timezone.utc).strftime('%Y-%m-%dT%H:%M:%S+0000')


def command(second, argv):
    return f"[{stamp(second)}] [PACMAN] Running '{argv}'\n"


def alpm(second, message):
    return f'[{stamp(second)}] [ALPM] {message}\n'


def transaction(second, argv, events, end=None, complete=True):
    end = second + 1 if end is None else end
    return (command(second, argv) + alpm(second, 'transaction started')
            + ''.join(alpm(second, e) for e in events)
            + (alpm(end, 'transaction completed') if complete else ''))


def update(events=None, complete=True):
    return transaction(0, KEYRING, ['reinstalled archlinux-keyring (20260902-1)']) + transaction(
        2, SYSTEM, ['upgraded omarchy (4.0.3-1 -> 4.0.4-1)'] if events is None else events,
        end=3, complete=complete)


def rows(payload):
    return [r for g in payload['groups'] for r in g['items'] if r['kind'] == 'pkg']


class CliTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.state = self.root / 'state'
        (self.state / 'migrations').mkdir(parents=True)
        self.log = self.root / 'pacman.log'
        self.proc = self.root / 'proc-stat'
        self.proc.write_text(f'btime {BASE - 100}\n')
        shim = self.root / 'bin'
        shim.mkdir()
        for name, body in [('curl', 'exit 6'), ('omarchy-channel-current', 'echo stable'),
                           ('pacman', 'echo "omarchy 99.99.99-1"')]:
            file = shim / name
            file.write_text('#!/bin/sh\n' + body + '\n')
            file.chmod(0o755)
        self.env = {**os.environ, 'PATH': str(shim) + ':' + os.environ['PATH'],
                    'WHAT_CHANGED_STATE_DIR': str(self.state), 'WHAT_CHANGED_PROC_STAT': str(self.proc),
                    'WHAT_CHANGED_PACMAN_LOG': str(self.log), 'WHAT_CHANGED_STATE_HOME': str(self.root / 'read'),
                    'WHAT_CHANGED_CACHE_DIR': str(self.root / 'cache'), 'WHAT_CHANGED_OWN_WINDOW': '3600'}
        self.env.pop('WHAT_CHANGED_REBOOT_MARKER_EPOCH', None)

    def marker(self, second=20, migration='1789325478'):
        path = self.state / 'migrations' / f'{migration}.sh'
        path.touch()
        os.utime(path, (BASE + second, BASE + second))

    def cli(self, *args, json_output=True):
        result = subprocess.run([str(CLI), *args, *(['--json'] if json_output else [])],
                                env=self.env, capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stderr, '')
        return json.loads(result.stdout) if json_output else result.stdout

    def show(self):
        return self.cli('show', '--expand', 'other')


class Accuracy(CliTest):
    def test_keyring_start_formats_and_unread_status(self):
        commands = [KEYRING, 'pacman -Sy --needed --noconfirm archlinux-keyring',
                    'pacman -Sy --noconfirm --needed archlinux-keyring']
        for argv in commands + [c.replace(' archlinux-keyring', ' -- archlinux-keyring') for c in commands]:
            for keyring_changed in (False, True):
                with self.subTest(argv=argv, keyring_changed=keyring_changed):
                    self.log.write_text(update())
                    self.cli('mark-read', json_output=False)
                    previous = self.cli('status')
                    self.assertFalse(previous['unread'])
                    # Start outside the older session's rolling window. With
                    # --needed the keyring can log no transaction at all.
                    keyring = (transaction(5000, argv, ['upgraded archlinux-keyring (1 -> 2)'])
                               if keyring_changed else command(5000, argv))
                    with self.log.open('a') as log:
                        log.write(keyring + transaction(5002, SYSTEM, ['upgraded omarchy (4.0.4-1 -> 4.0.6-1)']))
                    sessions = self.cli('sessions')['sessions']
                    self.assertEqual(len(sessions), 2)
                    self.assertEqual(sessions[1], previous['newest'] | {'isLatest': False})
                    latest = sessions[0]
                    self.assertEqual(latest['startedAt'], stamp(5000))
                    self.assertEqual(latest['counts']['total'], 2 if keyring_changed else 1)
                    self.assertEqual(latest['nearbyCounts']['total'], 0)
                    self.assertEqual(latest['omarchy']['from'], '4.0.4-1')
                    self.assertEqual(latest['omarchy']['to'], '4.0.6-1')
                    self.assertTrue(latest['omarchy']['jumped'])
                    status = self.cli('status')
                    self.assertEqual(status['newest']['id'], latest['id'])
                    self.assertEqual(status['lastRead'], previous['newest']['id'])
                    self.assertTrue(status['unread'])
                    if keyring_changed:
                        row = next(r for r in rows(self.show()) if r['name'] == 'archlinux-keyring')
                        self.assertEqual(row['attribution'], 'update-command')
                    self.cli('mark-read', json_output=False)
                    self.assertFalse(self.cli('status')['unread'])

    def test_omarchy_45_update_commands(self):
        # Command lines as Omarchy 4.5 logs them: every installed keyring in
        # one invocation, and the system step by pacman's absolute path.
        system = '/usr/bin/pacman -Syu --noconfirm --overwrite /usr/share/omarchy/*'
        for argv in ['pacman -Sy --needed --noconfirm archlinux-keyring omarchy-keyring',
                     'pacman -Sy --needed --noconfirm archlinux-keyring omarchy-keyring archlinuxarm-keyring']:
            with self.subTest(argv=argv):
                self.log.write_text(update())
                self.cli('mark-read', json_output=False)
                previous = self.cli('status')
                with self.log.open('a') as log:
                    log.write(command(5000, argv)
                              + transaction(5001, system, ['upgraded omarchy (4.0.4-1 -> 4.5.0-3)',
                                                           'upgraded yt-dlp (1 -> 2)']))
                sessions = self.cli('sessions')['sessions']
                self.assertEqual(len(sessions), 2)
                latest = sessions[0]
                self.assertEqual(latest['startedAt'], stamp(5000))
                self.assertEqual(latest['counts']['total'], 2)
                self.assertEqual(latest['nearbyCounts']['total'], 0)
                self.assertEqual(latest['omarchy']['to'], '4.5.0-3')
                status = self.cli('status')
                self.assertEqual(status['newest']['id'], latest['id'])
                self.assertEqual(status['lastRead'], previous['newest']['id'])
                self.assertTrue(status['unread'])

    def test_needed_keyring_noop_sessions(self):
        argv = 'pacman -Sy --needed --noconfirm archlinux-keyring'
        self.log.write_text(command(0, argv) + command(1, SYSTEM))
        first = self.cli('status')
        self.assertFalse(first['unread'])
        self.assertIsNone(first['newest'])
        with self.log.open('a') as log:
            log.write(command(5000, argv) + command(5001, SYSTEM))
        history = self.cli('sessions')
        self.assertEqual(len(history['sessions']), 2)
        self.assertIsNone(history['defaultSessionId'])
        latest = self.cli('status')
        self.assertFalse(latest['unread'])
        self.assertIsNone(latest['newest'])
        # Direct viewing still works when the entire history is no-ops.
        self.assertEqual(self.show()['session']['startedAt'], stamp(5000))
        self.assertEqual(self.show()['session']['counts']['total'], 0)
        self.assertFalse(self.show()['session']['incomplete'])
        self.cli('mark-read', json_output=False)
        self.assertFalse((self.root / 'read/last-read').exists())

    def test_noop_rerun_preserves_default_update_and_unread(self):
        argv = 'pacman -Sy --needed --noconfirm archlinux-keyring'
        self.log.write_text(update())
        original = self.cli('sessions')['sessions'][0]
        self.cli('mark-read', '20260916', json_output=False)
        with self.log.open('a') as log:
            log.write(command(5000, argv) + transaction(5001, SYSTEM, ['upgraded omarchy (4.0.4-1 -> 4.0.6-1)'])
                      + command(5010, argv) + command(5011, SYSTEM))
        history = self.cli('sessions')
        self.assertEqual(len(history['sessions']), 3)
        real_update = history['sessions'][1]
        noop = history['sessions'][0]
        self.assertEqual(real_update['counts']['total'], 1)
        self.assertEqual(noop['counts']['total'], 0)
        self.assertEqual(history['defaultSessionId'], real_update['id'])
        status = self.cli('status')
        self.assertTrue(status['unread'])
        self.assertEqual(status['newest'], real_update)
        self.assertEqual(status['lastRead'], original['id'])
        self.assertEqual(self.show()['session']['id'], real_update['id'])
        self.assertEqual(self.cli('show', 'latest')['session']['id'], real_update['id'])
        self.assertEqual(self.cli('compare-url', json_output=False).strip(),
                         'https://github.com/omacom/omarchy/compare/v4.0.4...v4.0.6')
        self.assertEqual(self.cli('notes')['session']['id'], real_update['id'])
        self.assertEqual(self.cli('show', noop['id'])['session']['id'], noop['id'])
        self.cli('mark-read', json_output=False)
        self.assertEqual(self.cli('status')['lastRead'], real_update['id'])
        self.assertFalse(self.cli('status')['unread'])
        with self.log.open('a') as log:
            log.write(command(6000, argv) + command(6001, SYSTEM))
        self.assertFalse(self.cli('status')['unread'])
        self.assertEqual(self.show()['session']['id'], real_update['id'])

    def test_empty_incomplete_transaction_remains_default(self):
        argv = 'pacman -Sy --needed --noconfirm archlinux-keyring'
        for failed in (argv, SYSTEM):
            with self.subTest(failed=failed):
                self.log.write_text(update())
                self.cli('mark-read', json_output=False)
                with self.log.open('a') as log:
                    log.write(command(5000, argv)
                              + (command(5001, SYSTEM) if failed == SYSTEM else '')
                              + alpm(5001, 'transaction started')
                              + command(6000, argv) + command(6001, SYSTEM))
                history = self.cli('sessions')
                failed_session = history['sessions'][1]
                self.assertTrue(failed_session['incomplete'])
                self.assertEqual(failed_session['counts']['total'], 0)
                self.assertEqual(history['defaultSessionId'], failed_session['id'])
                self.assertEqual(self.show()['session']['id'], failed_session['id'])
                status = self.cli('status')
                self.assertTrue(status['unread'])
                self.assertEqual(status['newest'], failed_session)
                self.cli('mark-read', json_output=False)
                self.assertFalse(self.cli('status')['unread'])
                self.assertEqual((self.root / 'read/last-read').read_text(), failed_session['id'] + ' 0:0\n')

    def test_keyring_like_commands_do_not_start_sessions(self):
        for argv in ['pacman -Sy --needed --noconfirm omarchy-keyring',
                     'pacman -S --needed --noconfirm archlinux-keyring',
                     'pacman -S --noconfirm --needed -- archlinux-keyring',
                     'pacman -S --noconfirm archlinux-keyring omarchy-keyring',
                     'pacman -S --needed --noconfirm archlinux-keyring omarchy-keyring foo',
                     'pacman -S --needed --noconfirm omarchy-keyring archlinux-keyring',
                     'pacman -Sy --needed archlinux-keyring',
                     'pacman -Sy --needed --noconfirm archlinux-keyring-extra',
                     'pacman -Sy --needed --noconfirm archlinux-keyring extra',
                     'pacman -Sy --needed --noconfirm archlinux-keyring omarchy-keyring extra',
                     'pacman -Sy --needed --noconfirm omarchy-keyring archlinux-keyring']:
            with self.subTest(argv=argv):
                self.log.write_text(update() + transaction(5000, argv, ['installed extra (1)']))
                sessions = self.cli('sessions')['sessions']
                self.assertEqual(len(sessions), 1)
                self.assertEqual(sessions[0]['counts']['total'], 2)

    def test_real_404_migration_and_boot(self):
        self.log.write_text((ROOT / 'test/fixtures/update-4.0.4.log').read_text())
        self.marker(22)  # 07:57:41 local
        out = self.show()
        self.assertEqual(out['session']['id'], '20260916T055719Z')
        self.assertEqual(out['session']['counts']['total'], 6)
        self.assertEqual(out['session']['nearbyCounts']['total'], 0)
        self.assertEqual(out['session']['rebootReason'], ['linux-omarchy'])
        self.assertEqual(out['session']['rebootStatus'], 'pending')
        self.assertTrue(out['session']['rebootRequired'])
        self.assertEqual(len(rows(out)), 6)
        migrated = [r['name'] for r in rows(out) if r['attribution'] == 'migration-inferred']
        self.assertEqual(sorted(migrated), ['linux-omarchy', 'linux-omarchy-headers', 'pahole'])
        self.assertEqual([r['name'] for g in out['groups'] if g['id'] == 'reboot' for r in g['items']], ['linux-omarchy'])
        self.proc.write_text(f'btime {BASE + 100}\n')
        rebooted = self.show()['session']
        self.assertEqual(rebooted['rebootStatus'], 'rebooted')
        self.assertFalse(rebooted['rebootRequired'])
        self.assertEqual(rebooted['rebootReason'], ['linux-omarchy'])

    def test_kernel_families_and_classification_retention(self):
        related = ['linux-omarchy', 'linux-t2', 'linux-aurora', 'linux-aarch64', 'linux-omarchy-aarch64',
                   'linux-omarchy-n1x', 'linux-omarchy-dtbs', 'linux-omarchy-nvidia',
                   'linux-omarchy-nvidia-open', 'mesa-aurora', 'hyprland']
        unrelated = ['linux-omarchy-headers', 'linux-t2-headers', 'linux-aurora-headers',
                     'linux-omarchy-nvidia-open-headers', 'mesa-utils', 'vulkan-aurora',
                     'linux-firmwarefake', 'nvidiafake', 'xpadneo-dkms']
        events = [f'upgraded filler{i} (1 -> 2)' for i in range(600)]
        events += [f'installed {n} (7.2.5-3)' for n in related + unrelated]
        events += ['installed quickshell (1)']
        self.log.write_text(update(events))
        out = self.show()
        reboot = next(g for g in out['groups'] if g['id'] == 'reboot')
        self.assertEqual([r['name'] for r in reboot['items']], sorted(related))
        total = len(events) + 1  # Includes the keyring reinstall.
        self.assertEqual(out['session']['counts']['total'], total)
        self.assertEqual(out['session']['counts']['omitted'], total - 500)
        self.assertEqual(len(rows(out)), 500)
        self.log.write_text(update(events[600:]))
        apps = next(g for g in self.show()['groups'] if g['id'] == 'apps')
        self.assertEqual([r['name'] for r in apps['items']], ['quickshell'])

    def test_candidate_command_forms_and_independent_aur_provenance(self):
        forms = ['pacman -S --noconfirm --needed candidate', 'pacman -S --noconfirm --needed -- candidate',
                 'pacman -Rns --noconfirm candidate', 'pacman -S --noconfirm --ask 4 candidate',
                 'pacman -S --noconfirm --ask=4 candidate', 'pacman --sync candidate',
                 'pacman -U --needed --config /etc/pacman.conf /home/test/.cache/yay/candidate/file.pkg.tar.zst',
                 'pacman -U --needed /home/test/.cache/paru/candidate/file.pkg.tar.zst']
        for form in forms:
            with self.subTest(form=form):
                self.log.write_text(update() + transaction(4, form, ['installed candidate (1.0-1)']))
                self.marker()
                out = self.show()
                row = next(r for r in rows(out) if r['name'] == 'candidate')
                self.assertEqual(row['attribution'], 'migration-inferred')
                self.assertEqual(row['aur'], '.cache/' in form)
                self.assertEqual(out['session']['counts']['total'], 3)
                self.assertEqual(out['session']['counts']['aur'], int('.cache/' in form))
                self.assertEqual(next(g for g in out['groups'] if g['id'] == 'migration-packages')['count'], 1)

    def test_keyring_separator_is_recognized_without_markers(self):
        for separator in ['', '-- ']:
            with self.subTest(separator=separator):
                self.log.write_text(update() + transaction(4, f'pacman -S --noconfirm --needed {separator}omarchy-keyring', ['installed omarchy-keyring (1-1)']))
                row = next(r for r in rows(self.show()) if r['name'] == 'omarchy-keyring')
                self.assertEqual(row['attribution'], 'update-command')

    def test_inclusive_bracket_and_unfinished_candidates(self):
        self.marker(10)
        self.log.write_text(update() + transaction(3, 'pacman -S first', ['installed first (1)'], end=3)
                            + transaction(10, 'pacman -S last', ['installed last (1)'], end=10)
                            + transaction(10, 'pacman -S unfinished', ['installed unfinished (1)'], complete=False))
        out = self.show()
        attribution = {r['name']: r['attribution'] for r in rows(out)}
        self.assertEqual(attribution['first'], 'migration-inferred')
        self.assertEqual(attribution['last'], 'migration-inferred')
        self.assertEqual(attribution['unfinished'], 'nearby-uncertain')
        self.assertEqual(out['session']['counts']['total'], 4)
        self.assertEqual(out['session']['nearbyCounts']['total'], 1)
        self.assertFalse(out['session']['incomplete'])

    def test_missing_failed_and_partial_migration_markers(self):
        self.log.write_text(update() + transaction(4, 'pacman -S linux-t2', ['installed linux-t2 (7)'])
                            + transaction(11, 'pacman -S mesa', ['installed mesa (1)']))
        missing = self.show()
        self.assertEqual(missing['session']['counts']['total'], 2)
        self.assertEqual(missing['session']['nearbyCounts']['total'], 2)
        self.assertFalse(missing['session']['rebootRequired'])
        self.marker(5)
        partial = self.show()
        self.assertEqual(partial['session']['rebootReason'], ['linux-t2'])
        self.assertEqual(partial['session']['nearbyCounts']['total'], 1)
        self.log.write_text(update(complete=False) + transaction(4, 'pacman -S linux-t2', ['installed linux-t2 (7)']))
        failed = self.show()
        self.assertTrue(failed['session']['incomplete'])
        self.assertEqual(failed['session']['counts']['total'], 2)
        self.assertEqual(failed['session']['rebootReason'], [])

    def test_noop_system_step_uses_last_activity_with_completed_marker(self):
        no_op = transaction(0, KEYRING, ['reinstalled archlinux-keyring (1)']) + command(2, SYSTEM)
        no_op += f'[{stamp(3)}] [PACMAN] starting full system upgrade\n'
        self.log.write_text(no_op + transaction(3, 'pacman -S linux-omarchy', ['installed linux-omarchy (7)'], end=4))
        self.marker(4)
        out = self.show()
        self.assertEqual(out['session']['counts']['total'], 2)
        self.assertEqual(out['session']['nearbyCounts']['total'], 0)
        self.assertEqual(out['session']['rebootStatus'], 'pending')
        self.assertEqual(out['session']['rebootReason'], ['linux-omarchy'])
        self.assertEqual(out['session']['finishedAt'], stamp(3))
        self.assertFalse(out['session']['incomplete'])
        kernel = next(r for r in rows(out) if r['name'] == 'linux-omarchy')
        self.assertEqual(kernel['attribution'], 'migration-inferred')

    def test_noop_system_step_without_marker_remains_uncertain(self):
        self.log.write_text(transaction(0, KEYRING, ['reinstalled archlinux-keyring (1)']) + command(2, SYSTEM)
                            + transaction(4, 'pacman -S linux-omarchy', ['installed linux-omarchy (7)']))
        out = self.show()
        self.assertEqual(out['session']['counts']['total'], 1)
        self.assertEqual(out['session']['nearbyCounts']['total'], 1)
        self.assertFalse(out['session']['rebootRequired'])
        self.assertEqual(out['session']['rebootReason'], [])

    def test_unfinished_final_system_step_cannot_use_noop_fallback(self):
        self.log.write_text(update() + transaction(6, SYSTEM, ['upgraded zlib (1 -> 2)'], complete=False)
                            + transaction(8, 'pacman -S linux-omarchy', ['installed linux-omarchy (7)']))
        self.marker(10)
        out = self.show()
        self.assertTrue(out['session']['incomplete'])
        self.assertEqual(out['session']['nearbyCounts']['total'], 1)
        self.assertEqual(out['session']['rebootReason'], [])

    def test_final_system_upgrade_sets_bracket(self):
        self.log.write_text(update() + transaction(4, 'pacman -S early', ['installed early (1)'])
                            + transaction(6, SYSTEM, ['upgraded omarchy (4.0.4-1 -> 4.0.5-1)'])
                            + transaction(8, 'pacman -S late', ['installed late (1)']))
        self.marker(10)
        attrs = {r['name']: r['attribution'] for r in rows(self.show())}
        self.assertEqual(attrs['early'], 'nearby-uncertain')
        self.assertEqual(attrs['late'], 'migration-inferred')

    def test_fixed_window_never_rolls_with_candidates(self):
        self.log.write_text(update() + transaction(1803, 'pacman -S at-end', ['installed at-end (1)'], end=1803)
                            + transaction(1804, 'pacman -S too-late', ['installed too-late (1)'])
                            + transaction(4000, 'pacman -Rns fake-orphan', ['removed fake-orphan (1)']))
        self.marker(1803)
        out = self.show()
        self.assertEqual(out['session']['counts']['total'], 3)
        self.assertEqual(out['session']['nearbyCounts']['total'], 0)
        self.assertEqual(out['session']['finishedAt'], stamp(3))
        self.assertNotIn('too-late', [r['name'] for r in rows(out)])
        self.assertNotIn('fake-orphan', [r['name'] for r in rows(out)])

    def test_yay_marks_only_follow_owned_aur_commands(self):
        install = 'pacman -S --needed --noconfirm --config /etc/pacman.conf -- omarchy/brave-origin-bin'
        mark = 'pacman -D -q --asexplicit --noconfirm --config /etc/pacman.conf -- brave-origin-bin'
        self.log.write_text(update() + transaction(115, install, ['installed brave-origin-bin (1)'])
                            + command(118, mark)
                            + transaction(1850, 'pacman -S manual', ['installed manual (1)']))
        out = self.show()
        self.assertEqual(out['session']['finishedAt'], stamp(3))
        self.assertEqual([r['name'] for r in rows(out) if r['attribution'] == 'nearby-uncertain'],
                         ['brave-origin-bin'])

        aur = 'pacman -U --config /etc/pacman.conf --noconfirm /home/u/.cache/yay/pkg/file.pkg.tar.zst'
        self.log.write_text(update() + transaction(115, aur, ['upgraded pkg (1 -> 2)'])
                            + command(118, mark.replace('--asexplicit', '--asdeps'))
                            + command(119, mark) + command(120, 'pacman -Q pkg') + command(121, mark))
        out = self.show()
        self.assertEqual(out['session']['finishedAt'], stamp(119))
        packages = {r['name']: r for r in rows(out)}
        self.assertTrue(packages['pkg']['aur'])
        self.assertEqual(packages['pkg']['attribution'], 'update-command')

    def test_candidate_before_system_completion_remains_uncertain(self):
        self.log.write_text(transaction(0, KEYRING, []) + transaction(1, 'pacman -S before', ['installed before (1)'])
                            + transaction(4, SYSTEM, ['upgraded omarchy (4.0.3-1 -> 4.0.4-1)']))
        self.marker()
        row = next(r for r in rows(self.show()) if r['name'] == 'before')
        self.assertEqual(row['attribution'], 'nearby-uncertain')

    def test_nested_keyring_and_same_second_exclusive_ownership(self):
        self.log.write_text(update() + transaction(10, 'pacman -S first', ['installed first (1)'], end=10)
                            + transaction(10, KEYRING, ['reinstalled archlinux-keyring (1)'], end=10)
                            + transaction(10, 'pacman -S second', ['installed second (1)'], end=10))
        self.marker(10)
        sessions = self.cli('sessions')['sessions']
        self.assertEqual(len(sessions), 2)
        all_rows = []
        for session in sessions:
            out = self.cli('show', session['id'], '--expand', 'other')
            all_rows.extend(rows(out))
            if session['id'] == '20260916T055729Z':
                self.assertEqual(out['session']['counts']['total'], 1)
                self.assertEqual(out['session']['nearbyCounts']['total'], 1)
        self.assertEqual(sum(r['name'] == 'first' for r in all_rows), 1)
        self.assertEqual(sum(r['name'] == 'second' for r in all_rows), 1)
        self.assertEqual(sum(r['name'] == 'archlinux-keyring' for r in all_rows), 2)
        self.assertTrue(all(r['attribution'] == 'nearby-uncertain' for r in all_rows if r['name'] in ['first', 'second']))

    def test_large_summary_version_sequence_and_nearby_counts(self):
        events = [f'upgraded filler{i} (1 -> 2)' for i in range(600)] + [
            'upgraded omarchy (4.0.2-1 -> 4.0.3-1)', 'upgraded linux-omarchy (7.1-1 -> 7.2-1)',
            'upgraded omarchy (4.0.3-1 -> 4.0.4-1)']
        self.log.write_text(update(events) + transaction(30, 'pacman -S manual', [f'installed manual{i} (1)' for i in range(600)]))
        out = self.show()
        self.assertEqual(out['session']['counts']['total'], 604)
        self.assertEqual(out['session']['counts']['upgraded'], 603)
        self.assertEqual(out['session']['counts']['omitted'], 104)
        self.assertEqual(out['session']['omarchy']['from'], '4.0.2-1')
        self.assertEqual(out['session']['omarchy']['to'], '4.0.4-1')
        self.assertEqual(out['session']['nearbyCounts']['total'], 600)
        self.assertEqual(out['session']['nearbyCounts']['omitted'], 100)
        self.assertEqual(len(rows(out)), 1000)
        self.assertEqual(sum(r['name'] == 'omarchy' for r in rows(out)), 2)
        self.assertEqual(sum(g['count'] for g in out['groups']), 1204)
        self.assertEqual(self.cli('compare-url', json_output=False).strip(), 'https://github.com/omacom/omarchy/compare/v4.0.2...v4.0.4')

    def test_stable_dev_switches_and_version_removal(self):
        for source, dest in [('omarchy', 'omarchy-dev'), ('omarchy-dev', 'omarchy')]:
            with self.subTest(source=source):
                self.log.write_text(update([f'removed {source} (4.0.3-1)', f'installed {dest} (4.0.4-1)']))
                version = self.show()['session']['omarchy']
                self.assertEqual((version['from'], version['to'], version['package'], version['jumped']), ('4.0.3-1', '4.0.4-1', dest, True))
        self.log.write_text(update(['removed omarchy (4.0.3-1)']) + transaction(30, KEYRING, [])
                            + transaction(31, SYSTEM, ['upgraded zlib (1 -> 2)']))
        sessions = self.cli('sessions')['sessions']
        self.assertEqual(sessions[0]['omarchy']['to'], '')
        self.assertEqual(sessions[0]['omarchy']['from'], '')
        self.assertFalse(sessions[0]['omarchy']['jumped'])
        self.assertEqual(sessions[1]['omarchy']['from'], '4.0.3-1')
        self.assertEqual(sessions[1]['omarchy']['to'], '')
        self.assertFalse(sessions[1]['omarchy']['jumped'])

    def test_installer_history_seeds_first_updates_without_creating_a_jump(self):
        self.log.write_text(transaction(-20, 'pacman -S omarchy', ['installed omarchy (4.0.1-1)'])
                            + update(['upgraded zlib (1 -> 2)'])
                            + transaction(30, KEYRING, ['reinstalled archlinux-keyring (1)']))
        sessions = self.cli('sessions')['sessions']
        self.assertEqual(len(sessions), 2)
        for session in sessions:
            self.assertEqual(session['omarchy']['package'], 'omarchy')
            self.assertEqual(session['omarchy']['from'], '4.0.1-1')
            self.assertEqual(session['omarchy']['to'], '4.0.1-1')
            self.assertFalse(session['omarchy']['jumped'])
        self.assertEqual(sessions[1]['counts']['total'], 2)
        self.assertEqual(self.cli('status')['newest']['omarchy']['to'], '4.0.1-1')
        self.assertEqual(self.cli('notes')['status'], 'no-jump')
        self.assertIn('omarchy 4.0.1', self.cli('show', json_output=False).splitlines()[0])
        self.assertNotIn('installed omarchy', self.cli('show', '--expand', 'other', json_output=False))

    def test_channel_switch_outside_window_seeds_next_session(self):
        for source, dest in [('omarchy', 'omarchy-dev'), ('omarchy-dev', 'omarchy')]:
            with self.subTest(source=source):
                self.log.write_text(update([f'upgraded {source} (4.0.3-1 -> 4.0.4-1)'])
                                    + transaction(5000, f'pacman -S --needed --noconfirm --ask 4 {dest}',
                                                  [f'removed {source} (4.0.4-1)', f'installed {dest} (4.0.5-1)'])
                                    + transaction(6000, KEYRING, ['reinstalled archlinux-keyring (1)'])
                                    + transaction(6002, SYSTEM, ['upgraded zlib (1 -> 2)']))
                sessions = self.cli('sessions')['sessions']
                self.assertEqual(sessions[0]['omarchy']['package'], dest)
                self.assertEqual(sessions[0]['omarchy']['from'], '4.0.5-1')
                self.assertEqual(sessions[0]['omarchy']['to'], '4.0.5-1')
                self.assertFalse(sessions[0]['omarchy']['jumped'])
                self.assertEqual(sessions[0]['counts']['total'], 2)
                self.assertEqual(sessions[0]['nearbyCounts']['total'], 0)
                self.assertEqual(sessions[1]['omarchy']['to'], '4.0.4-1')
                self.assertTrue(sessions[1]['omarchy']['jumped'])
                self.assertEqual(sessions[1]['counts']['total'], 2)
                self.assertEqual(sessions[1]['nearbyCounts']['total'], 0)
                self.assertEqual(self.cli('notes')['status'], 'no-jump')

    def test_manual_removal_seeds_unknown_and_does_not_rewrite_history(self):
        self.log.write_text(update() + transaction(5000, 'pacman -Rns --noconfirm omarchy', ['removed omarchy (4.0.4-1)'])
                            + transaction(6000, KEYRING, []) + transaction(6002, SYSTEM, ['upgraded zlib (1 -> 2)']))
        sessions = self.cli('sessions')['sessions']
        self.assertEqual(sessions[0]['omarchy']['from'], '')
        self.assertEqual(sessions[0]['omarchy']['to'], '')
        self.assertFalse(sessions[0]['omarchy']['jumped'])
        self.assertEqual(sessions[1]['omarchy']['to'], '4.0.4-1')
        self.assertTrue(sessions[1]['omarchy']['jumped'])

    def test_installer_removal_and_inactive_package_removal(self):
        self.log.write_text(transaction(-20, 'pacman -S omarchy', ['installed omarchy (4.0.1-1)'])
                            + transaction(-10, 'pacman -R omarchy', ['removed omarchy (4.0.1-1)'])
                            + update(['upgraded zlib (1 -> 2)']))
        self.assertEqual(self.show()['session']['omarchy']['to'], '')
        self.log.write_text(transaction(-20, 'pacman -S omarchy-dev', ['installed omarchy-dev (4.0.2-1)'])
                            + transaction(-10, 'pacman -R omarchy', ['removed omarchy (4.0.1-1)'])
                            + update(['upgraded zlib (1 -> 2)']))
        self.assertEqual(self.show()['session']['omarchy']['package'], 'omarchy-dev')
        self.assertEqual(self.show()['session']['omarchy']['to'], '4.0.2-1')

    def test_unknown_initial_history_is_never_todays_installed_version(self):
        self.log.write_text(update(['upgraded zlib (1 -> 2)']))
        self.assertEqual(self.show()['session']['omarchy']['to'], '')

    def test_same_release_reinstall_and_unsupported_version(self):
        for event in ['reinstalled omarchy (4.0.4-1)', 'upgraded omarchy (4.0.4-1 -> 4.0.4-2)',
                      'upgraded omarchy-dev (4.0.3-1 -> 4.0.4.r23-1)',
                      'upgraded omarchy-dev (4.0.3-custom -> 4.0.4-1)']:
            with self.subTest(event=event):
                self.log.write_text(update([event]))
                self.assertFalse(self.show()['session']['omarchy']['jumped'])
                self.assertEqual(self.cli('notes')['status'], 'no-jump')
                result = subprocess.run([str(CLI), 'compare-url'], env=self.env, capture_output=True, text=True)
                self.assertNotEqual(result.returncode, 0)

    def test_uncertain_omarchy_seeds_future_session_without_changing_its_own_jump(self):
        self.log.write_text(update() + transaction(4, 'pacman -S omarchy-dev', ['removed omarchy (4.0.4-1)', 'installed omarchy-dev (4.0.5-1)'])
                            + transaction(30, KEYRING, []))
        sessions = self.cli('sessions')['sessions']
        self.assertEqual(sessions[0]['omarchy']['package'], 'omarchy-dev')
        self.assertEqual(sessions[0]['omarchy']['from'], '4.0.5-1')
        self.assertEqual(sessions[0]['omarchy']['to'], '4.0.5-1')
        self.assertFalse(sessions[0]['omarchy']['jumped'])
        self.assertEqual(sessions[0]['counts']['total'], 0)
        self.assertEqual(sessions[1]['omarchy']['from'], '4.0.3-1')
        self.assertEqual(sessions[1]['omarchy']['to'], '4.0.4-1')
        self.assertEqual(sessions[1]['counts']['total'], 2)
        self.assertEqual(sessions[1]['nearbyCounts']['total'], 2)

    def test_boot_before_after_equal_missing_and_invalid_event_time(self):
        self.log.write_text(update(['installed linux-t2 (7)']))
        for boot, status in [(BASE - 1, 'pending'), (BASE + 5, 'rebooted'), (BASE + 2, 'unknown')]:
            with self.subTest(boot=boot):
                self.proc.write_text(f'btime {boot}\n')
                session = self.show()['session']
                self.assertEqual(session['rebootStatus'], status)
                self.assertEqual(session['rebootRequired'], status == 'pending')
        for content in ['', 'btime invalid\n']:
            self.proc.write_text(content)
            self.assertEqual(self.show()['session']['rebootStatus'], 'unknown')
        self.proc.unlink()
        self.assertEqual(self.show()['session']['rebootStatus'], 'unknown')
        self.proc.write_text(f'btime {BASE-100}\n')
        self.log.write_text(update(['installed linux-t2 (7)']).replace(alpm(2, 'installed linux-t2 (7)'), '[not-a-time] [ALPM] installed linux-t2 (7)\n'))
        self.assertEqual(self.show()['session']['rebootStatus'], 'unknown')

    def test_empty_history_still_reports_current_marker_without_unread(self):
        self.log.write_text('')
        (self.state / 'reboot-required').touch()
        self.env['WHAT_CHANGED_REBOOT_MARKER_EPOCH'] = str(BASE + 1)
        status = self.cli('status')
        self.assertEqual(status['currentRebootRequest'], 'pending')
        self.assertIsNone(status['newest'])
        self.assertFalse(status['unread'])

    def test_current_marker_is_separate_and_never_makes_unread(self):
        self.log.write_text(update(['upgraded zlib (1 -> 2)']))
        self.cli('mark-read', json_output=False)
        marker = self.state / 'reboot-required'
        marker.touch()
        self.proc.write_text(f'btime {BASE}\n')
        for second, expected in [(-1, 'stale'), (1, 'pending'), (0, 'unknown')]:
            with self.subTest(second=second):
                self.env['WHAT_CHANGED_REBOOT_MARKER_EPOCH'] = str(BASE + second)
                show = self.show()
                self.assertEqual(show['currentRebootRequest'], expected)
                self.assertEqual(show['session']['rebootStatus'], 'not-indicated')
                self.assertEqual(show['session']['rebootReason'], [])
                self.assertFalse(show['session']['rebootRequired'])
                self.assertFalse(self.cli('status')['unread'])
                self.assertEqual(self.cli('sessions')['currentRebootRequest'], expected)
        self.proc.unlink()
        self.assertEqual(self.show()['currentRebootRequest'], 'unknown')
        marker.unlink()
        self.assertEqual(self.show()['currentRebootRequest'], 'absent')
        self.assertEqual((self.root / 'read/last-read').read_text(), f'20260916T055719Z 2:{BASE + 2}\n')

    def test_read_fingerprint_detects_same_second_and_later_growth(self):
        arch = command(0, KEYRING)
        original = arch + transaction(2, SYSTEM, ['installed first (1)'])
        self.log.write_text(original)
        status = self.cli('status')
        session_id = status['newest']['id']
        marker = self.root / 'read/last-read'
        self.assertEqual(marker.read_text(), f'{session_id} 1:{BASE + 2}\n')
        self.assertEqual(status['lastRead'], session_id)
        self.assertEqual(status['lastReadFingerprint'], {'total': 1, 'lastChangeEpoch': BASE + 2})
        self.assertNotIn('lastChangeEpoch', status['newest'])

        # A second primary row in the same second grows only the count.
        self.log.write_text(arch + transaction(2, SYSTEM, ['installed first (1)', 'installed second (1)']))
        self.assertTrue(self.cli('status')['unread'])
        marker.write_text(f' {session_id} \r\n')
        legacy = self.cli('status')
        self.assertFalse(legacy['unread'])
        self.assertIsNone(legacy['lastReadFingerprint'])
        self.cli('mark-read', json_output=False)
        self.assertEqual(marker.read_text(), f'{session_id} 2:{BASE + 2}\n')

        # If retained rows shrink, a newer event alone also makes it unread.
        self.log.write_text(arch + transaction(4, SYSTEM, ['installed late (1)']))
        self.assertTrue(self.cli('status')['unread'])
        self.assertNotIn('lastChangeEpoch', self.cli('sessions')['sessions'][0])
        self.assertNotIn('lastChangeEpoch', self.show()['session'])
        self.assertNotIn('lastChangeEpoch', self.cli('notes')['session'])


class Fixture46(CliTest):
    drop = 'pacman -Rns --noconfirm'
    aur = 'pacman -U --config /etc/pacman.conf /home/u/.cache/yay/pkg/file.pkg.tar.zst'

    def load_x86(self):
        self.log.write_text((ROOT / 'test/fixtures/update-4.5-to-4.6.log').read_text())
        first = dt.datetime(2026, 12, 4, 17, tzinfo=dt.timezone.utc).timestamp()
        for offset in (7248, 7258, 7268, 7278, 7290):
            epoch = int(first) + offset
            self.marker(epoch - BASE, str(epoch))

    def load_platform(self):
        self.log.write_text((ROOT / 'test/fixtures/update-4.6-platform-keyring.log').read_text())

    def test_platform_keyring_starts_session(self):
        self.load_platform()
        latest, = self.cli('sessions')['sessions']
        self.assertEqual(latest['startedAt'], '2026-12-04T17:00:02+0000')
        self.assertEqual(latest['omarchy']['jump'], '4.5.0-1 → 4.6.0-1')

    def test_apple_graphics_swap_is_owned(self):
        self.load_platform()
        out = self.show()
        packages = {r['name']: r['attribution'] for r in rows(out)}
        self.assertEqual(packages['mesa'], 'update-command')
        self.assertEqual(packages['mesa-aurora'], 'update-command')
        self.assertEqual(out['session']['nearbyCounts']['total'], 0)
        self.assertEqual(out['session']['rebootReason'], ['linux-aurora', 'mesa', 'mesa-aurora'])

    def test_bare_refresh_does_not_extend_previous_session(self):
        late = transaction(1900, 'pacman -S manual', ['installed manual (1)'])
        late += transaction(3800, SYSTEM, ['installed later (1)'])
        self.log.write_text(update() + late)
        previous, = self.cli('sessions')['sessions']
        self.log.write_text(update() + command(1700, 'pacman -Sy --noconfirm') + late
                            + command(5000, 'pacman -S --noconfirm --needed -- archlinux-keyring omarchy-keyring'))
        latest, earlier = self.cli('sessions')['sessions']
        self.assertEqual(latest['startedAt'], stamp(5000))
        self.assertEqual(earlier, previous | {'isLatest': False})

    def test_x86_session_and_migrations(self):
        self.load_x86()
        latest, earlier = self.cli('sessions')['sessions']
        self.assertEqual(earlier['omarchy']['to'], '4.5.0-1')
        self.assertEqual(latest['omarchy']['jump'], '4.5.0-1 → 4.6.0-1')
        packages = {r['name']: r for r in rows(self.show())}
        self.assertEqual(
            {name for name, row in packages.items() if row['attribution'] == 'migration-inferred'},
            {'folio', 'omaview', 'imv', 'mpv-mpris', 'yaru-icon-theme', 'voxtype-bin'})
        self.assertTrue(packages['custom-app']['aur'])
        self.assertEqual(packages['custom-app']['attribution'], 'update-command')
        self.assertFalse(packages['brave-origin-bin']['aur'])

    def test_x86_orphan_sweep_is_counted(self):
        self.load_x86()
        out = self.show()
        group = next(g for g in out['groups'] if g['id'] == 'orphans')
        self.assertEqual(group['count'], 3)
        self.assertEqual({r['attribution'] for r in group['items']}, {'orphan-inferred'})
        self.assertEqual(out['session']['counts']['total'], 46)
        self.assertEqual(out['session']['counts']['removed'], 6)
        nearby = next(g for g in out['groups'] if g['id'] == 'nearby')
        self.assertEqual([r['name'] for r in nearby['items']], ['brave-origin-bin', 'htop'])
        self.assertIn('removed 1.0-1 (inferred)', self.cli('show', json_output=False))

    def test_orphan_version_gate(self):
        multi = 'pacman -Sy --needed --noconfirm archlinux-keyring omarchy-keyring'
        split = 'pacman -S --needed --noconfirm archlinux-keyring omarchy-keyring example-platform-keyring'
        for keyring, version, modern in [(multi, None, True), (split, None, True),
                                         (KEYRING, None, False), (multi, '4.0.4-1', False),
                                         (KEYRING, '4.10.0-1', True), (KEYRING, '1:4.6.0-1', True)]:
            with self.subTest(keyring=keyring, version=version):
                events = [f'installed omarchy ({version})'] if version else ['upgraded jq (1 -> 2)']
                self.log.write_text(command(0, keyring) + transaction(2, SYSTEM, events)
                                    + transaction(4, f'{self.drop} sweep', ['removed sweep (1)'])
                                    + transaction(6, 'pacman -Rns manual', ['removed manual (1)']))
                attribution = {r['name']: r['attribution'] for r in rows(self.show())}
                self.assertEqual(attribution['sweep'], 'orphan-inferred' if modern else 'nearby-uncertain')
                self.assertEqual(attribution['manual'], 'nearby-uncertain' if modern else 'update-command')

    def test_orphan_sweep_after_hooks_and_before_aur_by_log_order(self):
        start = update(['upgraded omarchy (4.5.0-1 -> 4.6.0-1)'])
        hook = alpm(153, "running '90-mkinitcpio-install.hook'...")
        sweep = transaction(154, f'{self.drop} sweep', ['removed sweep (1)'], end=154)
        aur = transaction(154, self.aur, ['upgraded pkg (1 -> 2)'], end=154)
        for commands, attribution in [(sweep + aur, 'orphan-inferred'), (aur + sweep, 'nearby-uncertain')]:
            with self.subTest(attribution=attribution):
                self.log.write_text(start + hook + commands)
                self.assertEqual(next(r for r in rows(self.show()) if r['name'] == 'sweep')['attribution'],
                                 attribution)

    def test_orphan_sweep_requires_removals_and_only_first_match(self):
        self.log.write_text(update(['upgraded omarchy (4.5.0-1 -> 4.6.0-1)'])
                            + transaction(10, f'{self.drop} incomplete', [], complete=False)
                            + transaction(11, f'{self.drop} empty', [])
                            + transaction(13, f'{self.drop} mixed', ['removed mixed (1)', 'installed added (1)'])
                            + transaction(15, f'{self.drop} first', ['removed first (1)'])
                            + transaction(17, f'{self.drop} second', ['removed second (1)'])
                            + transaction(660, self.aur, ['upgraded pkg (1 -> 2)'])
                            + transaction(2400, f'{self.drop} manual', ['removed manual (1)']))
        attribution = {r['name']: r['attribution'] for r in rows(self.show())}
        self.assertEqual(attribution['first'], 'orphan-inferred')
        for name in ('mixed', 'added', 'second', 'manual'):
            self.assertEqual(attribution[name], 'nearby-uncertain')

    def test_orphan_explanations_for_omarchy_and_reboot_group(self):
        start = update(['upgraded omarchy (4.5.0-1 -> 4.6.0-1)'])
        sweep = transaction(13, f'{self.drop} mesa omarchy-keyring',
                            ['removed mesa (1)', 'removed omarchy-keyring (1)'])
        for migrated in (False, True):
            with self.subTest(migrated=migrated):
                migration = ''
                if migrated:
                    self.marker(10)
                    migration = transaction(10, f'{self.drop} linux omarchy-settings',
                                            ['removed linux (1)', 'removed omarchy-settings (1)'], end=10)
                self.log.write_text(start + migration + sweep)
                out = self.show()
                self.assertTrue(out['session']['rebootRequired'])
                groups = {g['id']: g for g in out['groups']}
                for name in ('omarchy', 'reboot'):
                    explanation = groups[name]['explanation']
                    self.assertIn('removed right after migrations', explanation)
                    self.assertEqual('within the migration completion bracket' in explanation, migrated)
                if migrated:
                    attribution = {r['name']: r['attribution'] for r in rows(out)}
                    self.assertEqual(attribution['linux'], 'migration-inferred')


class Notes(CliTest):
    api = 'https://api.github.com/repos/omacom/omarchy/'
    stable = 'releases/tags/v4.6.0'
    refs = 'git/matching-refs/tags/v4.6.0-rc'
    rc = 'releases/tags/v4.6.0-rc2'

    def setUp(self):
        super().setUp()
        self.env['NOTES_TEST_ROOT'] = str(self.root)
        curl = self.root / 'bin/curl'
        curl.write_text("""#!/usr/bin/env python3
import json, os, sys
from pathlib import Path
root = Path(os.environ['NOTES_TEST_ROOT'])
args = sys.argv[1:]
url = next(arg for arg in args if arg.startswith('https://'))
with (root / 'curl.jsonl').open('a') as log:
    print(json.dumps(args), file=log)
config = json.loads((root / 'responses.json').read_text())
code = config['status'].get(url, 200 if url in config['responses'] else 0)
if code == 0:
    sys.exit(6)
etag = config['etags'].get(url)
headers = f'HTTP/2 {code}\\r\\n' + (f'eTaG: {etag}\\r\\n' if etag else '') + '\\r\\n'
Path(args[args.index('-D') + 1]).write_text(headers)
if code == 200:
    Path(args[args.index('-o') + 1]).write_text(json.dumps(config['responses'][url]))
if '-w' in args:
    assert args[args.index('-w') + 1] == '%{http_code}'
    print(code, end='')
if code >= 400:
    sys.exit(22)
""")
        self.responses = {}
        self.etags = {}
        self.status_codes = {}
        self.reply(self.stable, 'release-v4.6.0.json')
        self.reply(self.refs, 'refs-v4.6.0-rc.json')
        self.reply(self.rc, 'release-v4.6.0-rc2.json')
        self.log.write_text(update(['upgraded omarchy (4.5.0-1 -> 4.6.0-1)']))

    def reply(self, path, fixture):
        self.responses[self.api + path] = json.loads((ROOT / 'test/fixtures' / fixture).read_text())

    def notes(self, json_output=True):
        (self.root / 'responses.json').write_text(json.dumps(
            {'responses': self.responses, 'status': self.status_codes, 'etags': self.etags}))
        return self.cli('notes', json_output=json_output)

    def cache_file(self, tag='v4.6.0'):
        return self.root / 'cache/releases' / f'{tag}.json'

    def stale_cache(self, tag='v4.6.0', **fields):
        cache = self.cache_file(tag)
        cache.parent.mkdir(parents=True, exist_ok=True)
        entry = json.loads(cache.read_text()) if cache.exists() else {'tag': tag, 'body': 'Cached notes'}
        cache.write_text(json.dumps(entry | {'fetchedAt': int(time.time()) - 90000} | fields))

    def calls(self):
        return [json.loads(line) for line in (self.root / 'curl.jsonl').read_text().splitlines()]

    def urls(self):
        return [next(arg for arg in args if arg.startswith('https://')) for args in self.calls()]

    def test_stub_keeps_summary_and_candidate_notes(self):
        notes = self.notes()
        release, = notes['releases']
        self.assertEqual(self.urls(), [self.api + path for path in (self.stable, self.refs, self.rc)])
        self.assertEqual(notes['status'], 'ok')
        self.assertEqual(release['tag'], 'v4.6.0')
        self.assertEqual(release['summary'], self.responses[self.api + self.stable]['body'])
        self.assertEqual(release['newsUrl'], 'https://omarchy.org/news/2026/12/omarchy-4-6/')
        self.assertTrue(release['body'].startswith('## New in rc2\n'))
        self.assertIn('## Highlights', release['body'])
        self.assertEqual(release['notesFrom'],
                         {'tag': 'v4.6.0-rc2', 'url': 'https://github.com/omacom/omarchy/releases/tag/v4.6.0-rc2'})
        self.assertNotIn('complete', release)
        rendered = self.notes(json_output=False)
        self.assertLess(rendered.index('Release notes:'), rendered.index('Full notes from release candidate v4.6.0-rc2'))
        self.assertIn('[Release notes: https://omarchy.org/news/2026/12/omarchy-4-6/]'
                      '(https://omarchy.org/news/2026/12/omarchy-4-6/)', rendered)
        self.assertNotIn('omarchy-4-5', rendered)
        self.assertLess(rendered.index('the final release may differ.'), rendered.index('## New in rc2'))
        self.assertEqual(len(self.calls()), 3)

    def test_full_stable_release_has_no_candidate_lookup(self):
        self.log.write_text(update())
        self.reply('releases/tags/v4.0.4', 'release-v4.0.4.json')
        self.responses[self.api + 'releases/tags/v4.0.4']['body'] += '\nhttps://omarchy.org/news/2026/12/example/'
        notes = self.notes()
        self.assertEqual(notes['status'], 'ok')
        self.assertNotIn('notesFrom', notes['releases'][0])
        self.assertEqual(self.urls(), [self.api + 'releases/tags/v4.0.4'])

    def test_45_bare_news_link_and_breaking_changes(self):
        self.log.write_text(update(['upgraded omarchy (4.0.6-1 -> 4.5.0-1)']))
        self.reply('releases/tags/v4.5.0', 'release-v4.5.0.json')
        self.reply('releases/tags/v4.5.0-rc3', 'release-v4.5.0-rc3.json')
        self.responses[self.api + 'git/matching-refs/tags/v4.5.0-rc'] = [{'ref': 'refs/tags/v4.5.0-rc3'}]
        release, = self.notes()['releases']
        self.assertEqual(release['newsUrl'], 'https://omarchy.org/news/2026/11/omarchy-4-5/')
        self.assertTrue(release['body'].startswith('## Breaking changes\n'))

    def test_stale_cache_revalidates_304_then_rebuilds_on_200(self):
        stable_url = self.api + self.stable
        self.etags[stable_url] = 'W/"first"'
        original, = self.notes()['releases']
        self.assertEqual(json.loads(self.cache_file().read_text())['etag'], 'W/"first"')
        self.stale_cache()
        self.status_codes[stable_url] = 304
        self.assertEqual(self.notes()['releases'], [original])
        self.assertIn('If-None-Match: W/"first"', self.calls()[-1])
        self.assertEqual(len(self.calls()), 4)
        self.assertGreater(json.loads(self.cache_file().read_text())['fetchedAt'], int(time.time()) - 60)

        self.stale_cache()
        self.status_codes[stable_url] = 200
        self.etags[stable_url] = '"second"'
        self.responses[stable_url]['body'] = '# Full stable notes\n\n- Updated release body.'
        fresh, = self.notes()['releases']
        self.assertEqual(fresh['body'], self.responses[stable_url]['body'])
        self.assertFalse({'notesFrom', 'summary', 'newsUrl', 'etag', 'fetchedAt', 'complete'} & fresh.keys())
        self.assertEqual(json.loads(self.cache_file().read_text())['etag'], '"second"')

    def test_incomplete_cache_retries_rc_after_304(self):
        stable_url = self.api + self.stable
        self.etags[stable_url] = '"stub"'
        candidate = self.responses.pop(self.api + self.rc)
        self.assertEqual(self.notes()['status'], 'partial')
        self.stale_cache()
        self.status_codes[stable_url] = 304
        self.assertEqual(self.notes()['message'], 'Full notes could not be fetched.')
        self.assertIn('If-None-Match: "stub"', self.calls()[3])
        self.assertEqual(self.urls(), [self.api + path for path in (self.stable, self.refs, self.rc)] * 2)
        self.responses[self.api + self.rc] = candidate
        self.assertEqual(self.notes()['status'], 'ok')
        self.assertEqual(self.urls()[-2:], [self.api + self.refs, self.api + self.rc])

    def test_legacy_cache_refresh_and_bad_etag_is_never_sent(self):
        path = 'releases/tags/v4.0.6'
        tag = 'v4.0.6'
        self.log.write_text(update(['upgraded omarchy (4.0.5-1 -> 4.0.6-1)']))
        self.reply(path, 'release-v4.0.6.json')
        self.etags[self.api + path] = '"safe"'
        self.stale_cache(tag)
        cache = self.cache_file(tag)
        cache.write_text(json.dumps({'tag': tag, 'body': 'Legacy cache'}))
        self.assertEqual(self.notes()['releases'][0]['body'], self.responses[self.api + path]['body'])
        self.assertEqual(json.loads(cache.read_text())['etag'], '"safe"')
        self.stale_cache(tag, etag='"safe"\r\nX-Injected: yes')
        self.notes()
        self.assertEqual(len(self.calls()), 2)
        for args in self.calls():
            self.assertFalse(any(arg.startswith('If-None-Match:') for arg in args))

    def test_stale_offline_jump_serves_cache_after_one_failed_request(self):
        self.log.write_text(update(['upgraded omarchy (4.0.3-1 -> 4.0.6-1)']))
        self.stale_cache('v4.0.4', etag='"old"')
        self.stale_cache('v4.0.5', complete=False)
        self.status_codes[self.api + 'releases/tags/v4.0.4'] = 503
        result = self.notes()
        self.assertEqual(result['status'], 'partial')
        self.assertEqual([r['tag'] for r in result['releases']], ['v4.0.4', 'v4.0.5'])
        self.assertEqual(self.urls(), [self.api + 'releases/tags/v4.0.4'])

    def test_partial_stub_retries_candidate_and_trims_leading_quote(self):
        candidate = self.responses.pop(self.api + self.rc)
        for expected_calls in (3, 5):
            notes = self.notes()
            self.assertEqual(notes['status'], 'partial')
            self.assertEqual(notes['message'], 'Full notes could not be fetched.')
            self.assertEqual(len(self.calls()), expected_calls)
            self.assertNotIn('notesFrom', notes['releases'][0])
        candidate['body'] = '> Release candidate warning\n> More warning\n\nFull notes follow.'
        self.responses[self.api + self.rc] = candidate
        self.assertEqual(self.notes()['releases'][0]['body'], 'Full notes follow.')

    def test_no_candidate_is_cached_as_complete(self):
        self.responses[self.api + self.refs] = []
        notes = self.notes()
        release, = notes['releases']
        self.assertEqual(notes['status'], 'ok')
        self.assertEqual(notes['message'], '')
        self.assertEqual(release['body'], self.responses[self.api + self.stable]['body'])
        self.assertEqual(release['newsUrl'], 'https://omarchy.org/news/2026/12/omarchy-4-6/')
        self.assertNotIn('notesFrom', release)
        self.assertIs(json.loads(self.cache_file().read_text())['complete'], True)
        self.assertEqual(self.notes()['releases'], [release])
        self.assertEqual(self.urls(), [self.api + self.stable, self.api + self.refs])

    def test_later_candidate_requires_a_changed_stable_description(self):
        stable_url = self.api + self.stable
        refs_url = self.api + self.refs
        refs = self.responses[refs_url]
        self.responses[refs_url] = []
        self.etags[stable_url] = '"original"'
        self.assertEqual(self.notes()['status'], 'ok')
        self.responses[refs_url] = refs

        self.stale_cache()
        self.status_codes[stable_url] = 304
        self.assertNotIn('notesFrom', self.notes()['releases'][0])
        self.assertIn('If-None-Match: "original"', self.calls()[-1])
        self.assertEqual(self.urls(), [stable_url, refs_url, stable_url])

        self.stale_cache()
        self.status_codes[stable_url] = 200
        self.etags[stable_url] = '"renamed"'
        self.responses[stable_url]['name'] = 'Renamed stable release'
        release, = self.notes()['releases']
        self.assertEqual(release['name'], 'Renamed stable release')
        self.assertNotIn('notesFrom', release)
        self.assertEqual(self.urls(), [stable_url, refs_url, stable_url, stable_url])

        self.stale_cache()
        self.etags[stable_url] = '"rewritten"'
        self.responses[stable_url]['body'] += '\nThe release description has changed.'
        release, = self.notes()['releases']
        self.assertEqual(release['notesFrom']['tag'], 'v4.6.0-rc2')
        self.assertEqual(self.urls()[-3:], [stable_url, refs_url, self.api + self.rc])

    def test_failed_refs_lookup_retries_on_next_request(self):
        refs_url = self.api + self.refs
        for code in (0, 503):
            self.status_codes[refs_url] = code
            notes = self.notes()
            self.assertEqual(notes['status'], 'partial')
            self.assertEqual(notes['message'], 'Full notes could not be fetched.')
            self.assertNotIn('notesFrom', notes['releases'][0])
            self.assertIs(json.loads(self.cache_file().read_text())['complete'], False)
        self.assertEqual(self.urls(), [self.api + self.stable, refs_url, refs_url])

        del self.status_codes[refs_url]
        self.assertEqual(self.notes()['status'], 'ok')
        self.assertEqual(self.urls()[-2:], [refs_url, self.api + self.rc])

    def test_no_candidate_does_not_stop_later_tags(self):
        # A patch jump walks both destination tags.
        self.log.write_text(update(['upgraded omarchy (4.6.0-1 -> 4.6.2-1)']))
        for patch in (1, 2):
            tag = f'v4.6.{patch}'
            self.responses[self.api + 'releases/tags/' + tag] = {
                'tag_name': tag, 'body': self.responses[self.api + self.stable]['body']}
            self.responses[self.api + 'git/matching-refs/tags/' + tag + '-rc'] = []
        notes = self.notes()
        self.assertEqual(notes['status'], 'ok')
        self.assertEqual([r['tag'] for r in notes['releases']], ['v4.6.1', 'v4.6.2'])
        self.assertEqual(len(self.calls()), 4)


if __name__ == '__main__':
    unittest.main(verbosity=2)
