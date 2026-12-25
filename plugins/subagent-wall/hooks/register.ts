import { atom, read, update } from 'claude-code'
import type { EngineInterface, Register } from 'claude-code'

import type { Tracked } from '../types'

const agents = atom({ plugin: 'subagent-wall', key: 'agents' } as const, {} as Record<string, Tracked>)

// Subagents that edited a file or were already nudged. A resumed subagent is spawned again under the same id,
// so this outlives the entry above.
const settled = atom({ plugin: 'subagent-wall', key: 'settled' } as const, [] as string[])

const EDIT_TOOLS = new Set(['Edit', 'Write', 'NotebookEdit'])
// Shell commands that change files or commit them.
const SHELL_EDIT = /\bgit\b[^|;&\n]*\scommit\b|\b(sed|perl)\s+-\w*i|\.write(_text|_bytes)?\(|\b(Set-Content|Out-File)\b/

// A zsh expansion flag, such as ${(f)F} or ${(j: :)args}, outside a quoted heredoc. Claude Code asks a person to
// approve these even in bypass mode, so the subagent waits until someone looks.
const ZSH_FLAG = /\$\{\([A-Za-z@%#~:. ]{1,10}\)[\w"$=^~:@{]/
const QUOTED_HEREDOC = /<<-?\s*(['"])(\w+)\1[\s\S]*?\n\s*\2(?!\w)/g
const hasZshFlag = (command: unknown) => ZSH_FLAG.test(String(command ?? '').replace(QUOTED_HEREDOC, ''))

// What stays allowed past the limit: git and gh commands, and note writes.
const GIT_GH = /^(git|gh)(\s|$)/
const isNote = (path: unknown) => /\.(md|txt)$/.test(String(path ?? '').trim().toLowerCase())

function patch($: EngineInterface, id: string, fn: (t: Tracked) => Tracked) {
  return update($, agents, all => (all[id] ? { ...all, [id]: fn(all[id]) } : all))
}

// Changes an agent's entry only if `isDue` still holds, and says whether it did. Tool calls run in parallel,
// so without this each of them would send the same note.
async function claim($: EngineInterface, id: string, isDue: (t: Tracked) => boolean, change: Partial<Tracked>) {
  let isMine = false
  await patch($, id, t => {
    isMine = isDue(t)

    return isMine ? { ...t, ...change } : t
  })

  return isMine
}

// Adds an agent to the settled list, and says whether it was new there.
async function settle($: EngineInterface, id: string) {
  let isNew = false
  await update($, settled, ids => {
    isNew = !ids.includes(id)

    return isNew ? [...ids, id].slice(-500) : ids
  })

  return isNew
}

export const register: Register = (on, options) => {
  const warnMs = Number(options.warnMinutes ?? 45) * 60000
  const limitMs = Number(options.limitMinutes ?? 60) * 60000
  // How often a subagent is told its elapsed time and context, so it can pace itself from the start.
  const reportMs = Number(options.reportEveryMinutes ?? 15) * 60000
  const nudgeTokens = Number(options.noEditNudgeK ?? 100) * 1000
  // The agent types that change code; only they get the no-edit nudge.
  const codeTypes = new Set(
    String(options.codeAgentTypes ?? 'general-purpose')
      .split(/[\s,]+/)
      .filter(Boolean),
  )

  on('agent.spawn', async ($, e, next) => {
    const spawned = await next(e)
    const id = spawned.agentId
    if (id) {
      const startedAt = await $.clock.now()
      await update($, agents, all => ({
        ...all,
        [id]: { type: e.subagentType, startedAt, context: 0, hasTimeWarning: false, lastReportSlot: 0 },
      }))
    }

    return spawned
  }).catch(($, e, next) => next(e))

  on('turn.step', async function* ($, e, next) {
    const response = yield* next(e)
    const usage = response.usage
    if (e.agentId && usage) {
      const context = usage.input_tokens + usage.cache_read_input_tokens + usage.cache_creation_input_tokens
      await patch($, e.agentId, t => ({ ...t, context }))
    }

    return response
  })

  on('turn.complete', async ($, e, next) => {
    const id = e.agentId
    if (id) {
      await update($, agents, all => {
        const { [id]: _, ...rest } = all

        return rest
      })
    }

    return next(e)
  })

  on('tool.call', async ($, e, next) => {
    const id = e.agentId
    if (id && e.tool === 'Bash' && hasZshFlag(e.command)) {
      return {
        deny:
          'subagent-wall: a zsh expansion flag such as ${(f)F} stops at an approval prompt and waits for a person. ' +
          'Make one call per file, or loop with: printf \'%s\\n\' "$F" | while IFS= read -r f; do ...; done',
      }
    }

    const tracked = id ? (await read($, agents))[id] : undefined
    if (!id || !tracked) {
      return next(e)
    }

    const elapsed = (await $.clock.now()) - tracked.startedAt
    const minutes = Math.floor(elapsed / 60000)

    if (limitMs > 0 && elapsed >= limitMs) {
      const isAllowed =
        e.tool === 'Bash' || e.tool === 'PowerShell'
          ? GIT_GH.test(String(e.command ?? '').trim())
          : e.tool === 'Write' || e.tool === 'Edit'
            ? isNote(e.file_path)
            : false
      if (!isAllowed) {
        return {
          deny:
            `subagent-wall: ${minutes} minutes, at or past the ${limitMs / 60000}-minute limit. ` +
            'From here only git/gh commands and .md/.txt writes are allowed. Commit, push, put your report ' +
            'in the PR body or your final message, and end your turn.',
        }
      }
    }

    const ran = await next(e)
    if (ran.deny !== undefined) {
      return ran
    }

    const notes: string[] = []
    const isShell = e.tool === 'Bash' || e.tool === 'PowerShell'
    if (ran.isError !== true && (EDIT_TOOLS.has(e.tool) || (isShell && SHELL_EDIT.test(String(e.command ?? ''))))) {
      await settle($, id)
    }

    if (warnMs > 0 && elapsed >= warnMs && (await claim($, id, t => !t.hasTimeWarning, { hasTimeWarning: true }))) {
      notes.push(
        `subagent-wall: ${minutes} minutes in. At ${limitMs / 60000} minutes only git, gh and .md/.txt writes ` +
        'will be allowed. Start no new item: finish the one in hand, commit, push, and report.',
      )
    }

    // A progress report on each interval, until the warning takes over. Agents stored by an older version
    // have no lastReportSlot.
    const slot = reportMs > 0 ? Math.floor(elapsed / reportMs) : 0
    const reportCeiling = warnMs > 0 ? warnMs : limitMs
    if (slot >= 1 && (reportCeiling <= 0 || elapsed < reportCeiling) &&
        (await claim($, id, t => slot > (t.lastReportSlot ?? 0), { lastReportSlot: slot }))) {
      const used = limitMs > 0 ? `${minutes} of ${limitMs / 60000} minutes used` : `${minutes} minutes used`
      notes.push(`subagent-wall: ${used}, about ${Math.round(tracked.context / 1000)}k tokens of context.`)
    }

    if (nudgeTokens > 0 && codeTypes.has(tracked.type) && tracked.context >= nudgeTokens && (await settle($, id))) {
      notes.push(
        `subagent-wall: about ${Math.round(tracked.context / 1000)}k tokens of context and no file edited yet. ` +
        'If your task is to change code, stop exploring: make the change now from what you know, or report what ' +
        'blocks you. If it is read-only, such as a review, carry on and finish your checks.',
      )
    }

    return notes.length > 0 ? { ...ran, context: [...(ran.context ?? []), ...notes] } : ran
  }).catch(($, e, next) => next(e)) // if the wall itself fails, the call goes ahead (replayed if it already ran)
}
