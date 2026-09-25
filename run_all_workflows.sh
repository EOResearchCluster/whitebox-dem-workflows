#!/bin/bash

set -euo pipefail

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
DEM="${1:-dem.tif}"
LOG_DIR="$SCRIPT_DIR/logs"
TIMESTAMP=$(date +"%Y%m%d_%H%M%S")
HYDROLOGY_DIR="$SCRIPT_DIR/outputs/01_hydrology"
GEOMORPHOMETRY_DIR="$SCRIPT_DIR/outputs/02_geomorphometry"
STREAM_NETWORK_DIR="$SCRIPT_DIR/outputs/03_stream_network"
MORPHOMETRY_DIR="$SCRIPT_DIR/outputs/04_morphometry"

RED='\033[0;31m'
GREEN='\033[0;32m'
BLUE='\033[0;34m'
NC='\033[0m'

mkdir -p "$LOG_DIR"

print_status() {
  printf '%b\n' "${BLUE}[$(date +"%Y-%m-%d %H:%M:%S")]${NC} $1"
}

print_success() {
  printf '%b\n' "${GREEN}[SUCCESS]${NC} $1"
}

print_error() {
  printf '%b\n' "${RED}[ERROR]${NC} $1" >&2
}

run_workflow() {
  local workflow_name="$1"
  local script_path="$2"
  local log_stem="$3"
  local log_file="$LOG_DIR/${log_stem}_${TIMESTAMP}_$$.log"
  shift 3

  print_status "Starting $workflow_name..."

  if bash "$script_path" "$@" 2>&1 | tee "$log_file"; then
    print_success "$workflow_name completed successfully"
    printf 'Log file: %s\n' "$log_file"
    return 0
  fi

  print_error "$workflow_name failed!"
  printf 'Check log file: %s\n' "$log_file" >&2
  return 1
}

printf '\n'
printf '%s\n' '============================================================================'
printf '%s\n' '                    WHITEBOX GEOPROCESSING WORKFLOWS'
printf '%s\n' '============================================================================'
printf '\n'
printf 'Usage: %s [DEM_FILE]\n' "$0"
printf 'Input DEM: %s\n' "$DEM"
printf 'Start time: %s\n' "$(date)"
printf 'Log directory: %s\n' "$LOG_DIR"
printf '\n'
printf '%s\n' 'This script will run the following workflows:'
printf '%s\n' '  1. Geomorphometry'
printf '%s\n' '  2. Hydrology'
printf '%s\n' '  3. Stream Network Analysis (requires hydrology)'
printf '%s\n' '  4. Morphometry'
printf '\n'
printf '%s\n' '============================================================================'
printf '\n'

if [ ! -f "$DEM" ]; then
  print_error "DEM file not found: $DEM"
  exit 1
fi

overall_start=$(date +%s)

printf '\n'
print_status 'WORKFLOW 1/4: GEOMORPHOMETRY'
workflow1_start=$(date +%s)
if ! run_workflow "Geomorphometry Workflow" "$SCRIPT_DIR/02_geomorphometry.sh" "02_geomorphometry" "$DEM" "$GEOMORPHOMETRY_DIR"; then
  print_error "Geomorphometry workflow failed. Stopping workflow sequence."
  exit 1
fi
workflow1_duration=$(($(date +%s) - workflow1_start))
print_success "Geomorphometry completed in ${workflow1_duration} seconds"

printf '\n'
print_status 'WORKFLOW 2/4: HYDROLOGY'
workflow2_start=$(date +%s)
if ! run_workflow "Hydrology Workflow" "$SCRIPT_DIR/01_hydrology.sh" "01_hydrology" "$DEM" "$HYDROLOGY_DIR" "$GEOMORPHOMETRY_DIR"; then
  print_error "Hydrology workflow failed. Stopping workflow sequence."
  exit 1
fi
workflow2_duration=$(($(date +%s) - workflow2_start))
print_success "Hydrology completed in ${workflow2_duration} seconds"

printf '\n'
print_status 'WORKFLOW 3/4: STREAM NETWORK ANALYSIS'
workflow3_start=$(date +%s)
if ! run_workflow "Stream Network Analysis Workflow" "$SCRIPT_DIR/03_stream_network.sh" "03_stream_network" "$DEM" "$HYDROLOGY_DIR" "$STREAM_NETWORK_DIR"; then
  print_error "Stream network analysis workflow failed. Stopping workflow sequence."
  exit 1
fi
workflow3_duration=$(($(date +%s) - workflow3_start))
print_success "Stream Network Analysis completed in ${workflow3_duration} seconds"

printf '\n'
print_status 'WORKFLOW 4/4: MORPHOMETRY'
workflow4_start=$(date +%s)
if ! run_workflow "Morphometry Workflow" "$SCRIPT_DIR/04_morphometry.sh" "04_morphometry" "$DEM" "$MORPHOMETRY_DIR" "$GEOMORPHOMETRY_DIR"; then
  print_error "Morphometry workflow failed. Stopping workflow sequence."
  exit 1
fi
workflow4_duration=$(($(date +%s) - workflow4_start))
print_success "Morphometry completed in ${workflow4_duration} seconds"

overall_duration=$(($(date +%s) - overall_start))

printf '\n'
printf '%s\n' '============================================================================'
printf '%s\n' '                           PROCESSING COMPLETE'
printf '%s\n' '============================================================================'
printf '\n'
printf 'Total execution time: %s seconds (%s minutes)\n' "$overall_duration" "$((overall_duration / 60))"
printf 'End time: %s\n' "$(date)"
printf '\n'
printf '%s\n' 'Output directories:'
printf '  - %s/\n' "$HYDROLOGY_DIR"
printf '  - %s/\n' "$GEOMORPHOMETRY_DIR"
printf '  - %s/\n' "$STREAM_NETWORK_DIR"
printf '  - %s/\n' "$MORPHOMETRY_DIR"
printf '\n'
printf 'Log files saved to: %s/\n' "$LOG_DIR"
printf '\n'
printf '%s\n' '============================================================================'
printf '\n'
printf '%s\n' 'File counts per workflow:'
printf '  Hydrology:        %s files\n' "$(find "$HYDROLOGY_DIR" -type f | wc -l)"
printf '  Geomorphometry:   %s files\n' "$(find "$GEOMORPHOMETRY_DIR" -type f | wc -l)"
printf '  Stream Network:   %s files\n' "$(find "$STREAM_NETWORK_DIR" -type f | wc -l)"
printf '  Morphometry:      %s files\n' "$(find "$MORPHOMETRY_DIR" -type f | wc -l)"
printf '\n'
print_success "All workflows completed! Check the outputs/ directory for results."
