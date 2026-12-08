import type { EngineInterface, Register } from 'claude-code'

// A main-session turn that ends while this tab is not focused raises a
// "tab-unread:set" notification. The tab getting the focus back, or a prompt
// typed in it, raises "tab-unread:clear". The plugin's Notification hook
// (scripts/tab-unread-notify.sh) turns each one into the terminal sequence
// that sets or clears the tab's ring: only a hook's answer can write a
// sequence to the terminal.
//
// Claude Code also hands each notification to the person's notification
// channel. In Windows Terminal that channel sends nothing. Where a channel
// shows it (iTerm2, kitty, Ghostty, a desktop host), the markers would show
// as notifications, so the plugin clears the ring once more and then stops
// for the rest of the session.
//
// The mark and the mode live in $.state, so a reload of the plugin keeps them.

const SET_BELL = 'tab-unread:set:bell'
const SET_QUIET = 'tab-unread:set:quiet'
const CLEAR = 'tab-unread:clear'
const TITLE = 'tab-unread'

// A channel that only rings the bell shows no text, so the markers can go there.
const QUIET_CHANNELS = new Set(['terminal_bell'])

const FOCUS = { plugin: 'engine', key: 'focus' } as const
const MARKED = { plugin: 'tab-unread', key: 'isMarked' } as const
const MODE = { plugin: 'tab-unread', key: 'mode' } as const

const readFocus = async ($: EngineInterface) => {
  try {
    return (await $.state.get(FOCUS)).value
  } catch {
    return 'unknown'
  }
}

const clear = async ($: EngineInterface) => {
  const { value: isMarked = false } = await $.state.get(MARKED)
  const { value: mode = 'on' } = await $.state.get(MODE)
  if (!isMarked || mode === 'off') return
  await $.state.set(MARKED, false)
  if (mode === 'closing') await $.state.set(MODE, 'off')
  try {
    await $.ui.notify(CLEAR, { title: TITLE })
  } catch {
    // Nothing to undo.
  }
}

export const register: Register = (on, options) => {
  const setText = options.bell === false ? SET_QUIET : SET_BELL

  on('turn.complete', async ($, e, next) => {
    const done = await next(e)
    if (e.agentId !== undefined || e.isAborted) return done
    if ((await readFocus($)) !== 'blurred') return done
    const { value: mode = 'on' } = await $.state.get(MODE)
    if (mode !== 'on') return done
    await $.state.set(MARKED, true)
    try {
      const sent = await $.ui.notify(setText, { title: TITLE })
      if (sent.isSent && !QUIET_CHANNELS.has(sent.channel)) {
        await $.state.set(MODE, 'closing')
        $.ui.toast(`tab-unread is off for this session: your notification channel (${sent.channel}) shows its markers as notifications. It is made for Windows Terminal.`)
      }
    } catch {
      // A failed write leaves the tab as it is.
    }
    return done
  })

  on('state.set', { plugin: 'engine', key: 'focus' }, async ($, e, next) => {
    const done = await next(e)
    if (e.value === 'focused') await clear($)
    return done
  })

  on('prompt.submit', async ($, e, next) => {
    // A prompt nobody typed, or one that arrives while the tab is not focused
    // (a task notification, a scheduled run), is no sign that the person has
    // seen the tab.
    if (!e.isMeta && (await readFocus($)) !== 'blurred') await clear($)
    return next(e)
  })
}
