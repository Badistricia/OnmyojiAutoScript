import subprocess
import tempfile
import types
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest import mock

from module.ai_rescue.engine import AIRescueEngine, collect_error_artifacts, parse_category
from module.ai_rescue.guard import RescueGuard
from module.ai_rescue.models import RescueContext, RescuePolicy
from module.ai_rescue.worktree import create_rescue_worktree, finalize_rescue_worktree


def _init_temp_git_repo(repo_dir: Path) -> None:
    subprocess.run(['git', 'init'], cwd=str(repo_dir), check=True, capture_output=True)
    subprocess.run(['git', 'config', 'user.email', 'test@example.com'], cwd=str(repo_dir), check=True, capture_output=True)
    subprocess.run(['git', 'config', 'user.name', 'Test User'], cwd=str(repo_dir), check=True, capture_output=True)
    (repo_dir / 'README.md').write_text('hello\n', encoding='utf-8')
    subprocess.run(['git', 'add', 'README.md'], cwd=str(repo_dir), check=True, capture_output=True)
    subprocess.run(['git', 'commit', '-m', 'init'], cwd=str(repo_dir), check=True, capture_output=True)


class TestAIRescue(unittest.TestCase):
    def test_guard_enforces_per_task_and_global_limits(self):
        with tempfile.TemporaryDirectory() as tmp:
            guard = RescueGuard(state_path=Path(tmp) / 'state.json', max_per_task_24h=2, max_global_24h=3)
            t0 = datetime(2026, 12, 26, 10, 0, 0)

            self.assertEqual(guard.can_trigger('AreaBoss', now=t0)[0], True)
            guard.record('AreaBoss', 'completed', now=t0)
            guard.record('AreaBoss', 'completed', now=t0 + timedelta(minutes=5))

            allowed, reason = guard.can_trigger('AreaBoss', now=t0 + timedelta(minutes=10))
            self.assertFalse(allowed)
            self.assertIn('AreaBoss', reason)

            # Different task still allowed until global cap
            self.assertTrue(guard.can_trigger('Orochi', now=t0 + timedelta(minutes=10))[0])
            guard.record('Orochi', 'completed', now=t0 + timedelta(minutes=10))

            allowed_global, reason_global = guard.can_trigger('Dokan', now=t0 + timedelta(minutes=15))
            self.assertFalse(allowed_global)
            self.assertIn('global', reason_global)

            # After 25h old events expire
            self.assertTrue(guard.can_trigger('AreaBoss', now=t0 + timedelta(hours=25))[0])

    def test_parse_category_and_collect_artifacts(self):
        self.assertEqual(parse_category('CATEGORY: new_popup\n详细分析...'), 'new_popup')
        self.assertEqual(parse_category('category: LOGIC_BUG'), 'logic_bug')
        self.assertEqual(parse_category('no tag here'), 'unknown')

        with tempfile.TemporaryDirectory() as tmp:
            err_dir = Path(tmp)
            for i in range(10):
                (err_dir / f'2026-12-26_10-00-{i:02d}.png').write_bytes(b'png')
            (err_dir / 'log.txt').write_text('\n'.join(f'line {i}' for i in range(200)), encoding='utf-8')

            shots, tail = collect_error_artifacts(err_dir, max_screenshots=8, max_log_lines=10)
            self.assertEqual(len(shots), 8)
            self.assertTrue(shots[-1].name.endswith('09.png'))
            self.assertEqual(len(tail.splitlines()), 10)
            self.assertIn('line 199', tail)

    def test_worktree_isolation_cleans_empty_and_keeps_patch_branch(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / 'repo'
            repo.mkdir()
            _init_temp_git_repo(repo)

            # 1) Empty worktree gets cleaned up and branch deleted
            b1, wt1 = create_rescue_worktree(repo, Path('.ai_rescue_worktrees'), 'AreaBoss', '20261226-1')
            self.assertTrue(wt1.exists())
            has_patch, diff_stat = finalize_rescue_worktree(repo, b1, wt1, 'AreaBoss')
            self.assertFalse(has_patch)
            self.assertEqual(diff_stat, '')
            self.assertFalse(wt1.exists())

            # 2) Patched worktree commits to isolated branch, main repo stays untouched
            b2, wt2 = create_rescue_worktree(repo, Path('.ai_rescue_worktrees'), 'Orochi', '20261226-2')
            (wt2 / 'README.md').write_text('patched\n', encoding='utf-8')
            has_patch2, diff_stat2 = finalize_rescue_worktree(repo, b2, wt2, 'Orochi')
            self.assertTrue(has_patch2)
            self.assertIn('README.md', diff_stat2)
            self.assertFalse(wt2.exists())
            # Main workspace remains untouched
            self.assertEqual((repo / 'README.md').read_text(encoding='utf-8'), 'hello\n')
            branches = subprocess.run(
                ['git', 'branch', '--list', b2], cwd=str(repo), capture_output=True, text=True, check=True
            ).stdout
            self.assertIn(b2, branches)

    def test_engine_triggers_mock_cli_creates_report_and_notifies(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / 'repo'
            repo.mkdir()
            _init_temp_git_repo(repo)

            fake_cli = repo / 'fake_opencode.exe'
            fake_cli.write_text('stub', encoding='utf-8')

            policy = RescuePolicy(
                enable=True,
                opencode_cli=str(fake_cli),
                timeout_seconds=30,
            )
            engine = AIRescueEngine(repo_root=repo, policy=policy)
            notifier = mock.MagicMock()

            def fake_run_cli(worktree_dir, cli_path, prompt_path):
                # Simulate OpenCode writing a fix inside the isolated worktree
                (worktree_dir / 'README.md').write_text('ai-fixed\n', encoding='utf-8')
                return types.SimpleNamespace(
                    returncode=0,
                    stdout='CATEGORY: logic_bug\n已修复边界条件。',
                    stderr='',
                )

            ctx = RescueContext(
                config_name='oas1',
                task='AreaBoss',
                error_type='GameStuckError',
                error_message='Stuck on boss selection',
                failure_count=2,
            )
            with mock.patch.object(engine, '_run_opencode_cli', side_effect=fake_run_cli):
                res = engine.trigger(ctx, notifier=notifier)

            self.assertEqual(res.status, 'completed')
            self.assertEqual(res.category, 'logic_bug')
            self.assertTrue(res.has_patch)
            self.assertIsNotNone(res.branch_name)
            self.assertTrue(res.report_path.exists())
            notifier.push.assert_called_once()
            # Main workspace must still be clean
            self.assertEqual((repo / 'README.md').read_text(encoding='utf-8'), 'hello\n')

    def test_script_tiered_trigger_only_fires_on_second_failure(self):
        from script import Script
        script = Script.__new__(Script)
        script.config_name = 'oas1'
        script.failure_record = {}
        script._last_error_info = {'AreaBoss': {'error': RuntimeError('stuck'), 'error_dir': None}}
        script.ai_rescue_enabled = True
        script._trigger_ai_rescue = mock.MagicMock()

        # 1st failure (Level 1): must NOT trigger AI rescue
        script._record_task_result('AreaBoss', False)
        script._trigger_ai_rescue.assert_not_called()

        # 2nd failure (Level 2): must trigger AI rescue once
        script._record_task_result('AreaBoss', False)
        script._trigger_ai_rescue.assert_called_once()
        self.assertEqual(script._trigger_ai_rescue.call_args.kwargs['failure_count'], 2)

    def test_timeout_writes_report_and_prompt_includes_absolute_python(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp).resolve()
            _init_temp_git_repo(repo)
            fake_cli = repo / 'fake_opencode.exe'
            fake_cli.write_text('', encoding='utf-8')
            policy = RescuePolicy(
                enable=True,
                opencode_cli=str(fake_cli),
                timeout_seconds=15,
                worktree_root=Path('.ai_rescue_worktrees'),
                report_root=Path('log/ai_rescue'),
            )
            engine = AIRescueEngine(repo_root=repo, policy=policy)
            ctx = RescueContext(
                config_name='oas1',
                task='Dokan',
                error_type='GameStuckError',
                error_message='Wait too long',
                log_tail='stuck in page_guild',
                failure_count=2,
            )
            prompt = engine.build_prompt(ctx)
            self.assertIn(str(repo / 'toolkit' / 'python.exe'), prompt)
            self.assertIn(str(repo / 'config' / 'oas1.json'), prompt)

            def fake_timeout(worktree_dir, cli_path, prompt_path):
                raise subprocess.TimeoutExpired(
                    cmd=[str(cli_path)],
                    timeout=15,
                    output='CATEGORY: asset_mismatch\npartial diagnosis text',
                    stderr='stderr tail',
                )

            notifier = mock.MagicMock()
            with mock.patch.object(engine, '_run_opencode_cli', side_effect=fake_timeout):
                res = engine.trigger(ctx, notifier=notifier)

            self.assertEqual(res.status, 'timeout')
            self.assertEqual(res.category, 'asset_mismatch')
            self.assertIsNotNone(res.report_path)
            self.assertTrue(res.report_path.exists())
            text = res.report_path.read_text(encoding='utf-8')
            self.assertIn('partial diagnosis text', text)
            self.assertIn('stderr tail', text)
            notifier.push.assert_called_once()


if __name__ == '__main__':
    unittest.main()
