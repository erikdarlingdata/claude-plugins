import type { EngineInterface, PluginOptions, Register } from 'claude-code'

const HEADER = 'Lines every dispatch includes:'
const SKIP_TYPES = 'fork,claude-code-guide,web-fetch,statusline-setup'
const PACING_TYPES = '^(lane|lane-deep|lane-haiku|worker-.*)$'

const slashes = (p: string) => p.trim().replace(/\\/g, '/').replace(/\/+$/, '')
const text = (v: unknown, fallback: string) => (typeof v === 'string' && v.trim() ? v.trim() : fallback)
// Compared without case or runs of whitespace, so a re-wrapped copy of a line still counts as present.
const squash = (s: string) => s.replace(/\s+/g, ' ').trim().toLowerCase()
// A block's first line without its list marker and quotes: the lines file quotes each bullet, an agent file holds the same rule bare.
const core = (line: string) => squash(line.trim().replace(/^(?:[-*+]|\d+\.)\s+/, '').replace(/^["“”]+/, '').replace(/["“”]+\.?$/, ''))

// The text under the first heading, and under the second one. Text before the first heading and under a third is ignored.
function blocksOf(markdown: string): string[] {
  const blocks: string[][] = []
  for (const line of markdown.split(/\r?\n/)) {
    if (/^#{1,6}\s/.test(line)) {
      blocks.push([])
    } else if (blocks.length > 0) {
      blocks[blocks.length - 1].push(line)
    }
  }

  return blocks.slice(0, 2).map(b => b.join('\n').trim())
}

// A missing file is no lines, not an error.
const readText = ($: EngineInterface, path: string) => $.fs.read(path).then(body => String(body)).catch(() => '')

export const register: Register = (on, options: PluginOptions) => {
  on('agent.spawn', async ($, e, next) => {
    const type = e.subagentType ?? ''
    const skip = text(options.skip_types, SKIP_TYPES).split(',').map(s => s.trim().toLowerCase()).filter(Boolean)
    if (skip.includes(type.toLowerCase())) {
      return next(e)
    }
    const pacing = new RegExp(text(options.pacing_types, PACING_TYPES), 'i') // a bad pattern throws: the spawn goes ahead unchanged

    const configDir = await $.env.get('CLAUDE_CONFIG_DIR')
    const home = (await $.env.get('HOME')) || (await $.env.get('USERPROFILE')) || ''
    const homeClaude = `${slashes(home)}/.claude`
    const config = slashes(configDir || homeClaude)
    // A second profile folder usually has no files of its own: an empty read falls back to the same file under ~/.claude. An explicit option is never second-guessed.
    const readOrHome = async (explicit: string, path: string, sub: string) => {
      const own = await readText($, path)

      return own.trim() || explicit || config === homeClaude ? own : readText($, `${homeClaude}/${sub}`)
    }
    const linesOption = text(options.lines_file, '')
    const [every = '', pace = ''] = blocksOf(await readOrHome(linesOption, slashes(linesOption || `${config}/DISPATCH-LINES.md`), 'DISPATCH-LINES.md'))
    // A plugin agent's type is <plugin>:<agent> (#110): the pacing pattern is tried on the bare agent name too.
    const colon = type.lastIndexOf(':')
    const bare = type.slice(colon + 1)
    const wanted = [every, pacing.test(type) || pacing.test(bare) ? pace : ''].filter(Boolean)
    if (wanted.length === 0) {
      return next(e)
    }

    // The agent's own file, when its type is a plain name. A plugin agent's file is found through Claude Code's plugin registry (#110).
    const agentsOption = text(options.agents_dir, '')
    let agentFile = ''
    if (/^[\w.-]+$/.test(type)) {
      agentFile = squash(await readOrHome(agentsOption, `${slashes(agentsOption || `${config}/agents`)}/${type}.md`, `agents/${type}.md`))
    } else if (colon > 0 && /^[\w.-]+$/.test(bare)) {
      const plugin = type.slice(0, colon)
      let registry: unknown = {}
      try {
        registry = JSON.parse(await readOrHome('', `${config}/plugins/installed_plugins.json`, 'plugins/installed_plugins.json'))
      } catch {
        // a malformed registry is no agent file
      }
      const plugins = (registry as { plugins?: Record<string, unknown> } | null)?.plugins ?? {}
      const paths: string[] = []
      // Entries are keyed <plugin>@<marketplace>, each a list of installs: every install of the plugin is read.
      for (const [key, installs] of Object.entries(plugins)) {
        if (key.split('@')[0] !== plugin || !Array.isArray(installs)) {
          continue
        }
        for (const install of installs) {
          const root = (install as { installPath?: unknown } | null)?.installPath
          if (typeof root === 'string' && root.trim()) {
            paths.push(`${slashes(root)}/agents/${bare}.md`)
          }
        }
      }
      agentFile = squash((await Promise.all([...new Set(paths)].map(path => readText($, path)))).join('\n'))
    }
    const prompt = squash(e.prompt ?? '')
    const missing = wanted.filter(block => {
      const first = core(block.split('\n').find(l => l.trim()) ?? '')

      return first !== '' && !prompt.includes(first) && !agentFile.includes(first)
    })
    if (missing.length === 0) {
      return next(e)
    }

    return next({ ...e, prompt: `${e.prompt ?? ''}\n\n${HEADER}\n\n${missing.join('\n\n')}` })
  }).catch(($, e, next) => next(e)) // a missing file, a bad pattern or any other failure: the agent spawns unchanged
}
