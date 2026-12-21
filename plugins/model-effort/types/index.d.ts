/** What the main loop's last request ran on, and the `/model` value it ran under. */
export type Seen = { setting: string; model: string; effort: string | null }

/** `seen` is null until the first request. `level` is one that /effort just set. `changes` makes every command a redraw. */
export type Current = { seen: Seen | null; level: string | null; changes: number }

declare module 'claude-code' {
  interface PluginState {
    'model-effort': { current: Current }
  }
}
