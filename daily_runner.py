# This Python file uses the following encoding: utf-8
"""One-shot daily batch runner for OnmyojiAutoScript (MuMu12 auto-start + auto-shutdown)."""

import ctypes
import os
import sys


def sanitize_windows_tz() -> bool:
    """Clear IANA TZ env (e.g. 'Asia/Shanghai') on Windows where MSVC ucrtbase falls back to UTC."""
    if sys.platform != 'win32':
        return False
    tz_val = os.environ.get('TZ', '')
    if not tz_val or '/' not in tz_val:
        return False
    os.environ.pop('TZ', None)
    try:
        ucrt = ctypes.CDLL('ucrtbase')
        ucrt._putenv(b'TZ=')
        ucrt._tzset()
    except Exception:
        pass
    return True


sanitize_windows_tz()


import argparse
import json
import re
import subprocess
import time
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import inflection

from module.base.decorator import del_cached_property
from module.config.config import Config, Function
from module.config.utils import convert_to_underscore
from module.device.idle_shutdown import stop_idle_emulator
from module.logger import logger
from module.ocr.rpc import ensure_ocr_server_started
from script import Script


MUMU_NAME_RE = re.compile(r'^MuMuPlayer(?:Global)?-(12|15)\.0-(\d+)$')


def parse_mumu_instance(emulatorinfo_name: str) -> Tuple[str, str]:
    """Parse (android_major, index) from MuMu instance name such as MuMuPlayer-15.0-1."""
    match = MUMU_NAME_RE.fullmatch(emulatorinfo_name or '')
    if not match:
        raise ValueError(f'Unsupported MuMu instance name: {emulatorinfo_name!r}')
    return match.group(1), str(int(match.group(2)))


def get_mumu_manager_path(emulatorinfo_path: str) -> Path:
    launcher = Path(emulatorinfo_path or '')
    if launcher.name.lower() != 'mumunxmain.exe':
        raise ValueError(f'Expected MuMuNxMain.exe path, got: {emulatorinfo_path!r}')
    manager = launcher.with_name('MuMuManager.exe')
    if not manager.exists():
        raise FileNotFoundError(f'MuMuManager.exe not found next to launcher: {manager}')
    return manager


def query_mumu_info(manager_exe: Path, index: str, timeout: int = 10) -> Dict:
    result = subprocess.run(
        [str(manager_exe), 'info', '-v', str(index)],
        capture_output=True,
        check=True,
        timeout=timeout,
        creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
    )
    data = json.loads(result.stdout.decode('utf-8-sig'))
    if not isinstance(data, dict) or data.get('error_code') != 0:
        raise RuntimeError(f'Unexpected MuMuManager info payload: {data!r}')
    return data


def extract_adb_serial(info: Dict) -> Optional[str]:
    host = info.get('adb_host_ip') or '127.0.0.1'
    port = info.get('adb_port')
    if port is None or str(port) in ('', '0'):
        return None
    return f'{host}:{port}'


def ensure_mumu_started(config: Config, boot_timeout: int = 180, poll_interval: float = 3.0) -> Optional[str]:
    """Start the configured MuMu12/15 instance if needed and return its live ADB serial."""
    device_cfg = config.script.device
    if device_cfg.emulatorinfo_type != 'MuMuPlayer12' or not device_cfg.emulatorinfo_path:
        logger.warning('MuMuPlayer12 auto-start not configured; using existing device serial')
        return device_cfg.serial

    version_major, index = parse_mumu_instance(device_cfg.emulatorinfo_name)
    manager = get_mumu_manager_path(device_cfg.emulatorinfo_path)
    info = query_mumu_info(manager, index)

    if not info.get('is_android_started'):
        if not info.get('is_process_started'):
            logger.info(f'Launching MuMu instance {device_cfg.emulatorinfo_name} (index={index}, android={version_major}.0)')
            subprocess.run(
                [str(manager), 'control', '-v', index, 'launch'],
                capture_output=True,
                check=False,
                timeout=30,
                creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
            )
        else:
            logger.info(f'MuMu instance {device_cfg.emulatorinfo_name} is already booting; waiting for Android ready')

        deadline = time.monotonic() + boot_timeout
        while time.monotonic() < deadline:
            time.sleep(poll_interval)
            info = query_mumu_info(manager, index)
            if info.get('is_android_started'):
                break
        else:
            raise TimeoutError(f'MuMu instance {device_cfg.emulatorinfo_name} failed to boot within {boot_timeout}s')

    serial = extract_adb_serial(info)
    if serial and serial != device_cfg.serial:
        logger.info(f'Syncing MuMu live ADB serial: {device_cfg.serial} -> {serial}')
        device_cfg.serial = serial
        config.save()
    return serial or device_cfg.serial


def shutdown_mumu(config: Config, script: Optional[Script] = None) -> bool:
    """Gracefully stop game app (if initialized) and shut down the configured MuMu instance."""
    if script is not None and 'device' in script.__dict__:
        try:
            script.device.app_stop()
        except Exception as exc:
            logger.warning(f'Failed to stop game app cleanly before shutdown: {type(exc).__name__}: {exc}')
        try:
            script.device.release_during_wait()
        except Exception:
            pass
    return bool(stop_idle_emulator(config, logger))


def check_task_time_window(task_cmd: str, config: Optional[Config] = None, now: Optional[datetime] = None) -> Tuple[bool, str]:
    """
    Pre-check well-known weekday/time-of-day availability windows so batch runs
    avoid cold-booting the emulator for closed time-gated activities.
    Returns (is_open, reason).
    """
    current = now or datetime.now()
    weekday = current.weekday()  # 0=Mon .. 6=Sun
    hour = current.hour

    if task_cmd == 'AreaBoss':
        if hour < 7:
            return False, '地域鬼王 00:00-07:00 休战（07:00 后开放）'
        return True, '每日 07:00-24:00 开放'

    if task_cmd == 'RyouToppa':
        if hour < 5:
            return False, '寮突破 00:00-05:00 未刷新（05:00 后开放）'
        return True, '每日 05:00-24:00 开放'

    if task_cmd == 'DemonEncounter':
        if hour < 17 or hour >= 22:
            return False, '逢魔之时 17:00-22:00 开放'
        return True, '每日 17:00-22:00 开放'

    if task_cmd == 'Hunt':
        if weekday <= 3:
            if hour < 19 or hour >= 21:
                return False, '周一~四麒麟 19:00-21:00 开放'
            return True, '麒麟日 19:00-21:00 开放'
        if hour < 19 or hour >= 23:
            return False, '周五~日阴界之门 19:00-23:00 开放'
        return True, '阴界之门日 19:00-23:00 开放'

    if task_cmd == 'Dokan':
        mon_to_thu = True
        if config is not None:
            dokan_cfg = getattr(getattr(config, 'dokan', None), 'dokan_config', None)
            if dokan_cfg is not None:
                mon_to_thu = bool(getattr(dokan_cfg, 'monday_to_thursday', True))
        if mon_to_thu and weekday >= 4:
            return False, '道馆已配置仅周一~四开放'
        if hour < 19 or hour >= 23:
            return False, '道馆 19:00-23:00 开放'
        return True, '道馆开放时段内'

    if task_cmd == 'GuildActivityMonitor':
        if hour < 19 or hour >= 22:
            return False, '阴阳寮活动看门狗仅在 19:00-22:00 运行'
        return True, '阴阳寮活动晚间监控时段内'

    if task_cmd == 'AbyssShadows':
        if weekday < 4:
            return False, '狭间暗域仅周五~日开放'
        if hour < 19 or hour >= 22:
            return False, '狭间暗域 19:00-22:00 开放'
        return True, '狭间暗域开放时段内'

    if task_cmd == 'DemonRetreat':
        if weekday != 5:
            return False, '首领退治仅周六开放'
        if hour < 19 or hour >= 22:
            return False, '首领退治周六 19:00-22:00 开放'
        return True, '首领退治开放时段内'

    return True, '全天开放'


def collect_due_tasks(
    config: Config,
    now: Optional[datetime] = None,
    only_tasks: Optional[List[str]] = None,
    respect_windows: bool = True,
) -> List[str]:
    """Return task commands to execute in priority order."""
    if only_tasks:
        return [inflection.camelize(t.strip()) for t in only_tasks if t.strip()]

    now = now or datetime.now()
    config.update_scheduler()
    due: List[str] = []
    courtyard_enabled = False
    for func in config.pending_task:
        if func.command == 'Restart':
            continue
        if func.command == 'CourtyardAffairs' and func.enable:
            courtyard_enabled = True
        if func.enable and func.next_run <= now:
            if respect_windows:
                is_open, reason = check_task_time_window(func.command, config=config, now=now)
                if not is_open:
                    logger.info(f'Skip `{func.command}` outside active window: {reason}')
                    continue
            due.append(func.command)
    # Also check waiting_task for CourtyardAffairs during evening batch (17:00-23:00)
    # so evening courtyard rewards are collected even if next_run is set to next morning.
    if not courtyard_enabled:
        for func in getattr(config, 'waiting_task', []):
            if func.command == 'CourtyardAffairs' and func.enable:
                courtyard_enabled = True
                break
    if courtyard_enabled and 17 <= now.hour < 23 and 'CourtyardAffairs' not in due:
        due.insert(0, 'CourtyardAffairs')
    return due


def _bind_current_task(script: Script, task_cmd: str) -> None:
    """Bind script.config.task and running_task so OAS BaseTask task-name guards match."""
    task_key = convert_to_underscore(task_cmd)
    task_obj = getattr(getattr(script.config, 'model', None), task_key, None)
    if task_obj is not None and hasattr(task_obj, 'dict'):
        script.config.task = Function(task_key, task_obj.dict())
        script.config.model.running_task = task_cmd


def _execute_single_task(script: Script, task_cmd: str) -> Dict:
    t0 = time.monotonic()
    logger.hr(f'Batch Task: {task_cmd}', level=1)
    script.device.stuck_record_clear()
    script.device.click_record_clear()
    _bind_current_task(script, task_cmd)
    ok = False
    error_msg = None
    try:
        res = script.run(task_cmd)
        ok = res is not False
    except SystemExit as exc:
        ok = exc.code in (0, None)
        error_msg = f'SystemExit({exc.code})'
    except Exception as exc:
        ok = False
        error_msg = f'{type(exc).__name__}: {exc}'
    finally:
        if hasattr(getattr(script.config, 'model', None), 'running_task'):
            script.config.model.running_task = ''
    elapsed = round(time.monotonic() - t0, 2)
    return {'task': task_cmd, 'success': ok, 'elapsed_s': elapsed, 'error': error_msg}
def save_run_summary(summary: Dict, output_dir: Path = Path('log/daily_runs')) -> Path:
    output_dir.mkdir(parents=True, exist_ok=True)
    ts = datetime.now().strftime('%Y-%m-%d_%H-%M-%S')
    path = output_dir / f'{ts}.json'
    path.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding='utf-8')
    return path


def run_daily_batch(
    config_name: str = 'oas1',
    only_tasks: Optional[List[str]] = None,
    dry_run: bool = False,
    keep_open: bool = False,
    no_ai_rescue: bool = False,
    boot_timeout: int = 180,
) -> int:
    logger.set_file_logger(config_name, do_cleanup=True)
    started_at = datetime.now()
    config = Config(config_name=config_name)
    due_tasks = collect_due_tasks(config, now=started_at, only_tasks=only_tasks)

    logger.hr(f'Daily Batch Runner ({config_name})', level=0)
    logger.info(f'Configured emulator: {config.script.device.emulatorinfo_name} @ {config.script.device.serial}')
    logger.info(f'Planned tasks ({len(due_tasks)}): {due_tasks}')

    if dry_run:
        mumu_state = None
        if config.script.device.emulatorinfo_type == 'MuMuPlayer12' and config.script.device.emulatorinfo_path:
            _, index = parse_mumu_instance(config.script.device.emulatorinfo_name)
            manager = get_mumu_manager_path(config.script.device.emulatorinfo_path)
            mumu_state = query_mumu_info(manager, index)
        all_due_raw = collect_due_tasks(config, now=started_at, only_tasks=only_tasks, respect_windows=False)
        skipped_by_window = {}
        if not only_tasks:
            for cmd in all_due_raw:
                is_open, reason = check_task_time_window(cmd, config=config, now=started_at)
                if not is_open:
                    skipped_by_window[cmd] = reason
        print(json.dumps({
            'config_name': config_name,
            'dry_run': True,
            'emulator': {
                'name': config.script.device.emulatorinfo_name,
                'path': config.script.device.emulatorinfo_path,
                'serial': config.script.device.serial,
                'live_info': mumu_state,
            },
            'planned_tasks': due_tasks,
            'skipped_by_window': skipped_by_window,
        }, ensure_ascii=False, indent=2))
        return 0

    if not due_tasks:
        logger.info('No due tasks to run; exiting cleanly.')
        return 0

    ensure_ocr_server_started()
    live_serial = ensure_mumu_started(config, boot_timeout=boot_timeout)
    logger.info(f'MuMu ready on ADB serial: {live_serial}')

    script = Script(config_name=config_name)
    script.ai_rescue_enabled = not no_ai_rescue
    results: List[Dict] = []
    executed_once = set()
    has_failure = False

    try:
        # Ensure device connection & game launch before iterating tasks
        _ = script.device
        script.run('GameStart')

        if only_tasks:
            queue = list(due_tasks)
            for task_cmd in queue:
                rec = _execute_single_task(script, task_cmd)
                results.append(rec)
                if not rec['success']:
                    has_failure = True
                del_cached_property(script, 'config')
        else:
            # Dynamic due-task loop: supports tasks calling follow-up tasks (e.g. Orochi -> TrueOrochi, Restart)
            # Allow GuildActivityMonitor to re-run up to 3 times per evening batch so it can watch for
            # multiple delayed guild activities (Dokan / AbyssShadows / DemonRetreat) in sequence.
            max_steps = 60
            steps = 0
            task_run_counts: Dict[str, int] = {}
            while steps < max_steps:
                steps += 1
                now = datetime.now()
                pending_due = collect_due_tasks(script.config, now=now)
                next_cmd = None
                for candidate in pending_due:
                    max_runs = 3 if candidate == 'GuildActivityMonitor' else 1
                    if task_run_counts.get(candidate, 0) < max_runs:
                        next_cmd = candidate
                        break
                if next_cmd is None:
                    logger.info('All due tasks have been processed for this batch run.')
                    break

                task_run_counts[next_cmd] = task_run_counts.get(next_cmd, 0) + 1
                executed_once.add(next_cmd)
                rec = _execute_single_task(script, next_cmd)
                results.append(rec)
                if not rec['success']:
                    has_failure = True
                    # Recover game back to main courtyard so a stuck task (e.g. Dokan)
                    # does not leave an unknown screen that breaks subsequent tasks (e.g. Hunt).
                    logger.warning(f'Task `{next_cmd}` failed; running Restart to recover UI before next task.')
                    try:
                        _bind_current_task(script, 'Restart')
                        script.run('Restart')
                    except Exception as restart_exc:
                        logger.warning(f'Recovery Restart failed: {type(restart_exc).__name__}: {restart_exc}')
                del_cached_property(script, 'config')
    finally:
        summary = {
            'config_name': config_name,
            'started_at': started_at.isoformat(timespec='seconds'),
            'finished_at': datetime.now().isoformat(timespec='seconds'),
            'keep_open': keep_open,
            'has_failure': has_failure,
            'results': results,
        }
        report_path = save_run_summary(summary)
        logger.info(f'Daily batch summary saved to: {report_path}')
        if not keep_open:
            logger.info('Shutting down game and MuMu instance...')
            shutdown_mumu(config, script=script)
        else:
            logger.info('Keep-open enabled; leaving game and MuMu running.')

    return 1 if has_failure else 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description='OAS one-shot daily batch runner')
    parser.add_argument('--config', default='oas1', help='Config name under config/ (default: oas1)')
    parser.add_argument('--tasks', default='', help='Comma-separated task names to run explicitly (e.g. CourtyardAffairs,AreaBoss)')
    parser.add_argument('--dry-run', action='store_true', help='Print MuMu status and planned tasks without launching')
    parser.add_argument('--keep-open', action='store_true', help='Do not shut down MuMu after finishing')
    parser.add_argument('--no-ai-rescue', action='store_true', help='Disable AI rescue hook for this run')
    parser.add_argument('--boot-timeout', type=int, default=180, help='Seconds to wait for MuMu Android boot')
    return parser


def main(argv: Optional[List[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    only_tasks = [t.strip() for t in args.tasks.split(',') if t.strip()] if args.tasks else None
    return run_daily_batch(
        config_name=args.config,
        only_tasks=only_tasks,
        dry_run=args.dry_run,
        keep_open=args.keep_open,
        no_ai_rescue=args.no_ai_rescue,
        boot_timeout=args.boot_timeout,
    )


if __name__ == '__main__':
    sys.exit(main())
