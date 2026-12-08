// 'on' works as made. 'closing': a notification channel showed the markers,
// so the next clear is the last one. 'off': nothing more this session.
export type Mode = 'on' | 'closing' | 'off'

declare module 'claude-code' {
  interface PluginState {
    'tab-unread': {
      // True while this tab shows the ring: set at a turn end with the tab not
      // focused, cleared when the tab gets the focus back or a prompt is typed.
      isMarked: boolean
      mode: Mode
    }
  }
}
