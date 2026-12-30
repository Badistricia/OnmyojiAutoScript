import json
import tempfile
import types
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest import mock

import daily_runner
from script import Script


class TestDailyRunner(unittest.TestCase):
    def test_parse_mumu_instance_supports_android_12_and_15(self):
        self.assertEqual(daily_runner.parse_mumu_instance('MuMuPlayer-12.0-2'), ('12', '2'))
        self.assertEqual(daily_runner.parse_mumu_instance('MuMuPlayer-15.0-1'), ('15', '1'))
        self.assertEqual(daily_runner.parse_mumu_instance('MuMuPlayerGlobal-15.0-0'), ('15', '0'))
        with self.assertRaises(ValueError):
            daily_runner.parse_mumu_instance('BlueStacks-1')

    def test_extract_adb_serial(self):
        self.assertEqual(
            daily_runner.extract_adb_serial({'adb_host_ip': '127.0.0.1', 'adb_port': 16416}),
            '127.0.0.1:16416',
        )
        self.assertEqual(daily_runner.extract_adb_serial({'adb_port': 7555}), '127.0.0.1:7555')
        self.assertIsNone(daily_runner.extract_adb_serial({'adb_port': 0}))
        self.assertIsNone(daily_runner.extract_adb_serial({}))

    def test_collect_due_tasks_filters_and_camelizes(self):
        now = datetime(2026, 12, 26, 12, 0, 0)
        fake_cfg = mock.MagicMock()
        fake_cfg.pending_task = [
            types.SimpleNamespace(command='Restart', enable=True, next_run=now - timedelta(minutes=5)),
            types.SimpleNamespace(command='AreaBoss', enable=True, next_run=now - timedelta(minutes=1)),
            types.SimpleNamespace(command='Orochi', enable=True, next_run=now + timedelta(minutes=10)),
            types.SimpleNamespace(command='Dokan', enable=False, next_run=now - timedelta(minutes=2)),
        ]
        self.assertEqual(daily_runner.collect_due_tasks(fake_cfg, now=now), ['AreaBoss'])
        self.assertEqual(
            daily_runner.collect_due_tasks(fake_cfg, now=now, only_tasks=['area_boss', 'HeroTest']),
            ['AreaBoss', 'HeroTest'],
        )

    def test_ensure_emulator_after_wait_accepts_android_15(self):
        script = Script.__new__(Script)
        script._resume_device_check_pending = True
        script._emulator_down = False
        device_settings = types.SimpleNamespace(
            emulatorinfo_type='MuMuPlayer12',
            emulatorinfo_path=r'E:\ForHappy\Simulator\MuMu Player 12\nx_main\MuMuNxMain.exe',
            emulatorinfo_name='MuMuPlayer-15.0-1',
        )
        script.config = types.SimpleNamespace(script=types.SimpleNamespace(device=device_settings))
        script._create_device = mock.MagicMock(return_value='recreated_device')

        stopped_payload = json.dumps({
            'index': '1',
            'android_version': '15.0',
            'error_code': 0,
            'is_process_started': False,
            'is_android_started': False,
        }).encode('utf-8')
        fake_completed = types.SimpleNamespace(stdout=stopped_payload)

        with mock.patch('subprocess.run', return_value=fake_completed):
            script._ensure_emulator_after_wait('AreaBoss')

        script._create_device.assert_called_once()
        self.assertEqual(script.device, 'recreated_device')
        self.assertFalse(script._emulator_down)

    def test_run_daily_batch_executes_each_due_task_once_and_shuts_down(self):
        now = datetime(2026, 12, 26, 12, 0, 0)
        fake_device_cfg = types.SimpleNamespace(
            emulatorinfo_type='MuMuPlayer12',
            emulatorinfo_name='MuMuPlayer-15.0-1',
            emulatorinfo_path=r'E:\MuMu\nx_main\MuMuNxMain.exe',
            serial='127.0.0.1:16416',
        )
        fake_config = types.SimpleNamespace(
            script=types.SimpleNamespace(device=fake_device_cfg),
            pending_task=[
                types.SimpleNamespace(command='CourtyardAffairs', enable=True, next_run=now - timedelta(minutes=1)),
                types.SimpleNamespace(command='AreaBoss', enable=True, next_run=now - timedelta(minutes=1)),
            ],
            update_scheduler=lambda: None,
        )

        fake_script = mock.MagicMock()
        fake_script.config = fake_config
        fake_script.run.return_value = True

        with tempfile.TemporaryDirectory() as tmp:
            with (
                mock.patch.object(daily_runner, 'Config', return_value=fake_config),
                mock.patch.object(daily_runner, 'Script', return_value=fake_script),
                mock.patch.object(daily_runner, 'ensure_ocr_server_started'),
                mock.patch.object(daily_runner, 'ensure_mumu_started', return_value='127.0.0.1:16416'),
                mock.patch.object(daily_runner, 'shutdown_mumu', return_value=True) as mock_shutdown,
                mock.patch.object(daily_runner, 'save_run_summary', return_value=Path(tmp) / 'run.json'),
                mock.patch.object(daily_runner, 'del_cached_property'),
            ):
                rc = daily_runner.run_daily_batch(config_name='oas1', keep_open=False)

        self.assertEqual(rc, 0)
        called_cmds = [c.args[0] for c in fake_script.run.call_args_list]
        assert_expected = ['GameStart', 'CourtyardAffairs', 'AreaBoss']
        self.assertEqual(called_cmds, assert_expected)
        mock_shutdown.assert_called_once()

    def test_area_boss_defers_during_0_to_7_am(self):
        from module.exception import TaskEnd
        from tasks.AreaBoss.script_task import ScriptTask as AreaBossTask

        task = AreaBossTask.__new__(AreaBossTask)
        task.set_next_run = mock.MagicMock()

        # 00:57 -> must defer to 07:05 same day and raise TaskEnd
        with self.assertRaises(TaskEnd):
            task._defer_if_closed(now=datetime(2026, 12, 27, 0, 57, 0))
        task.set_next_run.assert_called_once()
        self.assertEqual(
            task.set_next_run.call_args.kwargs['target'],
            datetime(2026, 12, 27, 7, 5, 0),
        )

        # 07:00 and 20:15 -> allowed
        task.set_next_run.reset_mock()
        task._defer_if_closed(now=datetime(2026, 12, 27, 7, 0, 0))
        task._defer_if_closed(now=datetime(2026, 12, 27, 20, 15, 0))
        task.set_next_run.assert_not_called()

    def test_check_task_time_window_weekday_and_hours(self):
        # Monday 2026-12-28 00:50: AreaBoss closed, Hunt closed, Dokan closed
        mon_night = datetime(2026, 12, 28, 0, 50, 0)
        self.assertFalse(daily_runner.check_task_time_window('AreaBoss', now=mon_night)[0])
        self.assertFalse(daily_runner.check_task_time_window('RyouToppa', now=mon_night)[0])
        self.assertFalse(daily_runner.check_task_time_window('Hunt', now=mon_night)[0])
        self.assertFalse(daily_runner.check_task_time_window('Dokan', now=mon_night)[0])

        # Monday 2026-12-28 20:00: AreaBoss open, Kirin Hunt open, Dokan open, DemonEncounter open
        mon_evening = datetime(2026, 12, 28, 20, 0, 0)
        self.assertTrue(daily_runner.check_task_time_window('AreaBoss', now=mon_evening)[0])
        self.assertTrue(daily_runner.check_task_time_window('Hunt', now=mon_evening)[0])
        self.assertTrue(daily_runner.check_task_time_window('Dokan', now=mon_evening)[0])
        self.assertTrue(daily_runner.check_task_time_window('DemonEncounter', now=mon_evening)[0])

        # Sunday 2026-12-27 21:30: Kirin would be closed, but Sunday Netherworld Hunt (19-23) is OPEN; Dokan (mon-thu) CLOSED
        sun_late = datetime(2026, 12, 27, 21, 30, 0)
        self.assertTrue(daily_runner.check_task_time_window('Hunt', now=sun_late)[0])
        self.assertFalse(daily_runner.check_task_time_window('Dokan', now=sun_late)[0])

    def test_sanitize_windows_tz_clears_iana_tz(self):
        import os
        import sys
        if sys.platform != 'win32':
            return
        os.environ['TZ'] = 'Asia/Shanghai'
        cleared = daily_runner.sanitize_windows_tz()
        self.assertTrue(cleared)
        self.assertNotIn('TZ', os.environ)

    def test_evening_batch_always_includes_courtyard_affairs(self):
        now = datetime(2026, 12, 30, 19, 10, 0)
        fake_cfg = types.SimpleNamespace(
            pending_task=[
                types.SimpleNamespace(command='DemonEncounter', enable=True, next_run=datetime(2026, 12, 30, 17, 0, 0)),
            ],
            waiting_task=[
                types.SimpleNamespace(command='CourtyardAffairs', enable=True, next_run=datetime(2026, 12, 31, 9, 0, 0)),
            ],
            update_scheduler=lambda: None,
        )
        due = daily_runner.collect_due_tasks(fake_cfg, now=now)
        self.assertEqual(due, ['CourtyardAffairs', 'DemonEncounter'])


if __name__ == '__main__':
    unittest.main()
