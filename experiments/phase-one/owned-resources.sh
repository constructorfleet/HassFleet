#!/usr/bin/env bash
# A caller supplies outer(), label_key and the run prefix.
# shellcheck disable=SC2154

remove_owned() {
    local kind=$1 name=$2 actual field
    if [[ "$kind" == container ]]; then
        field=.Config.Labels
    else
        field=.Labels
    fi
    if ! actual=$(outer inspect --type "$kind" --format "{{index $field \"$label_key\"}}" \
        "$name" 2>/dev/null); then
        return
    fi
    if [[ "$actual" != "$prefix" ]]; then
        printf 'Cleanup left %s %s because its owner label differs\n' "$kind" "$name" >&2
        return 1
    fi
    if [[ "$kind" == container ]]; then
        outer rm --force --volumes "$name" >/dev/null
    else
        outer "$kind" rm "$name" >/dev/null
    fi
}
