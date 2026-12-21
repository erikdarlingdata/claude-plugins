import { atom, read, update } from 'claude-code'
import type { Register } from 'claude-code'

import type { Current } from '../types'

const current = atom({ plugin: 'model-effort', key: 'current' } as const, { seen: null, level: null, changes: 0 } as Current)

// Only what /effort prints once it has set a level. Its error and usage texts list every level.
const SET = /(?:Set effort level|Effort level set) to (low|medium|high|xhigh|max|auto)\b/

/** `claude-opus-5-6[1m]` reads "Opus 5.6"; anything of another shape is shown as it is. */
const modelName = (id: string) => {
  const m = /claude-([a-z]+)-(\d+)(?:[-.](\d{1,2}))?(?!\d)/.exec(id)
  if (!m) return id
  return `${m[1]![0]!.toUpperCase()}${m[1]!.slice(1)} ${m[2]}${m[3] ? `.${m[3]}` : ''}`
}

type EffortSettings = { effortLevel?: unknown; modelSettings?: Record<string, { effortLevel?: unknown } | undefined> }

/** The saved level: the model's own, else the general one. */
const savedLevel = (settings: EffortSettings, model: string) => {
  const level = settings.modelSettings?.[model.replace(/\[.*$/, '')]?.effortLevel ?? settings.effortLevel
  return typeof level === 'string' ? level : null
}

type Engine = { session: { model: () => Promise<string> }; settings: { read: () => Promise<unknown> } }

/** What a picker can change: the model and the saved levels. */
const chosen = async ($: Engine) => {
  const { effortLevel, modelSettings } = (await $.settings.read()) as EffortSettings
  return JSON.stringify([await $.session.model(), effortLevel, modelSettings])
}

export const register: Register = on => {
  // A request carries the model and effort really used, after any fallback or cap.
  on('turn.step', async function* ($, e, next) {
    if (e.agentId === undefined) {
      const seen = { setting: await $.session.model(), model: e.model, effort: e.effort === undefined ? null : String(e.effort) }
      const was = await read($, current)
      const isSame = was.level === null && was.seen?.setting === seen.setting && was.seen.model === seen.model && was.seen.effort === seen.effort
      if (!isSame) await update($, current, c => ({ ...c, seen, level: null }))
    }

    return yield* next(e)
  })

  // Between requests, /model and /effort are the only news of a change.
  on('command.run', async ($, e, next) => {
    if (e.command !== 'effort' && e.command !== 'model') return next(e)

    const before = await chosen($)
    const ran = await next(e)
    const level = e.command === 'effort' ? SET.exec(ran.text ?? '')?.[1] : undefined
    if (level) {
      await update($, current, c => ({ ...c, level, changes: c.changes + 1 }))
    } else if ((await chosen($)) !== before) {
      // A picker may print nothing. One closed without a choice changes nothing, so the label stays.
      await update($, current, c => ({ seen: null, level: null, changes: c.changes + 1 }))
    }

    return ran
  }).catch(($, e, next) => next(e)) // never in the way of a command: replays what already ran

  on('ui.render', { component: 'SessionMode' }, async ($, e, next) => {
    const { seen, level } = await read($, current)
    const setting = await $.session.model()
    const live = seen?.setting === setting ? seen : null
    const model = live?.model ?? setting
    // A request that carried no level ran on a model that takes none, so no level is shown for it.
    const effort = level ?? (live ? live.effort : savedLevel((await $.settings.read()) as EffortSettings, model))
    const label = effort ? `${modelName(model)} ${effort}` : modelName(model)

    return next({ ...e, props: { ...e.props, modes: [...e.props.modes, label] } })
  })
}
