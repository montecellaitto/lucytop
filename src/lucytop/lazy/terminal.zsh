# Private startup file for this interactive shell only.
export ZDOTDIR="$LUCY_ORIGINAL_DOTDIR"
[[ -r "$ZDOTDIR/.zshrc" ]] && source "$ZDOTDIR/.zshrc"
if [[ -z $HISTFILE ]]; then
    HISTFILE="$ZDOTDIR/.lucytop_history"
    HISTSIZE=10000
    SAVEHIST=9000
    [[ -r $HISTFILE ]] && builtin fc -R "$HISTFILE"
fi
autoload -Uz add-zsh-hook
zmodload zsh/datetime
typeset -g _lazy_pending='' _lazy_started='' _lazy_usercmd=''
typeset -g _lazy_prompt='%F{cyan}%n@%m%f %F{green}%~%f %# '
typeset -g _lazy_review='%F{yellow}Review%f %~ %# '
typeset -g _lazy_replying=${LUCY_REPLYING:-0}
[[ -n $LUCY_RESTORED ]] && print -r -- $'\e[2;37m'"$LUCY_RESTORED"$'\e[0m'
unset LUCY_REPLYING LUCY_RESTORED
_lazy_input_prompt() {
    if (( _lazy_replying )) && [[ $_lazy_mode == on ]]; then
        PROMPT='%F{cyan}Reply ›%f '
    else
        PROMPT=$_lazy_prompt
    fi
}
_lazy_input_prompt
_lazy_preexec() {
    [[ $_lazy_mode == on && ! $1 =~ '^[[:space:]]*lazy([[:space:]]|$)' ]] || return
    _lazy_started=$SECONDS
    _lazy_usercmd=$1
    "$LUCY_PYTHON" "$LUCY_HELPER" --event "${_lazy_source:-Local}" <<< "$1"
    _lazy_source=Local
    printf '\033]777;%sB\a' "$LUCY_MARK"
}
_lazy_precmd() {
    local rc=$?
    if [[ -n $_lazy_started ]]; then
        print -r -- "$rc" >| "$LUCY_SESSION/exit-code"
        printf '\033]777;%sE\a' "$LUCY_MARK"
        "$LUCY_PYTHON" "$LUCY_HELPER" --event Exit <<< "$rc  $(( SECONDS - _lazy_started ))s"
        _lazy_started=''
    fi
    _lazy_pending=''
    _lazy_input_prompt
}
typeset -g _lazy_mode=on
lazy() {
    if [[ $1 == help ]]; then
        print -Pr -- '%F{cyan}lazy on | off | status
lazy activate | deactivate
lazy machine [refresh | show]
lazy catalog [advice | ID | delete ID]
lazy timings [summary]
lazy comment <feedback>
lazy optimize [--wait]   Queue the optimizer task (--wait: until it ends)
lazy optimize list
lazy optimize show | apply | rollback ID
optimize sage
lazy route <line>   Show how a line would be handled
lazy doctor         Check Python, Claude, tmux and data files
? <question>        Ask Lazy
?? <task>           Have Lazy write a command for you to edit
remember <text>     Remember something now (Lucy and Luke recall it)
forget <id>         Erase a memory everywhere (⚠ first; forget <id> yes); forget <words> lists the ids
Alt-Enter           Run the line exactly as typed
Ctrl-T  Add advice while Claude works
Ctrl-L  Activity feed
Ctrl-G  Clear session context
Ctrl-R  Search history%f'
        return
    fi
    if [[ $1 == optimize ]]; then
        shift
        if [[ $_lazy_mode == off ]]; then
            print 'Enable Lazy first with lazy on.'
            return 1
        fi
        "$LUCY_PYTHON" "$LUCY_HELPER" --optimize "$@"
        return
    fi
    if [[ $1 == catalog ]]; then
        shift
        "$LUCY_PYTHON" "$LUCY_HELPER" --catalog "$@"
        return
    fi
    case "$*" in
        machine|'machine refresh') "$LUCY_PYTHON" "${LUCY_HELPER:h}/machine.py"; return ;;
        'machine show') command less "$LUCY_DATA_DIR/Machine.md"; return ;;
        timings) "$LUCY_PYTHON" "$LUCY_HELPER" --baseline latest; return ;;
        'timings summary') "$LUCY_PYTHON" "$LUCY_HELPER" --baseline summary; return ;;
        comment\ *)
            [[ $_lazy_mode == on ]] || { print 'Lazy is off'; return 1; }
            "$LUCY_PYTHON" "$LUCY_HELPER" --baseline comment <<< "${*:2}"
            return ;;
        on|activate) _lazy_mode=on ;;
        off|deactivate) _lazy_mode=off ;;
        status|'') print -r -- "Lazy is $_lazy_mode"; "$LUCY_PYTHON" "$LUCY_HELPER" --status; return ;;
        route\ *|doctor|--version|--help) "$LUCY_PYTHON" "${LUCY_HELPER:h:h:h:h}/lazy" "$@"; return ;;
        *) print 'Usage: lazy on | off | status | optimize | machine [refresh|show] | timings [summary] | catalog | comment <text>'; return 2 ;;
    esac
    print -r -- "$_lazy_mode" >| "$LUCY_SESSION/mode"
    print -r -- "Lazy is $_lazy_mode"
}
# True when $1 parses as a complete command: no unclosed quote, bracket or here-document.
_lazy_complete() {
    # Command substitution, so zle keeps the terminal (no job-control handover mid-widget).
    [[ $(command zsh -fn -c "$1" </dev/null >/dev/null 2>&1; print -r -- $?) == 0 ]]
}
_lazy_accept() {
    local answer
    local -a draft_args
    draft_args=(--draft)
    (( _lazy_replying )) && draft_args+=(--reply)
    # The shell is continuing an unfinished command (dquote>, quote>, for> ...): this line
    # belongs to it, not to Lazy. Hand it straight to zsh.
    if [[ -n $PREBUFFER ]]; then
        zle -M 'Shell is finishing an unclosed command (quote or bracket). Close it, or Ctrl-C to cancel.'
        zle .accept-line
        return
    fi
    if [[ -n $_lazy_pending ]]; then
        if (( EPOCHREALTIME - _lazy_pending < ${LUCY_APPROVE_DELAY:-0.35} || PENDING || KEYS_QUEUED_COUNT )); then
            zle -M 'Review first, then press Enter.'
            return
        fi
        if [[ -n $BUFFER ]] && ! "$LUCY_PYTHON" "$LUCY_HELPER" --verify; then
            zle -M 'Selection changed. Ctrl-C to discard and ask again.'
            return
        fi
        if ! _lazy_complete "$BUFFER"; then
            zle -M 'This command is incomplete: a quote, bracket or block is not closed. Fix it, or Ctrl-C to discard.'
            return
        fi
        _lazy_source=Approved
        _lazy_pending=''
        PROMPT=$_lazy_prompt
        zle .accept-line
        return
    fi
    # These are local shell controls. Never elevate the interactive shell.
    if [[ $BUFFER == 'optimize sage' ]]; then
        BUFFER='lazy optimize sage'
        zle .accept-line
        return
    fi
    if [[ $BUFFER =~ '^sudo +lazy +machine( +(show|refresh))?$' ]]; then
        BUFFER=${BUFFER#sudo}
        BUFFER=${BUFFER# }
        zle -M 'Running the machine reference as your account.'
        zle .accept-line
        return
    fi
    if [[ $_lazy_mode == on && $BUFFER == 'lazy comment '* ]]; then
        zle -I
        "$LUCY_PYTHON" "$LUCY_HELPER" --baseline comment <<< "${BUFFER#lazy comment }"
        BUFFER=''
        zle reset-prompt
        return
    fi
    if [[ $_lazy_mode == off || -z ${BUFFER//[[:space:]]/} || $BUFFER =~ '^[[:space:]]*lazy([[:space:]]|$)' \
          || $BUFFER =~ '^[[:space:]]*(exit|logout)[[:space:]]*$' ]]; then
        zle .accept-line
        return
    fi
    zle -I
    printf '\033]777;%sS\a' "$LUCY_MARK"
    local first_kind
    first_kind=$(whence -w -- "${${(Az)BUFFER}[1]}" 2>/dev/null)
    answer=$(LUCY_FIRST_KIND=${first_kind##*: } "$LUCY_PYTHON" "$LUCY_HELPER" "${draft_args[@]}" <<< "$BUFFER")
    local rc=$?
    if (( rc == 10 )) && [[ -z $answer ]]; then
        zle reset-prompt
        zle -R
        printf '\033]777;%sD\a' "$LUCY_MARK"
        zle .accept-line
        return
    fi
    if (( rc == 0 || rc == 1 || rc == 12 )); then
        builtin print -rs -- "$BUFFER"
        (( SAVEHIST > 0 )) && builtin fc -AI "$HISTFILE"
    fi
    # Discard queued keystrokes before displaying the proposed command.
    "$LUCY_PYTHON" -c 'import termios; termios.tcflush(0,termios.TCIFLUSH)' </dev/tty 2>/dev/null || true
    if (( rc == 13 )); then
        # Timed out, failed or cancelled: keep the line and any pending question.
        printf '\r\033[2K\033[33m%s\033[0m\n' "$answer"
        CURSOR=${#BUFFER}
        _lazy_input_prompt
    elif (( rc == 12 )); then
        _lazy_replying=1
        BUFFER=''
        printf '\r\033[2K\033[1;36m%s\033[0m\n\033[2;37m%s\033[0m\n' "$answer" 'Type your answer. Alt-Enter runs a shell command instead. Ctrl-G drops the question.'
        _lazy_input_prompt
    elif (( rc == 0 )) && [[ -n $answer && $answer != *$'\n'* ]]; then
        _lazy_replying=0
        _lazy_pending=$EPOCHREALTIME
        PROMPT=$_lazy_review
        BUFFER=$answer
        CURSOR=${#BUFFER}
        # Nothing was printed, so repaint the prompt to show Review.
        zle reset-prompt
    else
        printf '\r\033[2K%s\n' "${answer:-No proposal returned.}"
        if (( rc == 1 )); then
            BUFFER=''
            _lazy_replying=0
            _lazy_input_prompt
        fi
    fi
    # No reset-prompt here: after zle -I, zle redraws the prompt below the output by itself.
    # Forcing a redraw moved the cursor up one line and erased Lazy's answer.
    printf '\033]777;%sD\a' "$LUCY_MARK"
}
_lazy_clear() {
    "$LUCY_PYTHON" "$LUCY_HELPER" --clear
    _lazy_replying=0
    _lazy_input_prompt
    zle reset-prompt
    zle -M 'Selection and conversation cleared'
}
_lazy_feed() {
    zle -I
    print -r -- "Live feed: tail -F ${(q)LUCY_SESSION}/activity.log"
    if [[ -n $TMUX ]]; then
        command tmux display-popup -E -w 90% -h 80% "less +G ${(q)LUCY_SESSION}/activity.log"
    else
        command less +G "$LUCY_SESSION/activity.log"
    fi
    zle reset-prompt
}
add-zsh-hook preexec _lazy_preexec
add-zsh-hook precmd _lazy_precmd
_lazy_literal() {
    # A proposal under review keeps the normal approval guard.
    if [[ -n $_lazy_pending ]]; then
        zle _lazy_accept
        return
    fi
    zle .accept-line
}
zle -N _lazy_accept
zle -N _lazy_literal
zle -N _lazy_clear
zle -N _lazy_feed
bindkey '^M' _lazy_accept
bindkey '^J' _lazy_accept
bindkey '^[^M' _lazy_literal
bindkey '^[^J' _lazy_literal
bindkey '^G' _lazy_clear
bindkey '^L' _lazy_feed
if [[ -n $TMUX ]]; then
    _lazy_page() { command tmux copy-mode -u -t "$TMUX_PANE" }
    zle -N _lazy_page
    bindkey '^[[5~' _lazy_page
    if [[ -n $LUCY_ZOOM_KEY ]]; then
        # ui.lazy.zoom_key: zoom this pane to the whole window and back (B19)
        _lazy_zoom() { command tmux resize-pane -Z -t "$TMUX_PANE" }
        zle -N _lazy_zoom
        bindkey "$LUCY_ZOOM_KEY" _lazy_zoom
    fi
fi
_lazy_highlight() {
    local pattern='^([[:space:]]*)(lazy)($|[[:space:]]+)([[:alnum:]_-]*)'
    region_highlight=("${(@)region_highlight:#*memo=lazy_control}")
    if [[ $BUFFER =~ $pattern ]]; then
        local -i start=${#match[1]} substart=$(( ${#match[1]} + 4 + ${#match[3]} ))
        region_highlight+=("$start $((start+4)) fg=yellow,bold memo=lazy_control")
        if [[ -n $match[4] ]]; then
            region_highlight+=("$substart $((substart+${#match[4]})) fg=cyan,bold memo=lazy_control")
        fi
    fi
}
autoload -Uz add-zle-hook-widget
add-zle-hook-widget line-pre-redraw _lazy_highlight
if [[ -p "$LUCY_SESSION/draft.pipe" ]]; then
    zmodload zsh/system
    sysopen -r -w -o cloexec,nonblock -u _lazy_draft_fd -- "$LUCY_SESSION/draft.pipe"
    _lazy_insert_draft() {
        local notification
        read -r -k 1 -u $_lazy_draft_fd notification
        [[ -f "$LUCY_SESSION/draft.txt" ]] || return
        if [[ -n $BUFFER || -n $_lazy_pending ]] || (( _lazy_replying )); then
            print -rn -- busy >| "$LUCY_SESSION/draft.answer"
            return
        fi
        print -rn -- '{}' >| "$LUCY_SESSION/selection.json"
        BUFFER=$(<"$LUCY_SESSION/draft.txt")
        CURSOR=${#BUFFER}
        _lazy_pending=$EPOCHREALTIME
        PROMPT=$_lazy_review
        zle reset-prompt
        print -rn -- OK >| "$LUCY_SESSION/draft.answer"
    }
    zle -N _lazy_insert_draft
    zle -F -w $_lazy_draft_fd _lazy_insert_draft
fi
if [[ -z $LUCY_HEADER ]]; then
    "$LUCY_PYTHON" "${LUCY_HELPER:h}/header.py" --once
fi
