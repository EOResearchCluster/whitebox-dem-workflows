import importlib.util
import io
import os
import shlex
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import tomllib
import unittest
from pathlib import Path
from unittest import mock


class WorkflowTestCase(unittest.TestCase):
    repo_root = Path(__file__).resolve().parents[1]

    def setUp(self):
        self.environment = os.environ.copy()
        for variable in (
            "FAKE_TOOL_FAIL",
            "FAKE_TOOL_NO_OUTPUT",
            "FAKE_TOOL_EMPTY_OUTPUT",
            "FAKE_TOOL_EXIT_CODE",
            "FAKE_WHITEBOX_MODE",
            "FAKE_WHITEBOX_FAIL_TOOL",
            "BASH_ENV",
            "ENV",
            "WHITEBOX_TOOL_POLICY",
            "WHITEBOX_STEP_LABEL",
        ):
            self.environment.pop(variable, None)
        temporary_directory = tempfile.TemporaryDirectory()
        self.addCleanup(temporary_directory.cleanup)
        self.repo = Path(temporary_directory.name) / "repo"
        shutil.copytree(
            self.repo_root,
            self.repo,
            ignore=shutil.ignore_patterns(".git", ".pixi", "__pycache__", "logs", "outputs"),
        )
        self.dem = self.repo / "dem.tif"
        self.dem.write_text("0\n", encoding="utf-8")
        self.output_dir = self.repo / "outputs" / "test"
        self.output_dir.mkdir(parents=True)
        self.fake_bin = self.repo / "test-bin"
        self.fake_bin.mkdir()
        self.fake_tool = self.fake_bin / "whitebox_tools"
        self.fake_tool.write_text(
            """#!/bin/bash
if [ "$1" = "--version" ]; then
  printf '%s\\n' 'WhiteboxTools fake 1.0'
  exit 0
fi
tool=""
output=""
for argument in "$@"; do
  case "$argument" in
    -r=*)
      tool="${argument#-r=}"
      ;;
    -o=*|--output=*)
      output="${argument#*=}"
      ;;
  esac
done
printf '%s\\n' "fake tool stdout: $tool"
printf '%s\\n' "fake tool stderr: $tool" >&2
if [ "${FAKE_WHITEBOX_FAIL_TOOL:-}" = "$tool" ]; then
  printf '%s\\n' 'fake tool failure' >&2
  exit 7
fi
case "${FAKE_WHITEBOX_MODE:-success}" in
  fail)
    printf '%s\\n' 'fake tool failure' >&2
    exit 7
    ;;
  missing)
    exit 0
    ;;
  empty)
    : > "$output"
    ;;
  no_write)
    exit 0
    ;;
  success)
    printf '%s\\n' "fake output for $tool" > "$output"
    ;;
esac

""",
            encoding="utf-8",
        )
        self.fake_tool.chmod(self.fake_tool.stat().st_mode | stat.S_IXUSR)

    def run_tool(self, mode="success", command=None):
        output = self.output_dir / "result.tif"
        if command is None:
            command = 'whitebox_tools -r=TestTool -o="$OUTPUT" --dem="$DEM"\n'
        environment = self.environment.copy()
        environment["PATH"] = f"{self.fake_bin}:{environment['PATH']}"
        environment["WORKFLOW_ROOT"] = str(self.repo)
        environment["DEM"] = str(self.dem)
        environment["OUTPUT"] = str(output)
        environment["FAKE_WHITEBOX_MODE"] = mode
        return subprocess.run(
            [
                "bash",
                "-c",
                f'source "$WORKFLOW_ROOT/workflow_common.sh" || exit $?\n{command}',
            ],
            cwd=self.repo,
            env=environment,
            text=True,
            capture_output=True,
            check=False,
        )


class WorkflowCommonTests(WorkflowTestCase):
    def test_required_success_creates_nonempty_output(self):
        result = self.run_tool(
            command='whitebox_tools -r=TestTool --output="$OUTPUT" --dem="$DEM"\n'
        )

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(
            (self.output_dir / "result.tif").read_text(encoding="utf-8"),
            "fake output for TestTool\n",
        )
        self.assertIn("fake tool stdout: TestTool", result.stdout)
        self.assertIn("fake tool stderr: TestTool", result.stderr)

    def test_required_nonzero_failure_returns_tool_status(self):
        result = self.run_tool(mode="fail")

        self.assertEqual(result.returncode, 7, result.stderr)
        self.assertIn("required WhiteboxTools step failed", result.stderr)
        self.assertFalse((self.output_dir / "result.tif").exists())

    def test_ambient_optional_policy_cannot_downgrade_required_failure(self):
        self.environment["WHITEBOX_TOOL_POLICY"] = "optional"

        result = self.run_tool(mode="fail")

        self.assertEqual(result.returncode, 7, result.stderr)
        self.assertIn("required WhiteboxTools step failed", result.stderr)
        self.assertFalse((self.output_dir / "result.tif").exists())

    def test_required_missing_output_fails(self):
        result = self.run_tool(mode="missing")

        self.assertNotEqual(result.returncode, 0, result.stderr)
        self.assertIn("required WhiteboxTools output is missing", result.stderr)
        self.assertFalse((self.output_dir / "result.tif").exists())

    def test_required_empty_output_fails(self):
        result = self.run_tool(mode="empty")

        self.assertNotEqual(result.returncode, 0, result.stderr)
        self.assertIn("required WhiteboxTools output is empty", result.stderr)
        self.assertEqual((self.output_dir / "result.tif").stat().st_size, 0)

    def test_required_invocation_removes_stale_output(self):
        output = self.output_dir / "result.tif"
        output.write_text("stale output\n", encoding="utf-8")

        result = self.run_tool(mode="no_write")

        self.assertNotEqual(result.returncode, 0, result.stderr)
        self.assertIn("required WhiteboxTools output is missing", result.stderr)
        self.assertFalse(output.exists())

    def test_optional_failure_warns_and_returns_zero(self):
        result = self.run_tool(
            mode="fail",
            command=(
                'run_optional_whitebox "optional step" '
                '-r=TestTool -o="$OUTPUT" --dem="$DEM"\n'
            ),
        )

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("WARNING: optional WhiteboxTools step failed: optional step", result.stderr)
        self.assertFalse((self.output_dir / "result.tif").exists())


class UtilityFunctionTests(WorkflowTestCase):
    def test_compare_rasters_forwards_both_paths_to_one_python_process(self):
        fake_python = self.fake_bin / "python3"
        fake_python.write_text(
            """#!/bin/bash
printf 'CALL\\n%s\\n' "$#" >> "$PYTHON_ARGS_CAPTURE"
for argument in "$@"; do
  printf '<%s>\\n' "$argument" >> "$PYTHON_ARGS_CAPTURE"
done
cat >> "$PYTHON_SOURCE_CAPTURE"
printf '\\n' >> "$PYTHON_SOURCE_CAPTURE"
""",
            encoding="utf-8",
        )
        fake_python.chmod(fake_python.stat().st_mode | stat.S_IXUSR)
        args_capture = self.output_dir / "python_args.txt"
        source_capture = self.output_dir / "python_source.txt"
        raster_one = self.repo / "raster one.tif"
        raster_two = self.repo / "raster two.tif"
        environment = self.environment.copy()
        environment.update(
            {
                "PATH": f"{self.fake_bin}:{self.environment['PATH']}",
                "WORKFLOW_ROOT": str(self.repo),
                "PYTHON_ARGS_CAPTURE": str(args_capture),
                "PYTHON_SOURCE_CAPTURE": str(source_capture),
                "RASTER_ONE": str(raster_one),
                "RASTER_TWO": str(raster_two),
            }
        )

        result = subprocess.run(
            [
                "bash",
                "-c",
                'source "$WORKFLOW_ROOT/utils.sh" && '
                'compare_rasters "$RASTER_ONE" "$RASTER_TWO"',
            ],
            cwd=self.repo,
            env=environment,
            text=True,
            capture_output=True,
            check=False,
        )

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(
            args_capture.read_text(encoding="utf-8").splitlines(),
            [
                "CALL",
                "3",
                "<->",
                f"<{raster_one}>",
                f"<{raster_two}>",
            ],
        )
        self.assertIn("rasterio.open(r1_path)", source_capture.read_text(encoding="utf-8"))


class NumberedWorkflowTests(WorkflowTestCase):
    def run_numbered_workflow(self, script, arguments, fail_tool=None):
        environment = self.environment.copy()
        environment["PATH"] = f"{self.fake_bin}:{environment['PATH']}"
        environment["FAKE_WHITEBOX_MODE"] = "success"
        environment["FAKE_WHITEBOX_FAIL_TOOL"] = fail_tool or ""
        return subprocess.run(
            ["bash", str(self.repo / script), *map(str, arguments)],
            cwd=self.repo,
            env=environment,
            text=True,
            capture_output=True,
            check=False,
        )

    def test_numbered_workflows_succeed_with_required_sentinels(self):
        hydrology_dir = self.repo / "outputs" / "01_hydrology"
        geomorphometry_dir = self.repo / "outputs" / "02_geomorphometry"
        stream_network_dir = self.repo / "outputs" / "03_stream_network"
        morphometry_dir = self.repo / "outputs" / "04_morphometry"
        hydrology_dir.mkdir(parents=True)
        geomorphometry_dir.mkdir(parents=True)
        (hydrology_dir / "d8_pointer.tif").write_text("sentinel\n", encoding="utf-8")
        (geomorphometry_dir / "slope_degrees.tif").write_text("sentinel\n", encoding="utf-8")
        workflows = [
            (
                "01_hydrology.sh",
                (self.dem, hydrology_dir, geomorphometry_dir),
                hydrology_dir / "d8_pointer.tif",
            ),
            (
                "02_geomorphometry.sh",
                (self.dem, geomorphometry_dir),
                geomorphometry_dir / "slope_degrees.tif",
            ),
            (
                "03_stream_network.sh",
                (self.dem, hydrology_dir, stream_network_dir),
                stream_network_dir / "streams_1000.tif",
            ),
            (
                "04_morphometry.sh",
                (self.dem, morphometry_dir, geomorphometry_dir),
                morphometry_dir / "elevation_histogram.html",
            ),
        ]

        for script, arguments, expected_output in workflows:
            with self.subTest(script=script):
                result = self.run_numbered_workflow(script, arguments)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn("COMPLETED", result.stdout)
                self.assertTrue(expected_output.is_file(), result.stdout)
                self.assertGreater(expected_output.stat().st_size, 0)

    def test_hydrology_skips_slope_indices_when_slope_is_missing(self):
        hydrology_dir = self.repo / "hydrology"
        geomorphometry_dir = self.repo / "geomorphometry"
        geomorphometry_dir.mkdir(parents=True)
        hydrology_dir.mkdir(parents=True)
        for output_name in (
            "wetness_index.tif",
            "stream_power_index.tif",
            "sediment_transport_index.tif",
        ):
            (hydrology_dir / output_name).write_text("stale output\n", encoding="utf-8")

        result = self.run_numbered_workflow(
            "01_hydrology.sh",
            (self.dem, hydrology_dir, geomorphometry_dir),
        )

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(
            result.stdout.count("(Skipped - requires slope from geomorphometry)"),
            3,
        )
        for output_name in (
            "wetness_index.tif",
            "stream_power_index.tif",
            "sediment_transport_index.tif",
        ):
            self.assertFalse((hydrology_dir / output_name).exists())
        for tool_name in ("WetnessIndex", "StreamPowerIndex", "SedimentTransportIndex"):
            self.assertNotIn(f"fake tool stdout: {tool_name}", result.stdout)

    def test_stream_network_requires_all_hydrology_inputs(self):
        required_outputs = ("d8_pointer.tif", "d8_flow_accum.tif", "dem_breached.tif")
        for missing_output in required_outputs:
            with self.subTest(missing_output=missing_output):
                hydrology_dir = self.repo / f"hydrology_missing_{missing_output}"
                stream_network_dir = self.repo / f"stream_network_missing_{missing_output}"
                hydrology_dir.mkdir(parents=True)
                for output_name in required_outputs:
                    if output_name != missing_output:
                        (hydrology_dir / output_name).write_text(
                            "sentinel\n", encoding="utf-8"
                        )

                result = self.run_numbered_workflow(
                    "03_stream_network.sh",
                    (self.dem, hydrology_dir, stream_network_dir),
                )

                self.assertNotEqual(result.returncode, 0)
                self.assertIn("Hydrology output is missing or empty:", result.stdout)
                self.assertIn(missing_output, result.stdout)
                self.assertNotIn("fake tool stdout:", result.stdout)

    def test_hydrology_wetness_index_failure_is_required(self):
        hydrology_dir = self.repo / "hydrology"
        geomorphometry_dir = self.repo / "geomorphometry"
        geomorphometry_dir.mkdir(parents=True)
        (geomorphometry_dir / "slope_degrees.tif").write_text("sentinel\n", encoding="utf-8")

        result = self.run_numbered_workflow(
            "01_hydrology.sh",
            (self.dem, hydrology_dir, geomorphometry_dir),
            fail_tool="WetnessIndex",
        )

        self.assertEqual(result.returncode, 7, result.stderr)
        self.assertIn("ERROR: required WhiteboxTools step failed", result.stderr)
        self.assertNotIn("HYDROLOGY WORKFLOW COMPLETED", result.stdout)

    def test_morphometry_embankment_mapping_failure_is_optional(self):
        morphometry_dir = self.repo / "morphometry"
        geomorphometry_dir = self.repo / "geomorphometry"
        geomorphometry_dir.mkdir(parents=True)

        result = self.run_numbered_workflow(
            "04_morphometry.sh",
            (self.dem, morphometry_dir, geomorphometry_dir),
            fail_tool="EmbankmentMapping",
        )

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(
            "WARNING: optional WhiteboxTools step failed: embankment mapping",
            result.stderr,
        )
        self.assertIn("MORPHOMETRY WORKFLOW COMPLETED", result.stdout)
        self.assertFalse((morphometry_dir / "embankments.tif").exists())


class OrchestratorTests(WorkflowTestCase):
    def load_workflow_manager_module(self):
        module_path = self.repo / "run_workflows.py"
        spec = importlib.util.spec_from_file_location("disposable_run_workflows", module_path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module

    def run_bash_orchestrator(self, fail_tool=None):
        environment = self.environment.copy()
        environment["PATH"] = f"{self.fake_bin}:{environment['PATH']}"
        environment["FAKE_WHITEBOX_MODE"] = "success"
        environment["FAKE_WHITEBOX_FAIL_TOOL"] = fail_tool or ""
        return subprocess.run(
            ["bash", str(self.repo / "run_all_workflows.sh"), str(self.dem)],
            cwd=self.repo,
            env=environment,
            text=True,
            capture_output=True,
            check=False,
        )

    def test_build_workflow_command_uses_absolute_positional_arguments(self):
        module = self.load_workflow_manager_module()
        previous_directory = Path.cwd()
        try:
            os.chdir(self.repo)
            manager = module.WorkflowManager(str(self.dem))
        finally:
            os.chdir(previous_directory)
        builder = getattr(module.WorkflowManager, "build_workflow_command", None)
        workflow_keys = (
            "geomorphometry",
            "hydrology",
            "stream_network",
            "morphometry",
        )
        outputs = {
            "geomorphometry": self.repo / "outputs" / "02_geomorphometry",
            "hydrology": self.repo / "outputs" / "01_hydrology",
            "stream_network": self.repo / "outputs" / "03_stream_network",
            "morphometry": self.repo / "outputs" / "04_morphometry",
        }
        expected = {
            "geomorphometry": [
                "bash",
                str(self.repo / "02_geomorphometry.sh"),
                str(self.dem),
                str(outputs["geomorphometry"]),
            ],
            "hydrology": [
                "bash",
                str(self.repo / "01_hydrology.sh"),
                str(self.dem),
                str(outputs["hydrology"]),
                str(outputs["geomorphometry"]),
            ],
            "stream_network": [
                "bash",
                str(self.repo / "03_stream_network.sh"),
                str(self.dem),
                str(outputs["hydrology"]),
                str(outputs["stream_network"]),
            ],
            "morphometry": [
                "bash",
                str(self.repo / "04_morphometry.sh"),
                str(self.dem),
                str(outputs["morphometry"]),
                str(outputs["geomorphometry"]),
            ],
        }
        actual = (
            {key: builder(manager, key) for key in workflow_keys}
            if builder is not None
            else {}
        )

        self.assertEqual(actual, expected)

    @unittest.skipUnless(os.name == "posix", "requires POSIX process groups")
    def test_run_workflow_terminates_child_tree_after_output_decode_error(self):
        self.fake_tool.write_text(
            """#!/bin/bash
(
  nohup sleep 30 </dev/null >/dev/null 2>&1 &
) &
printf '\\377\\n'
wait
""",
            encoding="utf-8",
        )
        self.fake_tool.chmod(self.fake_tool.stat().st_mode | stat.S_IXUSR)
        module = self.load_workflow_manager_module()
        original_path = os.environ.get("PATH")
        environment_overrides = {
            "PATH": f"{self.fake_bin}:{original_path or ''}",
        }
        original_environment = {
            variable: os.environ.get(variable) for variable in environment_overrides
        }
        started_processes = []
        real_popen = module.subprocess.Popen

        def start_process(command, **kwargs):
            process = real_popen(command, **kwargs)
            started_processes.append(process)
            return process

        os.environ.update(environment_overrides)
        try:
            manager = module.WorkflowManager(str(self.dem))
            with mock.patch.object(
                module.subprocess, "Popen", side_effect=start_process
            ):
                success, _, log_file = manager.run_workflow("geomorphometry")

            self.assertFalse(success, log_file)
            self.assertEqual(len(started_processes), 1)
            with self.assertRaises(ProcessLookupError):
                os.killpg(started_processes[0].pid, 0)
        finally:
            for process in started_processes:
                try:
                    os.killpg(process.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                try:
                    process.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    process.terminate()
                    process.wait(timeout=2)
                if process.stdout is not None:
                    process.stdout.close()
            for variable, original_value in original_environment.items():
                if original_value is None:
                    os.environ.pop(variable, None)
                else:
                    os.environ[variable] = original_value

    @unittest.skipUnless(os.name == "posix", "requires POSIX process groups")
    def test_run_workflow_cleans_child_tree_before_reraising_keyboard_interrupt(self):
        self.fake_tool.write_text(
            """#!/bin/bash
(
  nohup sleep 30 </dev/null >/dev/null 2>&1 &
) &
printf '%s\\n' 'FAKE_READY'
wait
""",
            encoding="utf-8",
        )
        self.fake_tool.chmod(self.fake_tool.stat().st_mode | stat.S_IXUSR)
        module = self.load_workflow_manager_module()
        real_popen = module.subprocess.Popen
        started_processes = []

        class InterruptingStream:
            def __init__(self, stream):
                self.stream = stream

            def __iter__(self):
                return self

            def __next__(self):
                line = self.stream.readline()
                if line == "FAKE_READY\n":
                    raise KeyboardInterrupt
                if not line:
                    raise RuntimeError("fake tool exited before descendant was ready")
                return line

            def close(self):
                self.stream.close()

        def start_interrupting_process(command, **kwargs):
            process = real_popen(command, **kwargs)
            process.stdout = InterruptingStream(process.stdout)
            started_processes.append(process)
            return process

        environment_overrides = {
            "PATH": f"{self.fake_bin}:{os.environ.get('PATH', '')}",
            "FAKE_WHITEBOX_FAIL_TOOL": "",
        }
        original_environment = {
            variable: os.environ.get(variable) for variable in environment_overrides
        }
        os.environ.update(environment_overrides)
        try:
            manager = module.WorkflowManager(str(self.dem))
            with mock.patch.object(
                module.subprocess, "Popen", side_effect=start_interrupting_process
            ):
                with self.assertRaises(KeyboardInterrupt):
                    manager.run_workflow("geomorphometry")

            self.assertEqual(len(started_processes), 1)
            with self.assertRaises(ProcessLookupError):
                os.killpg(started_processes[0].pid, 0)
        finally:
            for process in started_processes:
                try:
                    os.killpg(process.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                try:
                    process.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    process.terminate()
                    process.wait(timeout=2)
                if process.stdout is not None:
                    process.stdout.close()
            for variable, original_value in original_environment.items():
                if original_value is None:
                    os.environ.pop(variable, None)
                else:
                    os.environ[variable] = original_value

    def test_run_workflow_uses_windows_process_tree_cleanup(self):
        module = self.load_workflow_manager_module()
        manager = module.WorkflowManager(str(self.dem))
        calls = []

        class InvalidOutput:
            def __iter__(self):
                raise UnicodeDecodeError(
                    "utf-8", b"\xff", 0, 1, "invalid start byte"
                )

            def close(self):
                calls.append(("close",))

        class FakeProcess:
            pid = 1234
            returncode = None
            stdout = InvalidOutput()

            def terminate(self):
                calls.append(("terminate",))
                self.returncode = -15

            def kill(self):
                calls.append(("kill",))
                self.returncode = -9

            def wait(self, timeout=None):
                calls.append(("wait", timeout))
                if self.returncode is None:
                    self.returncode = -1
                return self.returncode

        process = FakeProcess()
        creation_flag = 512

        def start_process(command, **kwargs):
            calls.append(("popen", command, kwargs))
            return process

        def run_taskkill(command, **kwargs):
            calls.append(("taskkill", command, kwargs))
            process.returncode = -9
            return subprocess.CompletedProcess(command, 0)

        with (
            mock.patch.object(module.os, "name", "nt"),
            mock.patch.object(
                module.subprocess,
                "CREATE_NEW_PROCESS_GROUP",
                creation_flag,
                create=True,
            ),
            mock.patch.object(
                module.subprocess, "Popen", side_effect=start_process
            ),
            mock.patch.object(
                module.subprocess, "run", side_effect=run_taskkill
            ) as taskkill,
        ):
            success, _, _ = manager.run_workflow("geomorphometry")

        popen_call = next(call for call in calls if call[0] == "popen")
        self.assertFalse(success)
        self.assertEqual(popen_call[2].get("creationflags"), creation_flag)
        self.assertNotIn("start_new_session", popen_call[2])
        taskkill.assert_called_once_with(
            ["taskkill", "/PID", str(process.pid), "/T", "/F"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
            timeout=1,
        )
        self.assertNotIn("terminate", [call[0] for call in calls])

    def test_run_workflow_falls_back_to_ctrl_break_when_taskkill_fails(self):
        module = self.load_workflow_manager_module()
        manager = module.WorkflowManager(str(self.dem))
        calls = []
        break_event = 1

        class InvalidOutput:
            def __iter__(self):
                raise UnicodeDecodeError(
                    "utf-8", b"\xff", 0, 1, "invalid start byte"
                )

            def close(self):
                calls.append(("close",))

        class FakeProcess:
            pid = 1234
            returncode = None
            stdout = InvalidOutput()

            def send_signal(self, signal_value):
                calls.append(("send_signal", signal_value))
                self.returncode = -signal_value

            def wait(self, timeout=None):
                calls.append(("wait", timeout))
                if self.returncode is None:
                    self.returncode = -1
                return self.returncode

            def kill(self):
                calls.append(("kill",))
                self.returncode = -9

        process = FakeProcess()
        creation_flag = 512

        def start_process(command, **kwargs):
            calls.append(("popen", command, kwargs))
            return process

        def run_taskkill(command, **kwargs):
            calls.append(("taskkill", command, kwargs))
            return subprocess.CompletedProcess(command, 1)

        with (
            mock.patch.object(module.os, "name", "nt"),
            mock.patch.object(
                module.subprocess,
                "CREATE_NEW_PROCESS_GROUP",
                creation_flag,
                create=True,
            ),
            mock.patch.object(
                module.subprocess, "Popen", side_effect=start_process
            ),
            mock.patch.object(
                module.subprocess, "run", side_effect=run_taskkill
            ) as taskkill,
            mock.patch.object(
                module.signal, "CTRL_BREAK_EVENT", break_event, create=True
            ),
        ):
            success, _, _ = manager.run_workflow("geomorphometry")

        self.assertFalse(success)
        taskkill.assert_called_once()
        self.assertIn(("send_signal", break_event), calls)
        send_index = calls.index(("send_signal", break_event))
        wait_index = next(
            index for index, call in enumerate(calls) if call[0] == "wait"
        )
        self.assertLess(send_index, wait_index)
        self.assertNotIn("kill", [call[0] for call in calls])

    def test_python_repeated_workflows_create_distinct_logs(self):
        module = self.load_workflow_manager_module()
        datetime_type = module.datetime
        fixed_timestamp = datetime_type(2026, 1, 2, 3, 4, 5, 123456)

        class FixedDateTime:
            @classmethod
            def now(cls):
                return fixed_timestamp

        original_path = os.environ.get("PATH")
        os.environ["PATH"] = f"{self.fake_bin}:{original_path or ''}"
        module.datetime = FixedDateTime
        try:
            first_result = module.WorkflowManager(str(self.dem)).run_workflow(
                "geomorphometry"
            )
            second_result = module.WorkflowManager(str(self.dem)).run_workflow(
                "geomorphometry"
            )
        finally:
            module.datetime = datetime_type
            if original_path is None:
                os.environ.pop("PATH", None)
            else:
                os.environ["PATH"] = original_path

        logs = list((self.repo / "logs").glob("*.log"))
        self.assertTrue(first_result[0], first_result[2])
        self.assertTrue(second_result[0], second_result[2])
        self.assertNotEqual(first_result[2], second_result[2])
        self.assertEqual(len(logs), 2, logs)

    def test_output_file_counts_exclude_directories(self):
        module = self.load_workflow_manager_module()
        manager = module.WorkflowManager(str(self.dem))
        output_dir = self.repo / "outputs" / "02_geomorphometry"
        output_dir.mkdir(parents=True)
        (output_dir / "one.tif").write_text("data\n", encoding="utf-8")
        (output_dir / "nested").mkdir()
        output = io.StringIO()

        with mock.patch("sys.stdout", output):
            manager.print_summary({"total_duration": 0.0})

        self.assertRegex(output.getvalue(), r"(?m)^\s*geomorphometry\s+1 files$")

    def test_bash_repeated_runs_create_distinct_logs(self):
        real_date = shutil.which("date")
        self.assertIsNotNone(real_date)
        date_tool = self.fake_bin / "date"
        date_tool.write_text(
            f"""#!/bin/bash
if [ "$1" = "+%Y%m%d_%H%M%S" ]; then
  printf '%s\\n' '20000102_030405'
else
  exec {shlex.quote(real_date)} "$@"
fi
""",
            encoding="utf-8",
        )
        date_tool.chmod(0o755)

        first_result = self.run_bash_orchestrator()
        second_result = self.run_bash_orchestrator()
        logs = list((self.repo / "logs").glob("*.log"))

        self.assertEqual(first_result.returncode, 0, first_result.stderr)
        self.assertEqual(second_result.returncode, 0, second_result.stderr)
        self.assertEqual(len(logs), 8, logs)

    def test_python_all_stops_and_fails_after_geomorphometry_error(self):
        environment = self.environment.copy()
        environment["PATH"] = f"{self.fake_bin}:{environment['PATH']}"
        environment["FAKE_WHITEBOX_MODE"] = "success"
        environment["FAKE_WHITEBOX_FAIL_TOOL"] = "Slope"

        result = subprocess.run(
            [sys.executable, "run_workflows.py", "--all", "--dem", str(self.dem)],
            cwd=self.repo,
            env=environment,
            text=True,
            capture_output=True,
            check=False,
        )
        output = result.stdout + result.stderr
        logs = list((self.repo / "logs").glob("*.log"))

        self.assertEqual(
            {
                "returns_nonzero": result.returncode != 0,
                "records_geomorphometry_failure": (
                    "Geomorphometry Analysis" in output and "FAILED" in output
                ),
                "starts_hydrology": "Starting Hydrological Analysis" in output,
                "workflow_log_count": len(logs),
            },
            {
                "returns_nonzero": True,
                "records_geomorphometry_failure": True,
                "starts_hydrology": False,
                "workflow_log_count": 1,
            },
            output,
        )

    def test_bash_all_reports_success_after_all_fake_workflows(self):
        result = self.run_bash_orchestrator()
        output = result.stdout + result.stderr
        logs = list((self.repo / "logs").glob("*.log"))

        self.assertEqual(
            {
                "returns_zero": result.returncode == 0,
                "reports_all_success": "All workflows completed" in output,
                "workflow_log_count": len(logs),
            },
            {
                "returns_zero": True,
                "reports_all_success": True,
                "workflow_log_count": 4,
            },
            output,
        )
        for workflow_name in (
            "Geomorphometry Workflow",
            "Hydrology Workflow",
            "Stream Network Analysis Workflow",
            "Morphometry Workflow",
        ):
            self.assertIn(f"{workflow_name} completed successfully", output)
        self.assertIn("Total execution time", output)
        for output_name in (
            "01_hydrology",
            "02_geomorphometry",
            "03_stream_network",
            "04_morphometry",
        ):
            self.assertIn(str(self.repo / "outputs" / output_name), output)
        self.assertIn("Log files saved to", output)
        for count_label in (
            "Hydrology:",
            "Geomorphometry:",
            "Stream Network:",
            "Morphometry:",
        ):
            self.assertRegex(output, rf"(?m)^\s*{count_label}\s+\d+ files$")

    def test_bash_all_propagates_geomorphometry_failure_and_stops(self):
        result = self.run_bash_orchestrator(fail_tool="Slope")
        output = result.stdout + result.stderr
        logs = list((self.repo / "logs").glob("*.log"))

        self.assertEqual(
            {
                "returns_zero": result.returncode == 0,
                "reports_all_success": "All workflows completed" in output,
                "reports_processing_complete": "PROCESSING COMPLETE" in output,
                "starts_hydrology": "HYDROLOGY WORKFLOW STARTED" in output,
                "workflow_log_count": len(logs),
            },
            {
                "returns_zero": False,
                "reports_all_success": False,
                "reports_processing_complete": False,
                "starts_hydrology": False,
                "workflow_log_count": 1,
            },
            output,
        )
        self.assertIn("Check log file:", output)
        self.assertIn(str(logs[0]), output)

    def test_processing_free_cli_commands_succeed(self):
        mpl_config = self.repo / "mplconfig"
        mpl_config.mkdir()
        environment = self.environment.copy()
        environment["MPLCONFIGDIR"] = str(mpl_config)
        commands = (
            (
                (sys.executable, "run_workflows.py", "--list"),
                "Available Workflows:",
            ),
            (
                (sys.executable, "run_workflows.py", "--help"),
                "usage:",
            ),
            (
                (sys.executable, "tiffplot.py", "--help"),
                "usage:",
            ),
            (
                (sys.executable, "view_raster.py", "--help"),
                "usage:",
            ),
        )

        for command, expected_marker in commands:
            with self.subTest(command=command[1:]):
                result = subprocess.run(
                    command,
                    cwd=self.repo,
                    env=environment,
                    text=True,
                    capture_output=True,
                    check=False,
                )
                output = result.stdout + result.stderr
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertTrue(output.strip(), output)
                self.assertIn(expected_marker, output)

        workflow_logs = list(self.repo.rglob("*.log"))
        generated_pngs = list(self.repo.rglob("*.png"))
        self.assertEqual(workflow_logs, [])
        self.assertEqual(generated_pngs, [])


class PixiTaskTests(WorkflowTestCase):
    source_pixi_path = Path(__file__).resolve().parents[1] / "pixi.toml"

    def setUp(self):
        super().setUp()
        self.pixi_path = self.repo / "pixi.toml"
        shutil.copy2(self.source_pixi_path, self.pixi_path)
        self.tasks = tomllib.loads(
            self.pixi_path.read_text(encoding="utf-8")
        )["tasks"]

    def task_argv(self, task_name):
        task = self.tasks[task_name]
        command = task["cmd"] if isinstance(task, dict) else task
        if isinstance(command, str):
            return shlex.split(command)
        return list(command)

    def test_individual_workflow_tasks_propagate_required_failures(self):
        workflows = {
            "hydrology": "BreachDepressions",
            "geomorphometry": "Slope",
            "stream-network": "ExtractStreams",
            "morphometry": "RasterHistogram",
        }
        for task_name, first_tool in workflows.items():
            with self.subTest(task=task_name):
                logs_dir = self.repo / "logs"
                shutil.rmtree(logs_dir, ignore_errors=True)
                if task_name == "stream-network":
                    hydrology_dir = self.repo / "outputs" / "01_hydrology"
                    hydrology_dir.mkdir(parents=True, exist_ok=True)
                    (hydrology_dir / "d8_pointer.tif").write_text(
                        "sentinel\n", encoding="utf-8"
                    )
                environment = self.environment.copy()
                environment["PATH"] = f"{self.fake_bin}:{environment['PATH']}"
                environment["FAKE_WHITEBOX_FAIL_TOOL"] = first_tool

                result = subprocess.run(
                    self.task_argv(task_name),
                    cwd=self.repo,
                    env=environment,
                    text=True,
                    capture_output=True,
                    check=False,
                )

                self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
                logs = list(logs_dir.glob("*.log"))
                self.assertEqual(len(logs), 1, logs)
                self.assertGreater(logs[0].stat().st_size, 0)

    def test_test_task_runs_unittest_discovery(self):
        self.assertIn("test", self.tasks)
        self.assertEqual(
            self.tasks["test"],
            "python -m unittest discover -s tests -p 'test_*.py'",
        )


if __name__ == "__main__":
    unittest.main()
