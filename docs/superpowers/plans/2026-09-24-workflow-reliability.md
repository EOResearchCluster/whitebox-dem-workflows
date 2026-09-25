# Workflow Reliability Optimization Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make every required WhiteboxTools step, orchestrator, and Pixi entry point report failure accurately while preserving the existing workflow interface and outputs.

**Architecture:** A sourced Bash compatibility layer shadows the external `whitebox_tools` command, extracts each tool and primary output from the existing argument shape, and validates both process status and output creation. The numbered scripts retain their current commands; the Bash and Python orchestrators gain fail-fast behavior and exact argument mapping. Standard-library `unittest` tests run disposable repository copies against a fake WhiteboxTools executable.

**Tech Stack:** Bash, Python 3.11+, `unittest`, `tomllib`, Pixi, WhiteboxTools

**Repository rule:** Do not create commits unless the user explicitly requests one. Use diff checkpoints instead of commit steps.

---

## File Structure

- Create `workflow_common.sh`: strict Bash setup, WhiteboxTools compatibility wrapper, output validation, and required/optional policy.
- Create `tests/test_workflow_reliability.py`: temporary repository fixture, fake WhiteboxTools executable, regression tests, and command-vector checks.
- Modify `01_hydrology.sh`: source shared policy and use the optional geomorphology directory.
- Modify `02_geomorphometry.sh`: source shared policy.
- Modify `03_stream_network.sh`: source shared policy.
- Modify `04_morphometry.sh`: source shared policy and classify embankment mapping as optional.
- Modify `run_all_workflows.sh`: strict mode, absolute sibling script paths, logged fail-fast orchestration, and accurate success reporting.
- Modify `run_workflows.py`: absolute repository paths, exact command construction, stable iteration, and nonzero process status.
- Modify `pixi.toml`: `pipefail` for logged tasks and a standard-library test task.
- Modify `README.md`: current usage, test command, and corrected limitations.
- Modify `AGENTS.md`: current automated test and verification contract.

### Task 1: Add the shared WhiteboxTools policy with failing tests

**Files:**
- Create: `tests/test_workflow_reliability.py`
- Create: `workflow_common.sh`
- Modify: `01_hydrology.sh:1-4`
- Modify: `02_geomorphometry.sh:1-4`
- Modify: `03_stream_network.sh:1-4`
- Modify: `04_morphometry.sh:1-4`

- [ ] **Step 1: Create the fake-tool test harness and policy tests**

Verify the repository root, then create the test directory:

```bash
ls -ld . && mkdir -p tests
```

Create `tests/test_workflow_reliability.py` with:

```python
#!/usr/bin/env python3

import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path


REPOSITORY_ROOT = Path(__file__).resolve().parents[1]
REPOSITORY_FILES = (
    "01_hydrology.sh",
    "02_geomorphometry.sh",
    "03_stream_network.sh",
    "04_morphometry.sh",
    "run_all_workflows.sh",
    "run_workflows.py",
    "workflow_common.sh",
)
FAKE_WHITEBOX_TOOLS = """#!/usr/bin/env bash
set -euo pipefail

if [[ "${1:-}" == "--version" ]]; then
  printf 'WhiteboxTools fake 1.0\\n'
  exit 0
fi

tool_name=""
output_path=""
for argument in "$@"; do
  case "$argument" in
    -r=*) tool_name="${argument#-r=}" ;;
    -o=*) output_path="${argument#-o=}" ;;
  esac
done

printf '%s\\n' "$*" >> "${FAKE_TOOL_LOG:-/dev/null}"

if [[ "${FAKE_TOOL_FAIL:-}" == "$tool_name" ]]; then
  printf 'fake failure for %s\\n' "$tool_name" >&2
  exit "${FAKE_TOOL_EXIT_CODE:-7}"
fi

if [[ "${FAKE_TOOL_NO_OUTPUT:-}" == "$tool_name" ]]; then
  exit 0
fi

if [[ -z "$output_path" ]]; then
  printf 'fake tool did not receive an output path\\n' >&2
  exit 2
fi

mkdir -p "$(dirname -- "$output_path")"
if [[ "${FAKE_TOOL_EMPTY_OUTPUT:-}" == "$tool_name" ]]; then
  : > "$output_path"
else
  printf 'fake output\\n' > "$output_path"
fi
"""


class WorkflowTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary_directory.cleanup)
        self.repository = Path(self.temporary_directory.name) / "repository"
        self.repository.mkdir()

        for name in REPOSITORY_FILES:
            source = REPOSITORY_ROOT / name
            if source.exists():
                shutil.copy2(source, self.repository / name)

        self.fake_bin = Path(self.temporary_directory.name) / "bin"
        self.fake_bin.mkdir()
        fake_tool = self.fake_bin / "whitebox_tools"
        fake_tool.write_text(FAKE_WHITEBOX_TOOLS)
        fake_tool.chmod(0o755)

        self.dem = self.repository / "test-dem.tif"
        self.write(self.dem, "fake dem")
        self.environment = os.environ.copy()
        self.environment["PATH"] = (
            f"{self.fake_bin}{os.pathsep}{self.environment.get('PATH', '')}"
        )

    def write(self, path: Path, content: str = "fake") -> Path:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content)
        return path

    def run_command(
        self,
        command: list[str],
        environment: dict[str, str] | None = None,
    ) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            command,
            cwd=self.repository,
            env=environment or self.environment,
            text=True,
            capture_output=True,
            check=False,
        )

    def run_bash(
        self,
        script: str,
        environment: dict[str, str] | None = None,
    ) -> subprocess.CompletedProcess[str]:
        return self.run_command(["bash", "-c", script], environment)

    def run_workflow(
        self,
        script: str,
        *arguments: str,
        environment: dict[str, str] | None = None,
    ) -> subprocess.CompletedProcess[str]:
        return self.run_command(
            ["bash", str(self.repository / script), *arguments],
            environment,
        )


class WorkflowCommonTests(WorkflowTestCase):
    def invoke_test_tool(
        self,
        output: Path,
        environment: dict[str, str] | None = None,
    ) -> subprocess.CompletedProcess[str]:
        command = (
            f'source "{self.repository / "workflow_common.sh"}"; '
            f'whitebox_tools --wd=. -r=TestTool -o="{output}"'
        )
        return self.run_bash(command, environment)

    def test_required_success_requires_nonempty_output(self) -> None:
        output = self.repository / "outputs" / "test.tif"

        result = self.invoke_test_tool(output)

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(output.is_file())
        self.assertGreater(output.stat().st_size, 0)

    def test_required_nonzero_status_fails(self) -> None:
        output = self.repository / "outputs" / "test.tif"
        environment = self.environment.copy()
        environment["FAKE_TOOL_FAIL"] = "TestTool"
        environment["FAKE_TOOL_EXIT_CODE"] = "9"

        result = self.invoke_test_tool(output, environment)

        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Required step failed", result.stderr)
        self.assertFalse(output.exists())

    def test_required_missing_output_fails(self) -> None:
        output = self.repository / "outputs" / "test.tif"
        environment = self.environment.copy()
        environment["FAKE_TOOL_NO_OUTPUT"] = "TestTool"

        result = self.invoke_test_tool(output, environment)

        self.assertNotEqual(result.returncode, 0)
        self.assertIn("did not produce a nonempty output", result.stderr)
        self.assertFalse(output.exists())

    def test_required_empty_output_fails(self) -> None:
        output = self.repository / "outputs" / "test.tif"
        environment = self.environment.copy()
        environment["FAKE_TOOL_EMPTY_OUTPUT"] = "TestTool"

        result = self.invoke_test_tool(output, environment)

        self.assertNotEqual(result.returncode, 0)
        self.assertIn("did not produce a nonempty output", result.stderr)
        self.assertTrue(output.exists())
        self.assertEqual(output.stat().st_size, 0)

    def test_stale_output_is_removed_before_required_tool(self) -> None:
        output = self.write(self.repository / "outputs" / "test.tif", "stale")
        environment = self.environment.copy()
        environment["FAKE_TOOL_NO_OUTPUT"] = "TestTool"

        result = self.invoke_test_tool(output, environment)

        self.assertNotEqual(result.returncode, 0)
        self.assertFalse(output.exists())

    def test_optional_failure_warns_and_returns_zero(self) -> None:
        output = self.repository / "outputs" / "test.tif"
        environment = self.environment.copy()
        environment["FAKE_TOOL_FAIL"] = "TestTool"
        environment["WHITEBOX_TOOL_POLICY"] = "optional"

        result = self.invoke_test_tool(output, environment)

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Optional step failed", result.stderr)
        self.assertFalse(output.exists())


if __name__ == "__main__":
    unittest.main()
```

- [ ] **Step 2: Run the policy tests and verify the red state**

Run:

```bash
python -m unittest tests.test_workflow_reliability.WorkflowCommonTests -v
```

Expected: all six tests fail because `workflow_common.sh` does not exist.

- [ ] **Step 3: Implement the shared compatibility layer**

Create `workflow_common.sh` with:

```bash
#!/usr/bin/env bash

set -euo pipefail

workflow_arg_value() {
  local prefix="$1"
  shift
  local argument
  for argument in "$@"; do
    case "$argument" in
      "$prefix="*)
        printf '%s\n' "${argument#*=}"
        return 0
        ;;
    esac
  done
  return 1
}

run_whitebox() {
  local policy="$1"
  local label="$2"
  local output_path="$3"
  shift 3

  case "$policy" in
    required|optional) ;;
    *)
      printf 'ERROR: Invalid WhiteboxTools policy: %s\n' "$policy" >&2
      return 2
      ;;
  esac

  if ! rm -f -- "$output_path"; then
    if [[ "$policy" == "optional" ]]; then
      printf 'WARNING: Optional step could not clear output: %s (%s)\n' \
        "$label" "$output_path" >&2
      return 0
    fi
    printf 'ERROR: Required step could not clear output: %s (%s)\n' \
      "$label" "$output_path" >&2
    return 1
  fi

  local status=0
  if command whitebox_tools "$@"; then
    status=0
  else
    status=$?
  fi

  if ((status != 0)); then
    if [[ "$policy" == "optional" ]]; then
      printf 'WARNING: Optional step failed: %s (exit %d)\n' \
        "$label" "$status" >&2
      return 0
    fi
    printf 'ERROR: Required step failed: %s (exit %d)\n' \
      "$label" "$status" >&2
    return "$status"
  fi

  if [[ ! -s "$output_path" ]]; then
    if [[ "$policy" == "optional" ]]; then
      printf 'WARNING: Optional step did not produce a nonempty output: %s (%s)\n' \
        "$label" "$output_path" >&2
      return 0
    fi
    printf 'ERROR: Required step did not produce a nonempty output: %s (%s)\n' \
      "$label" "$output_path" >&2
    return 1
  fi

  return 0
}

whitebox_tools() {
  local tool_name
  local output_path

  if ! tool_name="$(workflow_arg_value '-r' "$@")"; then
    printf 'ERROR: WhiteboxTools invocation is missing -r=<tool>\n' >&2
    return 2
  fi

  if ! output_path="$(workflow_arg_value '-o' "$@")"; then
    if ! output_path="$(workflow_arg_value '--output' "$@")"; then
      printf 'ERROR: WhiteboxTools invocation for %s is missing an output path\n' \
        "$tool_name" >&2
      return 2
    fi
  fi

  run_whitebox \
    "${WHITEBOX_TOOL_POLICY:-required}" \
    "${WHITEBOX_STEP_LABEL:-$tool_name}" \
    "$output_path" \
    "$@"
}
```

- [ ] **Step 4: Source the shared layer from every numbered workflow**

Immediately after `#!/bin/bash` in each numbered script, add:

```bash
SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
source "$SCRIPT_DIR/workflow_common.sh"
```

Preserve every existing argument assignment, tool command, output path, and completion banner at this step.

- [ ] **Step 5: Run policy tests and Bash syntax checks**

Run:

```bash
python -m unittest tests.test_workflow_reliability.WorkflowCommonTests -v
bash -n workflow_common.sh 01_hydrology.sh 02_geomorphometry.sh \
  03_stream_network.sh 04_morphometry.sh
```

Expected: six tests pass and `bash -n` exits `0`.

- [ ] **Step 6: Inspect the first implementation checkpoint**

Run:

```bash
git diff --check
git diff -- workflow_common.sh tests/test_workflow_reliability.py \
  01_hydrology.sh 02_geomorphometry.sh 03_stream_network.sh \
  04_morphometry.sh
```

Expected: no whitespace errors; the diff contains only the shared wrapper, test harness, and four source lines.

### Task 2: Classify optional and precondition-dependent workflow steps

**Files:**
- Modify: `tests/test_workflow_reliability.py`
- Modify: `01_hydrology.sh:5-12,214-247`
- Modify: `04_morphometry.sh:99-110`

- [ ] **Step 1: Add failing numbered-workflow tests**

Add `import importlib.util` to the standard-library imports, then insert this class before `if __name__ == "__main__":`:

```python
class NumberedWorkflowTests(WorkflowTestCase):
    def test_numbered_workflows_succeed_with_fake_tool(self) -> None:
        self.write(
            self.repository / "outputs" / "02_geomorphometry" / "slope_degrees.tif"
        )
        self.write(self.repository / "outputs" / "01_hydrology" / "d8_pointer.tif")
        self.write(
            self.repository / "outputs" / "01_hydrology" / "d8_flow_accum.tif"
        )
        for name in (
            "aspect.tif",
            "profile_curvature.tif",
            "plan_curvature.tif",
        ):
            self.write(self.repository / "outputs" / "02_geomorphometry" / name)

        cases = (
            (
                "02_geomorphometry.sh",
                (str(self.dem),),
                self.repository / "outputs" / "02_geomorphometry" / "slope_degrees.tif",
            ),
            (
                "01_hydrology.sh",
                (
                    str(self.dem),
                    str(self.repository / "outputs" / "01_hydrology"),
                    str(self.repository / "outputs" / "02_geomorphometry"),
                ),
                self.repository / "outputs" / "01_hydrology" / "d8_pointer.tif",
            ),
            (
                "03_stream_network.sh",
                (
                    str(self.dem),
                    str(self.repository / "outputs" / "01_hydrology"),
                    str(self.repository / "outputs" / "03_stream_network"),
                ),
                self.repository / "outputs" / "03_stream_network" / "streams_1000.tif",
            ),
            (
                "04_morphometry.sh",
                (
                    str(self.dem),
                    str(self.repository / "outputs" / "04_morphometry"),
                    str(self.repository / "outputs" / "02_geomorphometry"),
                ),
                self.repository / "outputs" / "04_morphometry" / "downslope_index.tif",
            ),
        )

        for script, arguments, expected_output in cases:
            with self.subTest(script=script):
                result = self.run_workflow(script, *arguments)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertTrue(expected_output.is_file())

    def test_hydrology_skips_slope_dependent_steps_without_slope(self) -> None:
        result = self.run_workflow(
            "01_hydrology.sh",
            str(self.dem),
            str(self.repository / "outputs" / "01_hydrology"),
            str(self.repository / "outputs" / "missing-geomorphometry"),
        )

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("requires slope from geomorphometry", result.stdout)
        self.assertFalse(
            (
                self.repository
                / "outputs"
                / "01_hydrology"
                / "wetness_index.tif"
            ).exists()
        )

    def test_hydrology_fails_when_available_slope_step_fails(self) -> None:
        self.write(
            self.repository / "outputs" / "02_geomorphometry" / "slope_degrees.tif"
        )
        environment = self.environment.copy()
        environment["FAKE_TOOL_FAIL"] = "WetnessIndex"

        result = self.run_workflow(
            "01_hydrology.sh",
            str(self.dem),
            str(self.repository / "outputs" / "01_hydrology"),
            str(self.repository / "outputs" / "02_geomorphometry"),
            environment=environment,
        )

        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Required step failed: WetnessIndex", result.stderr)
        self.assertNotIn("HYDROLOGY WORKFLOW COMPLETED", result.stdout)

    def test_morphometry_tolerates_optional_embankment_failure(self) -> None:
        environment = self.environment.copy()
        environment["FAKE_TOOL_FAIL"] = "EmbankmentMapping"

        result = self.run_workflow(
            "04_morphometry.sh",
            str(self.dem),
            str(self.repository / "outputs" / "04_morphometry"),
            str(self.repository / "outputs" / "02_geomorphometry"),
            environment=environment,
        )

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Optional step failed: embankment mapping", result.stderr)
        self.assertIn("MORPHOMETRY WORKFLOW COMPLETED", result.stdout)
        self.assertFalse(
            (
                self.repository
                / "outputs"
                / "04_morphometry"
                / "embankments.tif"
            ).exists()
        )
```

- [ ] **Step 2: Run the workflow tests and verify the red state**

Run:

```bash
python -m unittest tests.test_workflow_reliability.NumberedWorkflowTests -v
```

Expected: the precondition and optional-policy assertions fail because hydrology still hard-codes the slope path and morphometry still suppresses all errors with `||`.

- [ ] **Step 3: Add hydrology's optional geomorphology argument**

Change hydrology's header and argument block to:

```bash
# Usage: ./01_hydrology.sh [DEM_FILE] [OUTPUT_DIR] [GEOMORPHOMETRY_DIR]
```

```bash
DEM="${1:-dem.tif}"
OUTPUT_DIR="${2:-outputs/01_hydrology}"
GEOMORPH_DIR="${3:-outputs/02_geomorphometry}"
```

Replace the three unconditional slope-dependent calls with:

```bash
SLOPE_FILE="$GEOMORPH_DIR/slope_degrees.tif"
if [ -f "$SLOPE_FILE" ]; then
  echo "  - Calculating topographic wetness index (TWI)..."
  whitebox_tools --wd=. -r=WetnessIndex \
    --sca="$OUTPUT_DIR/d8_flow_accum_sca.tif" \
    --slope="$SLOPE_FILE" \
    -o="$OUTPUT_DIR/wetness_index.tif"

  echo ""
  echo "[8/9] Stream Power and Erosion Indices..."
  echo "  - Calculating stream power index..."
  whitebox_tools --wd=. -r=StreamPowerIndex \
    --sca="$OUTPUT_DIR/d8_flow_accum_sca.tif" \
    --slope="$SLOPE_FILE" \
    -o="$OUTPUT_DIR/stream_power_index.tif" \
    --exponent=1.0

  echo "  - Calculating sediment transport index..."
  whitebox_tools --wd=. -r=SedimentTransportIndex \
    --sca="$OUTPUT_DIR/d8_flow_accum_sca.tif" \
    --slope="$SLOPE_FILE" \
    -o="$OUTPUT_DIR/sediment_transport_index.tif" \
    --exponent=1.0
else
  echo "  - Calculating topographic wetness index (TWI)..."
  echo "    (Skipped - requires slope from geomorphometry)"
  echo "  - Calculating stream power index..."
  echo "    (Skipped - requires slope from geomorphometry)"
  echo "  - Calculating sediment transport index..."
  echo "    (Skipped - requires slope from geomorphometry)"
fi
```

Keep the existing section headings outside this replacement so successful output ordering remains unchanged.

- [ ] **Step 4: Classify embankment mapping as optional**

Replace the embankment invocation with:

```bash
WHITEBOX_TOOL_POLICY=optional \
  WHITEBOX_STEP_LABEL="embankment mapping" \
  whitebox_tools --wd=. -r=EmbankmentMapping \
  --dem="$DEM" \
  -o="$OUTPUT_DIR/embankments.tif" \
  --road_vec="none"
```

Do not redirect stderr or append `|| echo`; the shared wrapper must emit the warning and return success for this optional failure.

- [ ] **Step 5: Run the numbered-workflow tests**

Run:

```bash
python -m unittest tests.test_workflow_reliability.NumberedWorkflowTests -v
```

Expected: all four tests pass.

- [ ] **Step 6: Run all current regression tests and syntax checks**

Run:

```bash
python -m unittest tests.test_workflow_reliability -v
bash -n workflow_common.sh 01_hydrology.sh 02_geomorphometry.sh \
  03_stream_network.sh 04_morphometry.sh
```

Expected: all ten tests pass and Bash syntax exits `0`.

- [ ] **Step 7: Inspect the optional-policy checkpoint**

Run:

```bash
git diff --check
git diff -- 01_hydrology.sh 04_morphometry.sh \
  tests/test_workflow_reliability.py
```

Expected: only the optional third argument, slope precheck, embankment policy, and corresponding tests changed.

### Task 3: Make Bash and Python orchestrators fail fast

**Files:**
- Modify: `tests/test_workflow_reliability.py`
- Modify: `run_all_workflows.sh:1-204`
- Modify: `run_workflows.py:18-25,59-240,306-395`

- [ ] **Step 1: Add failing orchestrator and command-vector tests**

Extend the standard-library imports with:

```python
import importlib.util
import sys
```

Insert this class before `if __name__ == "__main__":`:

```python
class OrchestratorTests(WorkflowTestCase):
    def load_manager_class(self) -> type:
        module_path = self.repository / "run_workflows.py"
        specification = importlib.util.spec_from_file_location(
            "tested_run_workflows", module_path
        )
        if specification is None or specification.loader is None:
            self.fail("Could not load run_workflows.py")
        module = importlib.util.module_from_spec(specification)
        sys.modules[specification.name] = module
        specification.loader.exec_module(module)
        return module.WorkflowManager

    def test_python_builds_exact_workflow_arguments(self) -> None:
        manager_class = self.load_manager_class()
        manager = manager_class(str(self.dem))
        output = self.repository / "outputs"

        expected = {
            "geomorphometry": [
                "bash",
                str(self.repository / "02_geomorphometry.sh"),
                str(self.dem),
                str(output / "02_geomorphometry"),
            ],
            "hydrology": [
                "bash",
                str(self.repository / "01_hydrology.sh"),
                str(self.dem),
                str(output / "01_hydrology"),
                str(output / "02_geomorphometry"),
            ],
            "stream_network": [
                "bash",
                str(self.repository / "03_stream_network.sh"),
                str(self.dem),
                str(output / "01_hydrology"),
                str(output / "03_stream_network"),
            ],
            "morphometry": [
                "bash",
                str(self.repository / "04_morphometry.sh"),
                str(self.dem),
                str(output / "04_morphometry"),
                str(output / "02_geomorphometry"),
            ],
        }

        for key, command in expected.items():
            with self.subTest(workflow=key):
                self.assertEqual(manager.build_workflow_command(key), command)

    def test_python_all_returns_nonzero_and_stops_after_first_failure(self) -> None:
        environment = self.environment.copy()
        environment["FAKE_TOOL_FAIL"] = "Slope"

        result = self.run_command(
            [sys.executable, str(self.repository / "run_workflows.py"), "--all"],
            environment,
        )

        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Starting Geomorphometry Analysis", result.stdout)
        self.assertIn("Geomorphometry Analysis failed with return code", result.stdout)
        self.assertNotIn("Starting Hydrological Analysis", result.stdout)
        logs = list((self.repository / "logs").glob("*.log"))
        self.assertEqual(len(logs), 1)

    def test_bash_all_logs_success_for_every_workflow(self) -> None:
        result = self.run_workflow("run_all_workflows.sh", str(self.dem))

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("All workflows completed!", result.stdout)
        logs = list((self.repository / "logs").glob("*.log"))
        self.assertEqual(len(logs), 4)

    def test_bash_all_propagates_first_workflow_failure(self) -> None:
        environment = self.environment.copy()
        environment["FAKE_TOOL_FAIL"] = "Slope"

        result = self.run_workflow(
            "run_all_workflows.sh", str(self.dem), environment=environment
        )

        self.assertNotEqual(result.returncode, 0)
        self.assertNotIn("All workflows completed!", result.stdout)
        self.assertNotIn("Starting Hydrology Workflow", result.stdout)
        logs = list((self.repository / "logs").glob("*.log"))
        self.assertEqual(len(logs), 1)

    def test_processing_free_cli_commands_exit_zero(self) -> None:
        environment = self.environment.copy()
        environment["MPLCONFIGDIR"] = str(
            Path(self.temporary_directory.name) / "matplotlib"
        )
        commands = (
            [sys.executable, str(self.repository / "run_workflows.py"), "--list"],
            [sys.executable, str(self.repository / "run_workflows.py"), "--help"],
            [sys.executable, str(REPOSITORY_ROOT / "tiffplot.py"), "--help"],
            [sys.executable, str(REPOSITORY_ROOT / "view_raster.py"), "--help"],
        )

        for command in commands:
            with self.subTest(command=command[-2:]):
                result = self.run_command(command, environment)
                self.assertEqual(result.returncode, 0, result.stderr)
```

- [ ] **Step 2: Run orchestrator tests and verify the red state**

Run:

```bash
python -m unittest tests.test_workflow_reliability.OrchestratorTests -v
```

Expected: the command-vector test fails because `build_workflow_command` is absent; Python and Bash failure-propagation tests fail because both orchestrators return success after a failed workflow.

- [ ] **Step 3: Replace the Bash master runner with strict fail-fast orchestration**

Replace `run_all_workflows.sh` with:

```bash
#!/usr/bin/env bash

set -euo pipefail

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
DEM="${1:-dem.tif}"
LOG_DIR="logs"
TIMESTAMP="$(date +"%Y%m%d_%H%M%S")"

RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
BLUE='\033[0;34m'
NC='\033[0m'

print_status() {
  printf '%b[%s]%b %s\n' \
    "$BLUE" "$(date +"%Y-%m-%d %H:%M:%S")" "$NC" "$1"
}

print_success() {
  printf '%b[SUCCESS]%b %s\n' "$GREEN" "$NC" "$1"
}

print_warning() {
  printf '%b[WARNING]%b %s\n' "$YELLOW" "$NC" "$1"
}

print_error() {
  printf '%b[ERROR]%b %s\n' "$RED" "$NC" "$1"
}

run_workflow() {
  local script_name="$1"
  local workflow_name="$2"
  local log_file="$LOG_DIR/${script_name%.sh}_${TIMESTAMP}.log"

  print_status "Starting $workflow_name..."
  if bash "$SCRIPT_DIR/$script_name" "$DEM" 2>&1 | tee "$log_file"; then
    print_success "$workflow_name completed successfully"
    printf 'Log file: %s\n' "$log_file"
    return 0
  fi

  print_error "$workflow_name failed!"
  printf 'Check log file: %s\n' "$log_file"
  return 1
}

if [ ! -f "$DEM" ]; then
  print_error "DEM file not found: $DEM"
  exit 1
fi

mkdir -p "$LOG_DIR"
OVERALL_START="$(date +%s)"

printf '\n%s\n' "============================================================================"
printf '%s\n' "                    WHITEBOX GEOPROCESSING WORKFLOWS"
printf '%s\n' "============================================================================"
printf '\nInput DEM: %s\n' "$DEM"
printf 'Start time: %s\n' "$(date)"
printf 'Log directory: %s\n' "$LOG_DIR"
printf '\nWorkflow order: geomorphometry, hydrology, stream network, morphometry\n\n'

if ! run_workflow "02_geomorphometry.sh" "Geomorphometry Workflow"; then
  print_error "Aborting after required workflow failure."
  exit 1
fi

if ! run_workflow "01_hydrology.sh" "Hydrology Workflow"; then
  print_error "Aborting after required workflow failure."
  exit 1
fi

if ! run_workflow "03_stream_network.sh" "Stream Network Analysis Workflow"; then
  print_error "Aborting after required workflow failure."
  exit 1
fi

if ! run_workflow "04_morphometry.sh" "Morphometry Workflow"; then
  print_error "Aborting after required workflow failure."
  exit 1
fi

printf '\n%s\n' "============================================================================"
printf '%s\n' "                           PROCESSING COMPLETE"
printf '%s\n' "============================================================================"
OVERALL_END="$(date +%s)"
printf 'Total execution time: %s seconds\n' "$((OVERALL_END - OVERALL_START))"
printf 'End time: %s\n\n' "$(date)"
printf 'Output directories:\n'
printf '  - outputs/01_hydrology/\n'
printf '  - outputs/02_geomorphometry/\n'
printf '  - outputs/03_stream_network/\n'
printf '  - outputs/04_morphometry/\n'
printf '\nLog files saved to: %s/\n' "$LOG_DIR"
printf '\nFile counts per workflow:\n'
printf '  Hydrology:        %s files\n' \
  "$(find outputs/01_hydrology -type f 2>/dev/null | wc -l || printf '0')"
printf '  Geomorphometry:   %s files\n' \
  "$(find outputs/02_geomorphometry -type f 2>/dev/null | wc -l || printf '0')"
printf '  Stream Network:   %s files\n' \
  "$(find outputs/03_stream_network -type f 2>/dev/null | wc -l || printf '0')"
printf '  Morphometry:      %s files\n' \
  "$(find outputs/04_morphometry -type f 2>/dev/null | wc -l || printf '0')"

print_success "All workflows completed! Check the outputs/ directory for results."
```

- [ ] **Step 4: Make Python repository paths independent of the caller**

Remove `import os`, add this state at the start of `WorkflowManager.__init__`, and build all script/output paths from it:

```python
self.repo_root = Path(__file__).resolve().parent
self.dem_file = Path(dem_file)
self.log_dir = self.repo_root / "logs"
self.log_dir.mkdir(exist_ok=True)
```

Use these exact metadata values:

```python
"geomorphometry": {
    "script": str(self.repo_root / "02_geomorphometry.sh"),
    "name": "Geomorphometry Analysis",
    "description": "Terrain attributes, curvatures, roughness, and landforms",
    "dependencies": [],
    "output_dir": str(self.repo_root / "outputs" / "02_geomorphometry"),
},
"hydrology": {
    "script": str(self.repo_root / "01_hydrology.sh"),
    "name": "Hydrological Analysis",
    "description": "Flow direction, accumulation, watersheds, and wetness indices",
    "dependencies": [],
    "output_dir": str(self.repo_root / "outputs" / "01_hydrology"),
},
"stream_network": {
    "script": str(self.repo_root / "03_stream_network.sh"),
    "name": "Stream Network Analysis",
    "description": "Stream extraction, ordering, and longitudinal profiles",
    "dependencies": ["hydrology"],
    "output_dir": str(self.repo_root / "outputs" / "03_stream_network"),
},
"morphometry": {
    "script": str(self.repo_root / "04_morphometry.sh"),
    "name": "Morphometric Analysis",
    "description": "Advanced terrain metrics, texture, and relative position",
    "dependencies": [],
    "output_dir": str(self.repo_root / "outputs" / "04_morphometry"),
},
```

- [ ] **Step 5: Add exact Python command construction**

Delete `make_executable` and add this method after `check_prerequisites`:

```python
def build_workflow_command(self, workflow_key: str) -> list[str]:
    workflow = self.workflows[workflow_key]
    if workflow_key == "geomorphometry":
        arguments = [str(self.dem_file), workflow["output_dir"]]
    elif workflow_key == "hydrology":
        arguments = [
            str(self.dem_file),
            workflow["output_dir"],
            self.workflows["geomorphometry"]["output_dir"],
        ]
    elif workflow_key == "stream_network":
        arguments = [
            str(self.dem_file),
            self.workflows["hydrology"]["output_dir"],
            workflow["output_dir"],
        ]
    elif workflow_key == "morphometry":
        arguments = [
            str(self.dem_file),
            workflow["output_dir"],
            self.workflows["geomorphometry"]["output_dir"],
        ]
    else:
        raise ValueError(f"Unknown workflow: {workflow_key}")

    return ["bash", workflow["script"], *arguments]
```

In `run_workflow`, remove the chmod call and replace the command construction with:

```python
cmd = self.build_workflow_command(workflow_key)
```

- [ ] **Step 6: Make Python iteration stable and failure-aware**

Replace the mutation/removal block in `run_all` with an early break:

```python
for workflow_key in list(workflow_keys):
    success, duration, log_file = self.run_workflow(workflow_key)
    results[workflow_key] = WorkflowResult(
        success=success,
        duration=duration,
        log_file=log_file,
    )
    if not success:
        break
```

Add an explicit missing-version error after the successful version check:

```python
if result.returncode == 0:
    self.print_success("WhiteboxTools found and accessible")
    return True

self.print_error("WhiteboxTools version check failed")
return False
```

- [ ] **Step 7: Return process status from the Python CLI**

Change `main` to return `int`, return `0` after `--list`, return `1` after failed prerequisites, and compute the final status from workflow results:

```python
if results:
    manager.print_summary(results)
    workflow_results = [
        result
        for key, result in results.items()
        if key != "total_duration" and isinstance(result, dict)
    ]
    return 0 if all(result["success"] for result in workflow_results) else 1
return 0
```

Replace the module entry point with:

```python
if __name__ == "__main__":
    raise SystemExit(main())
```

- [ ] **Step 8: Run orchestrator tests**

Run:

```bash
python -m unittest tests.test_workflow_reliability.OrchestratorTests -v
```

Expected: all five tests pass.

- [ ] **Step 9: Run the full test suite and static checks**

Run:

```bash
python -m unittest tests.test_workflow_reliability -v
python -m compileall -q run_workflows.py
bash -n run_all_workflows.sh
```

Expected: all fifteen tests pass, Python compilation exits `0`, and Bash syntax exits `0`.

- [ ] **Step 10: Inspect the orchestrator checkpoint**

Run:

```bash
git diff --check
git diff -- run_all_workflows.sh run_workflows.py \
  tests/test_workflow_reliability.py
```

Expected: no whitespace errors; the runner stops on the first failed workflow and Python builds the four exact command vectors.

### Task 4: Harden Pixi tasks and update user documentation

**Files:**
- Modify: `tests/test_workflow_reliability.py`
- Modify: `pixi.toml:9-29`
- Modify: `README.md:93-149`
- Modify: `AGENTS.md:14-40`

- [ ] **Step 1: Add a failing Pixi task contract test**

Add `import tomllib` to the standard-library imports and insert this class before `if __name__ == "__main__":`:

```python
class PixiTaskTests(unittest.TestCase):
    def test_logged_workflow_tasks_use_pipefail_and_test_task_exists(self) -> None:
        configuration = tomllib.loads(
            (REPOSITORY_ROOT / "pixi.toml").read_text()
        )
        tasks = configuration["tasks"]

        for key in (
            "hydrology",
            "geomorphometry",
            "stream-network",
            "morphometry",
        ):
            with self.subTest(task=key):
                self.assertIn("pipefail", tasks[key]["cmd"])

        self.assertEqual(
            tasks["test"],
            "python -m unittest discover -s tests -p 'test_*.py'",
        )
```

- [ ] **Step 2: Run the Pixi contract test and verify the red state**

Run:

```bash
python -m unittest tests.test_workflow_reliability.PixiTaskTests -v
```

Expected: FAIL because individual tasks do not use `pipefail` and the `test` task does not exist.

- [ ] **Step 3: Harden individual Pixi tasks and add the test task**

Replace the four individual workflow tasks in `pixi.toml` with:

```toml
hydrology = { cmd = "bash -o pipefail -c 'mkdir -p logs && bash 01_hydrology.sh dem.tif 2>&1 | tee logs/01_hydrology_$(date +%Y%m%d_%H%M%S).log'" }
geomorphometry = { cmd = "bash -o pipefail -c 'mkdir -p logs && bash 02_geomorphometry.sh dem.tif 2>&1 | tee logs/02_geomorphometry_$(date +%Y%m%d_%H%M%S).log'" }
stream-network = { cmd = "bash -o pipefail -c 'mkdir -p logs && bash 03_stream_network.sh dem.tif 2>&1 | tee logs/03_stream_network_$(date +%Y%m%d_%H%M%S).log'" }
morphometry = { cmd = "bash -o pipefail -c 'mkdir -p logs && bash 04_morphometry.sh dem.tif 2>&1 | tee logs/04_morphometry_$(date +%Y%m%d_%H%M%S).log'" }
```

Add this task after `list-workflows`:

```toml
test = "python -m unittest discover -s tests -p 'test_*.py'"
```

- [ ] **Step 4: Run the Pixi contract test and test task**

Run:

```bash
python -m unittest tests.test_workflow_reliability.PixiTaskTests -v
pixi run test
```

Expected: the unit test passes and Pixi reports all tests `OK`.

- [ ] **Step 5: Update README usage and limitations**

In the Pixi example block, add:

```bash
# Run deterministic smoke tests
pixi run test
```

In the direct-script block, add:

```bash
# Supply geomorphometry outputs to optional hydrology slope tools
./01_hydrology.sh your_dem.tif outputs/01_hydrology outputs/02_geomorphometry
```

Replace `## Current Limitations` with:

```markdown
## Current Limitations

- Automated smoke tests use a fake WhiteboxTools executable and do not replace
  validation with a representative DEM.
- Required WhiteboxTools failures now stop the affected workflow and return a
  nonzero process status. Slope-dependent hydrology outputs can still be
  absent when geomorphometry slope is unavailable, and embankment mapping is
  optional because no road vector is supplied.
- `compare_rasters` in `utils.sh` currently fails to forward its arguments.
- Tool availability depends on the WhiteboxTools build. Check long workflows
  with `whitebox_tools --toolhelp=ToolName` and inspect the returned status.
```

Do not change unrelated README sections.

- [ ] **Step 6: Update the contributor test contract**

In `AGENTS.md`, add this sentence after the `python run_workflows.py --list` smoke check:

```markdown
Run `pixi run test` for the deterministic fake-tool reliability suite.
```

Replace the opening of `## Testing Guidelines` through the end of that section with:

```markdown
## Testing Guidelines

Run `pixi run test` for deterministic workflow reliability tests, then run
`bash -n *.sh` and the relevant Python help/list smoke commands. The automated
suite uses a fake WhiteboxTools executable and tiny placeholder files; it does
not validate scientific output values. For workflow-parameter changes, also
use a small representative DEM and disposable output directory, then inspect
expected rasters and logs. Workflow signatures differ, so use each script
header as authority. Add focused regression tests under `tests/` for new
failure modes.
```

- [ ] **Step 7: Verify documentation matches implementation**

Run:

```bash
rg -n 'No automated tests|mask an inner|incorrect positional arguments' \
  README.md AGENTS.md
rg -n 'pixi run test|01_hydrology.sh your_dem.tif outputs/01_hydrology' \
  README.md AGENTS.md
```

Expected: the first search returns no matches; the second finds the test command and optional hydrology usage.

### Task 5: Run the complete acceptance gate

**Files:**
- Verify: all changed files

- [ ] **Step 1: Run all automated tests directly**

Run:

```bash
python -m unittest discover -s tests -p 'test_*.py' -v
```

Expected: all sixteen tests pass and the runner reports `OK`.

- [ ] **Step 2: Run the Pixi test task**

Run:

```bash
pixi run test
```

Expected: Pixi exits `0` and reports the same passing suite.

- [ ] **Step 3: Run shell and Python static checks**

Run:

```bash
bash -n *.sh
python -m compileall -q run_workflows.py view_raster.py tiffplot.py tests
```

Expected: both commands exit `0`.

- [ ] **Step 4: Run processing-free CLI smoke checks**

Run:

```bash
python run_workflows.py --list
python run_workflows.py --help
python tiffplot.py --help
MPLCONFIGDIR=/tmp python view_raster.py --help
```

Expected: each command exits `0` and prints its available usage or workflow information without running a DEM.

- [ ] **Step 5: Check the final diff and repository hygiene**

Run:

```bash
git diff --check
git status --short
git diff --stat
git diff -- . ':(exclude)docs/superpowers/specs/2026-09-24-workflow-reliability-design.md'
```

Expected: no whitespace errors; only the planned source, test, task, and documentation files changed, plus the approved design spec. No `outputs/`, `logs/`, DEM, or `.pixi/` material is included.

- [ ] **Step 6: Report verification evidence**

Record the exact test count, `pixi run test` result, static-check results, and any skipped validation. Do not claim scientific output correctness because this pass uses fake-tool smoke tests only.
