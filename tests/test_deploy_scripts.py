"""Static checks on the Windows launcher and task installer.

These two scripts cannot be executed by a test - running run-digest.ps1 would start a real
digest and send mail - so the checks are on the text that decides the operational behaviour:
the power settings that stopped the task on 2026-10-29 and 2026-11-01, the Interactive logon
that must not be changed as a side effect, and the exit records that make a terminated
launcher distinguishable from a failed CLI.
"""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
INSTALL = ROOT / 'deploy' / 'windows' / 'install-task.ps1'
RUN = ROOT / 'deploy' / 'windows' / 'run-digest.ps1'
SOURCES = ROOT / 'deploy' / 'windows' / 'run-sources.ps1'
START_MODEL = ROOT / 'deploy' / 'windows' / 'start-model.ps1'


def text_of(path):
    return path.read_text(encoding='utf-8')


class InstallTaskTests(unittest.TestCase):
    def settings_call(self):
        """The New-ScheduledTaskSettingsSet invocation, including its continuation lines."""
        text = text_of(INSTALL)
        start = text.index('New-ScheduledTaskSettingsSet')
        return text[start:start + 400]

    def test_battery_switches_are_set_on_the_settings_object(self):
        call = self.settings_call()
        self.assertIn('-DontStopIfGoingOnBatteries', call)
        self.assertIn('-AllowStartIfOnBatteries', call)

    def test_execution_time_limit_is_still_declared(self):
        self.assertIn('-ExecutionTimeLimit', self.settings_call())

    def test_logon_identity_is_not_changed(self):
        text = text_of(INSTALL)
        for flag in ('-User ', '-Password', '-RunLevel', '-Principal'):
            self.assertNotIn(flag, text, 'changing the logon identity is a separate decision')

    def test_the_registered_object_is_read_back(self):
        text = text_of(INSTALL)
        self.assertIn('Get-ScheduledTask -TaskName $TaskName', text)
        self.assertIn('StopIfGoingOnBatteries', text,
                      'the installer must report what the task actually registered')

    def test_the_action_is_unchanged(self):
        text = text_of(INSTALL)
        self.assertIn('run-digest.ps1', text)
        self.assertIn('Register-ScheduledTask', text)


class RunDigestTests(unittest.TestCase):
    def test_every_phase_is_recorded(self):
        text = text_of(RUN)
        for marker in ('Starting Opportunity Radar (run',
                       'start-model',
                       'CLI starting:',
                       'CLI started (pid',
                       'CLI exit code',
                       'Finished Opportunity Radar with exit code'):
            self.assertIn(marker, text, marker)

    def test_a_terminated_launcher_is_detectable(self):
        text = text_of(RUN)
        self.assertIn('launcher-inflight.json', text)
        self.assertIn('WARNING: previous launcher left an unfinished run marker', text)
        self.assertIn('Remove-Item -Path $markerPath', text,
                      'a completed run must clear the marker')

    def test_the_child_pid_is_written_before_waiting(self):
        text = text_of(RUN)
        marker_write = text.index('"cli_pid":')
        wait = text.index('while (-not $proc.HasExited)', marker_write)
        self.assertLess(marker_write, wait,
                        'a terminated launcher must leave the pid of the process it left behind')

    def test_an_unknown_exit_code_is_a_failure(self):
        text = text_of(RUN)
        self.assertIn('$null -eq $proc.ExitCode', text)
        self.assertIn('recorded as failed', text)

    def test_the_exit_code_is_actually_tracked(self):
        # PowerShell 5.1 returns an empty ExitCode on a -PassThru object unless the exit
        # event is enabled; without this line every run would report success.
        self.assertIn('EnableRaisingEvents = $true', text_of(RUN))

    def test_no_early_exit_skips_the_finally_block(self):
        text = text_of(RUN)
        body = text[text.index('try {'):text.index('finally {')]
        statements = re.findall(r'(?m)^\s*exit\b', body)
        self.assertEqual(statements, [], 'an exit statement inside try would skip the finally block')
        self.assertRegex(text, r'\$code = 1', 'the exit code must start as a failure')

    def test_the_business_steps_are_unchanged(self):
        """The launcher must still do the same three things in the same order."""
        text = text_of(RUN)
        order = [text.index('docker compose up -d'),
                 text.index('start-model.ps1'),
                 text.index("'opportunity_radar.cli'")]
        self.assertEqual(order, sorted(order))


class SourceSyncTests(unittest.TestCase):
    def test_the_source_sync_runs_before_the_cli_and_never_blocks_it(self):
        text = text_of(RUN)
        self.assertIn('run-sources.ps1', text)
        self.assertLess(text.index('run-sources.ps1'), text.index("'opportunity_radar.cli'"),
                        'the economic engine must read sources synced by the same run')
        body = text[text.index("Invoke-ChildScript -Name 'run-sources'"):text.index("$phase = 'cli'")]
        self.assertIn('WARNING: source sync reported', body)
        self.assertNotIn('throw', body, 'a source outage must not stop the digest')

    def test_every_source_has_a_status_and_gdelt_is_not_run(self):
        text = text_of(SOURCES)
        for name in ("'sec'", "'eia'", "'federal-register'", "'bls'", "'gdelt'"):
            self.assertIn(name, text)
        steps_block = text.split('$steps = @(')[1].split('$results =')[0]
        self.assertNotIn("'gdelt'", steps_block,
                         'GDELT is frozen and must not be launched by the scheduler')
        self.assertIn("'frozen'", text)

    def test_pilot_sources_are_live_and_missing_config_is_not_success(self):
        text = text_of(SOURCES)
        self.assertIn("'federal-register','--live'", text)
        self.assertIn("'bls','--live'", text)
        self.assertIn("2 { 'not_configured' }", text)
        self.assertIn("default { 'failed' }", text)



class LauncherBudgetTests(unittest.TestCase):
    """Every wait is bounded and the bounds fit inside the task's 300-minute limit.

    A TerminateProcess kill at 11:00 runs no finally block, so an unbounded wait is
    indistinguishable from a hang: that is how 2026-11-04..11-07 lost four runs.
    """

    TASK_LIMIT_SECONDS = 300 * 60

    def ceilings(self):
        text = text_of(RUN)
        pairs = re.findall(r'\$(\w+Seconds)\s*=\s*(\d+)', text)
        return {name: int(value) for name, value in pairs}

    def test_every_wait_is_numeric(self):
        found = self.ceilings()
        for name in ('DockerWaitSeconds', 'ModelTimeoutSeconds',
                     'SourcesTimeoutSeconds', 'CliTimeoutSeconds'):
            self.assertIn(name, found, name)
            self.assertGreater(found[name], 0, name)

    def test_the_ceilings_fit_inside_the_task_limit(self):
        found = self.ceilings()
        total = (found['DockerWaitSeconds'] + found['ModelTimeoutSeconds']
                 + found['SourcesTimeoutSeconds'] + found['CliTimeoutSeconds'])
        self.assertLess(total, self.TASK_LIMIT_SECONDS,
                        'the launcher must fail on its own before the task is killed')

    def test_only_preflight_can_schedule_a_retry(self):
        text = text_of(RUN)
        self.assertIn("$phase -eq 'model' -and $stepExit -eq 75", text)
        self.assertNotIn('15721', text)
        self.assertNotIn('Wait-ComfyIdle', text)
        self.assertNotIn('CPU-only', text)

    def test_a_busy_port_is_reported_as_deferred(self):
        text = text_of(RUN)
        self.assertIn('-ExtraArgs "-MaxWaitSeconds 0 -DeviceMode coordinated -Alias qwen4"', text)
        self.assertIn('this run is deferred', text)
        self.assertIn('$model.exit -eq 75', text)

    def test_child_output_never_travels_through_a_pipeline(self):
        text = text_of(RUN)
        self.assertNotIn('& powershell.exe', text,
                         'a pipeline hands grandchildren the write end and blocks on EOF forever')
        self.assertIn('-RedirectStandardOutput $outFile -RedirectStandardError $errFile', text)

    def test_a_child_holding_its_log_open_does_not_break_the_run(self):
        # llama-server inherits the redirected handle, so the file is still open at read time.
        text = text_of(RUN)
        self.assertIn('FileShare]::ReadWrite', text)
        self.assertNotIn('[IO.File]::ReadAllText(', text)

    def test_the_engine_is_started_when_a_reboot_left_docker_closed(self):
        text = text_of(RUN)
        self.assertIn('Docker Desktop.exe', text)
        self.assertIn('docker engine is not reachable', text)
        self.assertIn('docker engine did not come up within', text)


class StartModelTests(unittest.TestCase):
    def test_the_port_wait_is_shorter_than_the_task_limit(self):
        text = text_of(START_MODEL)
        match = re.search(r'\[int\]\$MaxWaitSeconds\s*=\s*(\d+)', text)
        self.assertIsNotNone(match, 'the port wait must be an explicit default')
        self.assertLess(int(match.group(1)), 300 * 60,
                        'a wait longer than the task limit can only end in a silent kill')

    def test_giving_up_on_a_busy_port_is_its_own_exit_code(self):
        text = text_of(START_MODEL)
        self.assertIn('This run is deferred', text)
        self.assertIn('exit 75', text)


if __name__ == '__main__':
    unittest.main()
