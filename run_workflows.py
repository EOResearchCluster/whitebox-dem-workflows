#!/usr/bin/env python3
"""
WhiteboxTools Geoprocessing Workflow Manager

This script provides a Python interface to run WhiteboxTools workflows
with options for selective workflow running and progress monitoring.

Note: WhiteboxTools automatically uses all available CPU cores for each tool,
so running workflows sequentially is actually faster than trying to run
multiple workflows simultaneously (which would cause CPU contention).

Usage:
    python run_workflows.py --all              # Run all workflows
    python run_workflows.py --workflow hydrology  # Run specific workflow
    python run_workflows.py --list             # List available workflows
"""

import os
import signal
import subprocess
import argparse
import time
from itertools import count
from pathlib import Path
from datetime import datetime
from typing import Final, TypedDict


repo_root = Path(__file__).resolve().parent


class WorkflowConfig(TypedDict):
    """Type definition for workflow configuration"""

    script: str
    name: str
    description: str
    dependencies: list[str]
    output_dir: str


class WorkflowResult(TypedDict):
    """Type definition for workflow execution result"""

    success: bool
    duration: float
    log_file: str


class Colors:
    """ANSI color codes for terminal output"""

    RED: Final[str] = "\033[0;31m"
    GREEN: Final[str] = "\033[0;32m"
    YELLOW: Final[str] = "\033[1;33m"
    BLUE: Final[str] = "\033[0;34m"
    MAGENTA: Final[str] = "\033[0;35m"
    CYAN: Final[str] = "\033[0;36m"
    BOLD: Final[str] = "\033[1m"
    NC: Final[str] = "\033[0m"  # No Color


class WorkflowManager:
    """Manages execution of WhiteboxTools workflows"""

    dem_file: Path
    log_dir: Path
    workflows: dict[str, WorkflowConfig]
    _log_sequence = count(1)

    def __init__(self, dem_file: str = "dem.tif"):
        self.dem_file = Path(dem_file)
        self.log_dir = repo_root / "logs"
        self.log_dir.mkdir(exist_ok=True)

        # Define workflows with their properties
        self.workflows = {
            "geomorphometry": {
                "script": "02_geomorphometry.sh",
                "name": "Geomorphometry Analysis",
                "description": "Terrain attributes, curvatures, roughness, and landforms",
                "dependencies": [],
                "output_dir": "outputs/02_geomorphometry",
            },
            "hydrology": {
                "script": "01_hydrology.sh",
                "name": "Hydrological Analysis",
                "description": "Flow direction, accumulation, watersheds, and wetness indices",
                "dependencies": [],
                "output_dir": "outputs/01_hydrology",
            },
            "stream_network": {
                "script": "03_stream_network.sh",
                "name": "Stream Network Analysis",
                "description": "Stream extraction, ordering, and longitudinal profiles",
                "dependencies": ["hydrology"],
                "output_dir": "outputs/03_stream_network",
            },
            "morphometry": {
                "script": "04_morphometry.sh",
                "name": "Morphometric Analysis",
                "description": "Advanced terrain metrics, texture, and relative position",
                "dependencies": [],
                "output_dir": "outputs/04_morphometry",
            },
        }

    def print_status(self, message: str, color: str = Colors.BLUE):
        """Print status message with timestamp and color"""
        timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        print(f"{color}[{timestamp}]{Colors.NC} {message}")

    def print_success(self, message: str):
        """Print success message"""
        print(f"{Colors.GREEN}[SUCCESS]{Colors.NC} {message}")

    def print_error(self, message: str):
        """Print error message"""
        print(f"{Colors.RED}[ERROR]{Colors.NC} {message}")

    def print_warning(self, message: str):
        """Print warning message"""
        print(f"{Colors.YELLOW}[WARNING]{Colors.NC} {message}")

    def check_prerequisites(self) -> bool:
        """Check if prerequisites are met"""
        # Check if DEM exists
        if not self.dem_file.exists():
            self.print_error(f"DEM file not found: {self.dem_file}")
            return False

        # Check if whitebox_tools is available
        try:
            result = subprocess.run(
                ["whitebox_tools", "--version"],
                capture_output=True,
                text=True,
                timeout=5,
            )
            if result.returncode == 0:
                self.print_success("WhiteboxTools found and accessible")
                return True
            self.print_error(
                f"WhiteboxTools version check failed with return code {result.returncode}"
            )
        except (subprocess.TimeoutExpired, FileNotFoundError):
            self.print_error(
                "WhiteboxTools not found. Install with: pixi global install whitebox_tools"
            )
            return False

        return False

    def build_workflow_command(self, workflow_key: str) -> list[str]:
        workflow = self.workflows[workflow_key]
        script = repo_root / workflow["script"]
        output_dir = repo_root / workflow["output_dir"]

        if workflow_key == "geomorphometry":
            return ["bash", str(script), str(self.dem_file), str(output_dir)]
        if workflow_key == "hydrology":
            return [
                "bash",
                str(script),
                str(self.dem_file),
                str(output_dir),
                str(repo_root / "outputs" / "02_geomorphometry"),
            ]
        if workflow_key == "stream_network":
            return [
                "bash",
                str(script),
                str(self.dem_file),
                str(repo_root / "outputs" / "01_hydrology"),
                str(output_dir),
            ]
        return [
            "bash",
            str(script),
            str(self.dem_file),
            str(output_dir),
            str(repo_root / "outputs" / "02_geomorphometry"),
        ]

    def run_workflow(self, workflow_key: str) -> tuple[bool, float, str]:
        """
        Run a single workflow

        Returns:
            Tuple of (success, duration, log_file)
        """
        workflow = self.workflows[workflow_key]
        name = workflow["name"]

        sequence = next(self._log_sequence)
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
        log_file = self.log_dir / (
            f"{workflow_key}_{timestamp}_{os.getpid()}_{sequence:06d}.log"
        )

        self.print_status(f"Starting {name}...")
        start_time = time.time()

        process: subprocess.Popen[str] | None = None
        try:
            with open(log_file, "w") as log:
                cmd = self.build_workflow_command(workflow_key)
                process_options = (
                    {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP}
                    if os.name == "nt"
                    else {"start_new_session": True}
                )
                process = subprocess.Popen(
                    cmd,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    text=True,
                    bufsize=1,
                    **process_options,
                )

                # Stream output to console and log file
                for line in process.stdout:
                    print(line, end="")
                    log.write(line)

                process.wait()
                if process.stdout is not None:
                    process.stdout.close()
                duration = time.time() - start_time

                if process.returncode == 0:
                    self.print_success(f"{name} completed in {duration:.1f} seconds")
                    return True, duration, str(log_file)
                else:
                    self.print_error(
                        f"{name} failed with return code {process.returncode}"
                    )
                    return False, duration, str(log_file)

        except BaseException as e:
            if process is not None:
                if os.name == "posix":
                    try:
                        os.killpg(process.pid, signal.SIGTERM)
                    except (OSError, subprocess.SubprocessError):
                        pass
                else:
                    taskkill_result = None
                    try:
                        taskkill_result = subprocess.run(
                            ["taskkill", "/PID", str(process.pid), "/T", "/F"],
                            stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL,
                            check=False,
                            timeout=1,
                        )
                    except (OSError, subprocess.SubprocessError):
                        pass
                    if taskkill_result is None or taskkill_result.returncode != 0:
                        try:
                            process.send_signal(signal.CTRL_BREAK_EVENT)
                        except (OSError, subprocess.SubprocessError):
                            pass
                try:
                    process.wait(timeout=1)
                except subprocess.TimeoutExpired:
                    if os.name == "posix":
                        try:
                            os.killpg(process.pid, signal.SIGKILL)
                        except ProcessLookupError:
                            pass
                    else:
                        process.kill()
                    process.wait()
                if process.stdout is not None:
                    process.stdout.close()
            if not isinstance(e, Exception):
                raise
            duration = time.time() - start_time
            self.print_error(f"{name} failed with exception: {e}")
            return False, duration, str(log_file)

    def run_all(self, workflow_keys: list[str]) -> dict[str, WorkflowResult | float]:
        """
        Run workflows in sequence.

        Note: Sequential execution is optimal because WhiteboxTools already
        uses all available CPU cores for each tool. Running multiple workflows
        simultaneously would cause CPU contention and slow things down.
        """
        results: dict[str, WorkflowResult | float] = {}
        total_start = time.time()

        for workflow_key in list(workflow_keys):
            success, duration, log_file = self.run_workflow(workflow_key)
            results[workflow_key] = WorkflowResult(
                success=success,
                duration=duration,
                log_file=log_file,
            )
            if not success:
                break

        total_duration = time.time() - total_start
        results["total_duration"] = total_duration

        return results

    def list_workflows(self):
        """List all available workflows"""
        print(f"\n{Colors.BOLD}Available Workflows:{Colors.NC}\n")
        for key, workflow in self.workflows.items():
            deps = (
                ", ".join(workflow["dependencies"])
                if workflow["dependencies"]
                else "None"
            )
            print(f"{Colors.CYAN}{key:20}{Colors.NC} - {workflow['name']}")
            print(f"{'':20}   {workflow['description']}")
            print(f"{'':20}   Dependencies: {deps}")
            print(f"{'':20}   Script: {workflow['script']}")
            print()

    def print_summary(self, results: dict[str, WorkflowResult | float]) -> None:
        """Print execution summary"""
        print("\n" + "=" * 80)
        print(f"{Colors.BOLD}EXECUTION SUMMARY{Colors.NC}")
        print("=" * 80 + "\n")

        successful: list[str] = []
        failed: list[str] = []

        for key, result in results.items():
            if key == "total_duration":
                continue

            # Type guard: at this point we know result is WorkflowResult
            if isinstance(result, dict):
                workflow = self.workflows[key]
                if result["success"]:
                    successful.append(key)
                    status = f"{Colors.GREEN}✓ SUCCESS{Colors.NC}"
                else:
                    failed.append(key)
                    status = f"{Colors.RED}✗ FAILED{Colors.NC}"

                print(f"{status} {workflow['name']:30} ({result['duration']:.1f}s)")
                print(f"{'':10}Log: {result['log_file']}")

        print("\n" + "-" * 80)
        total_duration = results.get("total_duration", 0.0)
        if isinstance(total_duration, float):
            print(
                f"Total execution time: {total_duration:.1f} seconds "
                f"({total_duration / 60:.1f} minutes)"
            )
        print(f"Successful: {len(successful)}/{len(results) - 1}")
        if failed:
            print(f"{Colors.RED}Failed: {', '.join(failed)}{Colors.NC}")

        # Count output files
        print("\n" + "-" * 80)
        print("Output file counts:")
        for key in self.workflows.keys():
            output_dir = repo_root / self.workflows[key]["output_dir"]
            if output_dir.exists():
                file_count = sum(
                    1 for path in output_dir.rglob("*") if path.is_file()
                )
                print(f"  {key:20} {file_count:4} files")

        print("\n" + "=" * 80 + "\n")


def main() -> int:
    parser = argparse.ArgumentParser(
        description="WhiteboxTools Workflow Manager - Note: WhiteboxTools automatically uses all CPU cores",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  python run_workflows.py --all              # Run all workflows
  python run_workflows.py --workflow hydrology  # Run specific workflow
  python run_workflows.py --list             # List available workflows

Note:
  WhiteboxTools automatically parallelizes each tool across all available CPU cores.
  Sequential workflow execution is optimal - running multiple workflows simultaneously
  would cause CPU contention and actually slow down processing.
        """,
    )

    parser.add_argument("--all", action="store_true", help="Run all workflows")
    parser.add_argument(
        "--workflow",
        type=str,
        choices=["hydrology", "geomorphometry", "stream_network", "morphometry"],
        help="Run a specific workflow",
    )
    parser.add_argument("--list", action="store_true", help="List available workflows")
    parser.add_argument(
        "--dem",
        type=str,
        default="dem.tif",
        help="Path to DEM file (default: dem.tif)",
    )

    args = parser.parse_args()

    # Create workflow manager
    manager = WorkflowManager(dem_file=args.dem)

    # List workflows
    if args.list:
        manager.list_workflows()
        return 0

    # Check prerequisites
    if not manager.check_prerequisites():
        return 1

    # Print header
    print("\n" + "=" * 80)
    print(f"{Colors.BOLD}WHITEBOX GEOPROCESSING WORKFLOWS{Colors.NC}")
    print("=" * 80)
    print(f"Input DEM: {manager.dem_file}")
    print(f"Start time: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    print("=" * 80 + "\n")

    # Run workflows based on arguments
    results: dict[str, WorkflowResult | float] | None = None

    if args.workflow:
        # Run specific workflow
        results = {}
        total_start = time.time()
        success, duration, log_file = manager.run_workflow(args.workflow)
        results[args.workflow] = WorkflowResult(
            success=success,
            duration=duration,
            log_file=log_file,
        )
        results["total_duration"] = time.time() - total_start

    elif args.all:
        # Run all workflows
        workflow_order = [
            "geomorphometry",
            "hydrology",
            "stream_network",
            "morphometry",
        ]
        results = manager.run_all(workflow_order)

    else:
        parser.print_help()
        return 0

    # Print summary
    if results:
        manager.print_summary(results)

    workflow_results = [
        result
        for key, result in results.items()
        if key != "total_duration" and isinstance(result, dict)
    ]
    return 0 if all(result["success"] for result in workflow_results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
