#!/bin/sh
# Notification hook of the tab-unread plugin.
# The plugin's module raises "tab-unread:set:bell", "tab-unread:set:quiet" or
# "tab-unread:clear" as a notification. A hook has no terminal, so this script
# hands the sequence back to Claude Code in the terminalSequence field, and
# Claude Code writes it to the terminal: the Windows Terminal progress ring
# (OSC 9;4), with a bell (BEL) for :set:bell. Other notifications get no answer.
input=$(cat)
case "$input" in
    *tab-unread:set:bell*)
        printf '%s\n' '{"terminalSequence":"\u0007\u001b]9;4;4;100\u0007"}'
        ;;
    *tab-unread:set:*)
        printf '%s\n' '{"terminalSequence":"\u001b]9;4;4;100\u0007"}'
        ;;
    *tab-unread:clear*)
        printf '%s\n' '{"terminalSequence":"\u001b]9;4;0\u0007"}'
        ;;
esac
exit 0
