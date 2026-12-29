#!/usr/bin/env bash

# Set up / tear down the display around a Sunshine stream
#
# Usage: stream-resolution.sh do|undo

set -uo pipefail

PHYS="${STREAM_PHYS_OUTPUT:-DP-1}"
VIRT="${STREAM_VIRT_OUTPUT:-STREAM}"

STATE="${XDG_RUNTIME_DIR:-/tmp}/stream-display.${PHYS}.workspace"

log() { echo "[stream-display] $*" >&2; }

ensure_hypr() {
	hyprctl version >/dev/null 2>&1 && return 0

	local json his sock
	json="$(hyprctl instances -j 2>/dev/null)" || return 1
	his="$(printf '%s' "$json" | jq -r 'sort_by(.time) | last | .instance // empty' 2>/dev/null)"
	sock="$(printf '%s' "$json" | jq -r 'sort_by(.time) | last | .wl_socket // empty' 2>/dev/null)"
	[ -n "$his" ] || return 1

	export HYPRLAND_INSTANCE_SIGNATURE="$his"
	[ -n "$sock" ] && export WAYLAND_DISPLAY="$sock"
	log "stale instance signature — switched to $his (${sock:-wayland socket unknown})"

	hyprctl version >/dev/null 2>&1
}

has_output() {
	hyprctl monitors all 2>/dev/null | grep -q "^Monitor $1 "
}

# Prints "<width>x<height>x<scale>" for the given output.
geometry() {
	hyprctl monitors all -j 2>/dev/null | python3 -c "
import json,sys
for m in json.load(sys.stdin):
    if m['name']==sys.argv[1]:
        print(f\"{m['width']}x{m['height']}x{m['scale']:g}\")
        break
" "$1" 2>/dev/null
}

active_workspace() {
	hyprctl monitors all -j 2>/dev/null | python3 -c "
import json,sys
for m in json.load(sys.stdin):
    if m['name']==sys.argv[1]:
        print(m['activeWorkspace']['id'])
        break
" "$1" 2>/dev/null
}

restore_display() {
	hyprctl reload >/dev/null || log "reload FAILED"
	sleep 1
	if has_output "$VIRT"; then
		hyprctl output remove "$VIRT" >/dev/null && log "removed $VIRT"
	fi
}

case "${1:-}" in
do)
	if ! ensure_hypr; then
		log "no Hyprland instance reachable — skipping display setup"
		exit 0
	fi

	W="${SUNSHINE_CLIENT_WIDTH:-3840}"
	H="${SUNSHINE_CLIENT_HEIGHT:-2160}"
	F="${SUNSHINE_CLIENT_FPS:-60}"
	WANT="${W}x${H}x1"

	PREV_WS="$(active_workspace "$PHYS")"

	if [ -z "$PREV_WS" ] && [ "$(geometry "$VIRT")" = "$WANT" ]; then
		log "already set up ($PHYS off, $VIRT at ${W}x${H} scale 1) — nothing to do"
		exit 0
	fi

	if [ -n "$PREV_WS" ]; then
		log "client requested ${W}x${H}@${F}; $PHYS is on workspace $PREV_WS"
		printf '%s\n' "$PREV_WS" >"$STATE" 2>/dev/null ||
			log "WARNING: could not write $STATE"
	else
		PREV_WS="$(cat "$STATE" 2>/dev/null)"
		if [ -n "$PREV_WS" ]; then
			log "client requested ${W}x${H}@${F}; $PHYS is off — reusing workspace $PREV_WS from this session's setup"
		else
			PREV_WS="$(active_workspace "$VIRT")"
			log "client requested ${W}x${H}@${F}; $PHYS is off and no saved workspace — keeping $VIRT's current one (${PREV_WS:-unknown})"
		fi
	fi

	SETUP_DONE=0
	on_abnormal_exit() {
		[ "$SETUP_DONE" = 1 ] && return
		log "interrupted before completion — restoring $PHYS"
		restore_display
	}
	trap on_abnormal_exit EXIT
	trap 'exit 1' INT TERM HUP

	if ! has_output "$VIRT"; then
		if ! hyprctl output create headless "$VIRT" >/dev/null; then
			log "could not create $VIRT — falling back to $PHYS"
			SETUP_DONE=1
			exit 0
		fi
		sleep 0.5
	fi

	if wlr-randr --output "$PHYS" --off 2>/dev/null; then
		log "$PHYS switched off"
		sleep 0.5
	else
		log "WARNING: could not switch $PHYS off"
	fi

	applied=0
	for attempt in 1 2 3 4 5; do
		wlr-randr --output "$VIRT" --custom-mode "${W}x${H}@${F}" \
			--scale 1 --pos 0,0 2>/dev/null
		sleep 0.6
		GOT="$(geometry "$VIRT")"
		if [ "$GOT" = "$WANT" ]; then
			log "$VIRT confirmed at ${W}x${H} scale 1 (attempt $attempt)"
			applied=1
			break
		fi
		log "attempt $attempt: got [$GOT], wanted [$WANT]"
	done

	[ "$applied" = 1 ] ||
		log "FAILED: $VIRT stuck at [$(geometry "$VIRT")] — streaming anyway"

	if [ -n "$PREV_WS" ]; then
		if hyprctl eval "hl.get_monitor(\"$VIRT\"):set_workspace($PREV_WS)" \
			>/dev/null 2>&1; then
			sleep 0.3
			NOW_WS="$(active_workspace "$VIRT")"
			if [ "$NOW_WS" = "$PREV_WS" ]; then
				log "$VIRT showing workspace $PREV_WS"
			else
				log "WARNING: $VIRT is on workspace ${NOW_WS:-?}, wanted $PREV_WS"
			fi
		else
			log "WARNING: set_workspace($PREV_WS) on $VIRT was refused"
		fi
	else
		log "WARNING: no workspace id from $PHYS, $STATE or $VIRT — stream may show an empty one"
	fi

	SETUP_DONE=1
	;;
undo)

	rm -f "$STATE"

	if ! ensure_hypr; then

		log "no Hyprland instance reachable — nothing to restore"
		exit 0
	fi

	if ! has_output "$VIRT" &&
		hyprctl monitors 2>/dev/null | grep -q "^Monitor $PHYS "; then
		log "nothing to undo ($PHYS already active, no $VIRT)"
		exit 0
	fi
	log "restoring $PHYS"
	restore_display

	FINAL=""
	for _ in 1 2 3 4 5 6 7 8 9 10; do
		FINAL="$(geometry "$PHYS")"
		[ -n "$FINAL" ] && break
		sleep 0.5
	done
	if [ -n "$FINAL" ]; then
		log "$PHYS final state: [$FINAL] on workspace $(active_workspace "$PHYS")"
	else
		log "WARNING: $PHYS has not come back after 5s — check the display"
	fi
	;;
*)
	echo "Usage: $0 do|undo" >&2
	exit 1
	;;
esac
