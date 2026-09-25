#!/bin/bash

set -euo pipefail

parse_whitebox_arguments() {
  local argument

  WHITEBOX_PARSED_TOOL=""
  WHITEBOX_PARSED_OUTPUT=""

  for argument in "$@"; do
    case "$argument" in
      -r=*)
        WHITEBOX_PARSED_TOOL="${argument#-r=}"
        ;;
      -o=*|--output=*)
        WHITEBOX_PARSED_OUTPUT="${argument#*=}"
        ;;
    esac
  done
}

run_whitebox() {
  local policy
  local label
  local output_path
  local tool_status

  if [ "$#" -lt 3 ]; then
    printf >&2 'ERROR: run_whitebox requires POLICY LABEL OUTPUT_PATH\n'
    return 2
  fi

  policy="$1"
  label="$2"
  output_path="$3"
  shift 3

  if [ "$policy" != "required" ] && [ "$policy" != "optional" ]; then
    printf >&2 'ERROR: invalid WhiteboxTools policy: %s\n' "$policy"
    return 2
  fi

  if ! rm -f -- "$output_path"; then
    if [ "$policy" = "optional" ]; then
      printf >&2 'WARNING: optional WhiteboxTools step could not clear output: %s\n' "$output_path"
      return 0
    fi
    printf >&2 'ERROR: required WhiteboxTools step could not clear output: %s\n' "$output_path"
    return 1
  fi

  tool_status=0
  command whitebox_tools "$@" || tool_status=$?

  if [ "$tool_status" -ne 0 ]; then
    if [ "$policy" = "optional" ]; then
      printf >&2 'WARNING: optional WhiteboxTools step failed: %s (exit %d)\n' "$label" "$tool_status"
      return 0
    fi
    printf >&2 'ERROR: required WhiteboxTools step failed: %s (exit %d)\n' "$label" "$tool_status"
    return "$tool_status"
  fi

  if [ ! -e "$output_path" ]; then
    if [ "$policy" = "optional" ]; then
      printf >&2 'WARNING: optional WhiteboxTools output is missing: %s\n' "$output_path"
      return 0
    fi
    printf >&2 'ERROR: required WhiteboxTools output is missing: %s\n' "$output_path"
    return 1
  fi

  if [ ! -s "$output_path" ]; then
    if [ "$policy" = "optional" ]; then
      printf >&2 'WARNING: optional WhiteboxTools output is empty: %s\n' "$output_path"
      return 0
    fi
    printf >&2 'ERROR: required WhiteboxTools output is empty: %s\n' "$output_path"
    return 1
  fi

  return 0
}

whitebox_tools() {
  local label
  local output_path

  parse_whitebox_arguments "$@"
  label="WhiteboxTools step ${WHITEBOX_PARSED_TOOL:-unknown}"
  output_path="$WHITEBOX_PARSED_OUTPUT"

  run_whitebox required "$label" "$output_path" "$@"
}

run_optional_whitebox() {
  local label
  local output_path

  if [ "$#" -lt 1 ]; then
    printf >&2 'ERROR: run_optional_whitebox requires LABEL\n'
    return 2
  fi

  label="$1"
  shift
  parse_whitebox_arguments "$@"
  output_path="$WHITEBOX_PARSED_OUTPUT"

  run_whitebox optional "$label" "$output_path" "$@"
}
