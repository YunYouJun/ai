#!/usr/bin/env bash
set -euo pipefail

# Wrapper for OpenAI Codex CLI Plan Review & Code Review
# Follows Codex CLI's configured default model (~/.codex/config.toml) with xhigh reasoning effort by default.

MODEL="${CODEX_REVIEW_MODEL:-}"
EFFORT="${CODEX_REVIEW_EFFORT:-xhigh}"
OUT_FILE="${CODEX_REVIEW_OUT:-/tmp/codex-review-last.md}"

COMMON_ARGS=(exec -s read-only --ephemeral -c 'approval_policy="never"'
  -c "model_reasoning_effort=\"${EFFORT}\"" -o "$OUT_FILE")
if [[ -n "$MODEL" ]]; then
  COMMON_ARGS+=(-m "$MODEL")
fi

usage() {
  cat <<'EOF'
Usage:
  codex-review.sh plan <plan-file|-> [custom-prompt]
  codex-review.sh code [--uncommitted | --base <branch> | --commit <sha>]
  codex-review.sh custom "<prompt>"

Environment overrides:
  CODEX_REVIEW_MODEL   Model name (optional; defaults to ~/.codex/config.toml)
  CODEX_REVIEW_EFFORT  Reasoning effort (default: xhigh)
  CODEX_REVIEW_OUT     Output markdown path (default: /tmp/codex-review-last.md)
EOF
}

if [[ $# -lt 1 ]]; then
  usage
  exit 1
fi

MODE="$1"
shift

case "$MODE" in
  plan)
    if [[ $# -lt 1 ]]; then
      echo "Error: 'plan' mode requires a <plan-file> path (or '-' for stdin)." >&2
      exit 1
    fi
    PLAN_FILE="$1"
    shift
    EXTRA_PROMPT="${*:-}"
    if [[ "$PLAN_FILE" == "-" ]]; then
      PLAN_DIR=$(mktemp -d "${TMPDIR:-/tmp}/codex-plan.XXXXXXXX")
      trap 'rm -f -- "$PLAN_FILE"; rmdir -- "$PLAN_DIR"' EXIT
      PLAN_FILE="$PLAN_DIR/plan.md"
      cat > "$PLAN_FILE"
    fi
    if [[ ! -f "$PLAN_FILE" || ! -r "$PLAN_FILE" ]]; then
      printf 'Error: cannot read plan file %s\n' "$PLAN_FILE" >&2
      exit 1
    fi
    PROMPT="You are a Staff Engineer performing an adversarial Plan Review. Read the implementation plan at '${PLAN_FILE}' and verify its assumptions against this repository. Categorize findings into:
- MUST_FIX: architectural flaws, invalid file/API assumptions, concurrency/state bugs, security risks, or missing critical edge cases.
- SHOULD_FIX: simpler alternatives, missing test strategy, or repo convention mismatches.
- NIT: minor suggestions.
${EXTRA_PROMPT}
End with 'VERDICT: APPROVED' or 'VERDICT: REVISE'."

    codex "${COMMON_ARGS[@]}" -- "$PROMPT" </dev/null
    ;;

  code)
    case "$#:${1:-}" in
      0:) set -- --uncommitted ;;
      1:--uncommitted) ;;
      1:--base=?*|1:--commit=?*) set -- "${1%%=*}" "${1#*=}" ;;
      2:--base|2:--commit) ;;
      1:-h|1:--help) usage; exit 0 ;;
      *)
        echo "Error: 'code' mode accepts --uncommitted, --base <branch>, or --commit <sha>." >&2
        exit 1
        ;;
    esac
    if [[ $# -eq 2 && ( -z "$2" || "$2" == -* ) ]]; then
      printf 'Error: %s requires a Git ref.\n' "$1" >&2
      exit 1
    fi
    codex "${COMMON_ARGS[@]}" review "$@" </dev/null
    ;;

  custom)
    if [[ $# -lt 1 ]]; then
      echo "Error: 'custom' mode requires a prompt string." >&2
      exit 1
    fi
    codex "${COMMON_ARGS[@]}" -- "$*" </dev/null
    ;;

  -h|--help|help)
    usage
    exit 0
    ;;

  *)
    echo "Unknown mode: $MODE" >&2
    usage
    exit 1
    ;;
esac

echo ""
echo "✅ Codex review saved to: $OUT_FILE"
