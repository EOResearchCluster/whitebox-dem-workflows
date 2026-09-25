# Workflow Reliability Optimization Design

## Context

The repository exposes four numbered Bash workflows, a Bash master runner, a
Python workflow manager, and Pixi task aliases. The workflows currently invoke
WhiteboxTools directly and do not consistently check tool exit status or output
creation. As a result, a failed inner tool can be followed by a successful
workflow message. The master runner also pipes workflow output through `tee`
without `pipefail`, and the Python manager passes incorrect positional
arguments to stream-network analysis and no geomorphology path to hydrology.

This pass optimizes reliability rather than runtime. WhiteboxTools already uses
available CPU cores, and the existing sequential execution order is retained.

## Goals

- Make every required WhiteboxTools invocation propagate failure.
- Prevent stale or missing outputs from being reported as successful.
- Preserve existing workflow commands, default inputs, output locations, output
  names, and sequential execution order.
- Keep intentionally optional or precondition-dependent behavior explicit.
- Make Bash, Python, and Pixi entry points return accurate process status.
- Add deterministic automated smoke tests that do not require a large DEM or
  the real WhiteboxTools binary.

## Non-goals

- Parallelizing workflows or individual WhiteboxTools calls.
- Removing duplicate analyses that intentionally produce different products.
- Reworking the workflow catalogue or changing scientific parameters.
- Fixing unrelated visualization helpers or historical status documents.
- Running validation against a real, large DEM in this pass.

## Architecture

### Shared Bash execution layer

Add `workflow_common.sh` at the repository root. It is the single Bash layer
for strict-mode setup, repository-script path resolution, input-file checks,
and WhiteboxTools invocation. The four numbered workflows source it before
running tools.

The common layer exposes a small invocation contract with these data:

- policy: `required` or `optional`;
- human-readable step label;
- expected primary output path;
- complete WhiteboxTools arguments after the tool-selection argument.

The helper executes `whitebox_tools --wd=. -r=<tool> ...` sequentially and
preserves tool stdout and stderr for logs. Before execution it removes the
declared primary output so a stale artifact cannot satisfy success validation.
A call succeeds only when the process exits zero and the primary output exists
and is nonempty.

Explicit DEM and output arguments retain their existing caller-relative
semantics. The scripts locate `workflow_common.sh` and sibling scripts relative
to their own location, so invoking a workflow does not depend on the caller's
current directory.

### Numbered workflows

Each numbered script remains the public entry point and retains its current
output-producing tool sequence. Every WhiteboxTools call is replaced with the
shared invocation contract.

Hydrology accepts an optional third geomorphology directory argument:

```text
01_hydrology.sh [DEM_FILE] [OUTPUT_DIR] [GEOMORPHOMETRY_DIR]
```

The default remains `outputs/02_geomorphometry`. Existing two-argument calls
continue to work. Wetness Index, Stream Power Index, and Sediment Transport
Index use the supplied `slope_degrees.tif` rather than a hard-coded path.

The other signatures remain unchanged:

```text
02_geomorphometry.sh [DEM_FILE] [OUTPUT_DIR]
03_stream_network.sh [DEM_FILE] [HYDROLOGY_DIR] [OUTPUT_DIR]
04_morphometry.sh [DEM_FILE] [OUTPUT_DIR] [GEOMORPHOMETRY_DIR]
```

### Bash master runner

`run_all_workflows.sh` remains a thin sequential orchestrator. It enables strict
mode and `pipefail`, invokes each numbered script with an explicit argument
vector, and uses its own nonzero status rather than the status of `tee`.

The workflow order remains geomorphometry, hydrology, stream network, then
morphometry. A required workflow failure stops the sequence and makes the
master runner return nonzero. The final all-success message is emitted only
when every required workflow succeeds.

### Python manager

`run_workflows.py` continues to invoke the numbered Bash entry points rather
than duplicating WhiteboxTools operations. Command construction moves into a
small testable method that returns the exact positional arguments for each
workflow:

- geomorphometry: DEM, geomorphometry output;
- hydrology: DEM, hydrology output, geomorphometry output;
- stream network: DEM, hydrology output, stream-network output;
- morphometry: DEM, morphometry output, geomorphometry output.

`run_all` iterates over a stable copy of the requested workflow list. It stops
after the first required workflow failure, includes that workflow in the
summary, and causes `main` to exit nonzero. `--list` and help behavior remain
processing-free.

### Pixi tasks

The individual Pixi task aliases use `pipefail` so their logging pipelines
cannot hide a workflow failure. `run-all` keeps its current command. Add a
`test` task that runs the standard-library smoke suite, and document that task as
the standard repository check.

## Failure Classification

### Required steps

A required step fails if either condition is true:

1. WhiteboxTools returns a nonzero status.
2. The expected primary output is absent or empty after the command.

The helper prints the step label, tool name, failure reason, and output path,
then returns nonzero. Strict mode makes the numbered workflow stop immediately.
No workflow completion banner is printed after a required failure.

The final missing-output check is required because WhiteboxTools command-line
execution may report failure internally without producing a reliable shell
exit status. Removing the stale primary target before execution makes the
artifact check specific to the current invocation.

### Optional and precondition-dependent steps

Optional status is intentionally narrow:

- Hydrology slope-dependent tools are skipped with a warning when
  `GEOMORPH_DIR/slope_degrees.tif` does not exist. If the file exists, all
  three calls are required and their failures abort hydrology.
- Embankment Mapping remains best-effort because no road vector is supplied.
  Failure creates a warning and does not fail morphometry.
- Licensed tools that are not invoked remain informational skips and are not
  treated as failures.

An optional failure never changes a workflow's exit status. Tool diagnostics
remain available in the captured workflow log.

## Reporting and Logs

The Bash runner and Python manager continue writing one log per workflow. A
log file is not evidence of success; the script's exit status is authoritative.

A successful summary lists successful workflows, optional warnings, elapsed
time, and output locations. A failed run includes the failed workflow and log
path, omits the all-success banner, and returns nonzero. Independent completion
messages must not be emitted after a required step has failed.

## Testing

Add `tests/test_workflow_reliability.py` using `unittest`, `subprocess`,
`tempfile`, and other standard-library modules. The suite creates a temporary
repository copy, a tiny placeholder DEM, prerequisite sentinel files, disposable
output directories, and a fake `whitebox_tools` executable placed first on
`PATH`.

The fake tool parses the tool name and output path, creates the declared output
on success, and can be configured by environment variable to simulate either a
nonzero exit or a zero exit with no output.

The automated coverage verifies:

- Bash syntax for all shell entry points and the shared helper.
- Successful execution of each numbered workflow with the fake tool.
- Required failure on nonzero WhiteboxTools status.
- Required failure on a missing or empty declared output.
- Rejection of a stale output left by an earlier invocation.
- Hydrology slope-dependent skips and required execution when slope exists.
- Best-effort embankment failure without a morphometry failure.
- Exact Python argument vectors for all four workflows.
- Python and Bash orchestrator propagation of a failed workflow.
- Successful completion and accurate logging when all fake-tool calls succeed.
- `python run_workflows.py --list`, `--help`, Python byte compilation, and the
  Python utility help smoke checks.

The completion command set is:

```bash
bash -n *.sh
python -m compileall -q run_workflows.py view_raster.py tiffplot.py tests
python run_workflows.py --list
python run_workflows.py --help
python tiffplot.py --help
MPLCONFIGDIR=/tmp python view_raster.py --help
python -m unittest discover -s tests -p 'test_*.py'
```

`pixi run test` runs the unittest suite. The smoke tests are the acceptance
gate; a real DEM is not required for this reliability-focused change.

## Documentation

Update the root README and `AGENTS.md` only where implementation changes make
current statements inaccurate:

- document the optional hydrology geomorphology argument;
- replace the known masked-failure and Python stream-argument limitations with
  the hardened behavior;
- document `pixi run test` and the standard completion checks.

Do not rewrite unrelated documentation or claim that the historical scientific
outputs have been scientifically validated.

## Acceptance Criteria

The change is complete when all of the following are true:

1. Every required WhiteboxTools call is routed through the shared Bash helper.
2. A required nonzero exit or missing primary output aborts its workflow.
3. Only the explicitly optional or precondition-dependent steps can warn and
   continue.
4. Bash, Python, and Pixi entry points return nonzero for required failures.
5. Python passes the correct argument vector to every numbered workflow.
6. Existing successful commands, defaults, output names, output locations, and
   sequential order remain unchanged.
7. `pixi run test` passes using only the standard test library and fake tools.
8. Bash syntax, Python compilation, and CLI smoke checks pass.
9. User-facing documentation matches the new behavior.
