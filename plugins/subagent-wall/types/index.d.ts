export type Tracked = {
  type: string
  startedAt: number
  context: number
  hasTimeWarning: boolean
  // The last report interval told to the agent. Absent in agents stored by an older version.
  lastReportSlot?: number
}

declare module 'claude-code' {
  interface PluginState {
    'subagent-wall': { agents: Record<string, Tracked>; settled: string[] }
  }
}
