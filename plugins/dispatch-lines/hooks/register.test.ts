import type { On } from 'claude-code'
import type { Engine } from 'claude-code/testing'
import { expect, test } from 'claude-code/testing'

const CONFIG = 'C:/Cfg'
const BRIEF = 'Fix the off-by-one in the grid.'
const EVERY = 'Never paste full test output.\nRead files by offset and limit.'
const PACING = 'Stop and write a handoff note past about 150k.'
const LINES = `# Every dispatch\n\n${EVERY}\n\n# Pacing\n\n${PACING}\n`

// The engine's side: env, an in-memory file system, and a bottom spawn handler that records the prompt it was given.
const engineBottom = (on: On, files: Record<string, string>, env: Record<string, string> = { CLAUDE_CONFIG_DIR: CONFIG }) => {
  // On macOS and Linux a drive-letter path is resolved against the plugin folder (<root>/C:/x); drop everything before the drive letter.
  const norm = (path: string) => path.split('\\').join('/').replace(/^.*\/(?=[A-Za-z]:\/)/, '')
  on('env.get', async (_$, e) => ({ value: env[(e as { name: string }).name] }) as never)
  on('fs.read', async (_$, e) => {
    const { path } = e as unknown as { path: string }
    if (!(norm(path) in files)) throw new Error(`missing ${path}`)
    return { value: files[norm(path)] } as never
  })
  const seen: string[] = []
  on('agent.spawn', async (_$, e) => {
    seen.push(e.prompt)
    return { model: 'x', agentId: 'a1' }
  })

  return seen
}

// The prompt the subagent ran with.
const spawn = async ($: Engine, seen: string[], subagentType: string, prompt = BRIEF) => {
  await $.agent.spawn({ prompt, description: 'x', subagentType })

  return seen[seen.length - 1]
}

const DEFAULT_FILES = { [`${CONFIG}/DISPATCH-LINES.md`]: LINES }

test('a reviewer gets the every-dispatch block, not the pacing block', async ($, on) => {
  const seen = engineBottom(on, DEFAULT_FILES)
  expect(await spawn($, seen, 'code-reviewer')).toBe(`${BRIEF}\n\nLines every dispatch includes:\n\n${EVERY}`)
})

test('a lane or worker type gets both blocks', async ($, on) => {
  const seen = engineBottom(on, DEFAULT_FILES)
  const both = `${BRIEF}\n\nLines every dispatch includes:\n\n${EVERY}\n\n${PACING}`
  expect(await spawn($, seen, 'lane')).toBe(both)
  expect(await spawn($, seen, 'worker-medium')).toBe(both)
  expect(await spawn($, seen, 'lane-extra')).not.toContain(PACING)
})

test('pacing_types decides which types get the pacing block', { options: { pacing_types: '^scout$' } }, async ($, on) => {
  const seen = engineBottom(on, DEFAULT_FILES)
  expect(await spawn($, seen, 'scout')).toContain(PACING)
  expect(await spawn($, seen, 'lane')).not.toContain(PACING)
})

test('a block the prompt already starts with is not added again', async ($, on) => {
  const seen = engineBottom(on, DEFAULT_FILES)
  const both = `${BRIEF}\n\nLines every dispatch includes:\n\n${EVERY}\n\n${PACING}`
  expect(await spawn($, seen, 'lane', both)).toBe(both)
  // Only the pacing block is carried: the other one is still added.
  expect(await spawn($, seen, 'lane', `${BRIEF}\n${PACING}`)).toBe(`${BRIEF}\n${PACING}\n\nLines every dispatch includes:\n\n${EVERY}`)
})

test('a block the agent file already carries is not added', async ($, on) => {
  const seen = engineBottom(on, { ...DEFAULT_FILES, [`${CONFIG}/agents/lane.md`]: `---\nname: lane\n---\n\n${EVERY}\n\n${PACING}\n` })
  expect(await spawn($, seen, 'lane')).toBe(BRIEF)
  expect(await spawn($, seen, 'code-reviewer')).toContain(EVERY)
})

test('agents_dir and lines_file point elsewhere', { options: { agents_dir: 'D:/Agents', lines_file: 'D:/mine.md' } }, async ($, on) => {
  const seen = engineBottom(on, { 'D:/mine.md': '## Mine\nUse the repo scripts.', 'D:/Agents/lane.md': 'Use the repo scripts.' })
  expect(await spawn($, seen, 'lane')).toBe(BRIEF)
  expect(await spawn($, seen, 'worker-high')).toBe(`${BRIEF}\n\nLines every dispatch includes:\n\nUse the repo scripts.`)
})

test('without CLAUDE_CONFIG_DIR the lines file is under the home folder', async ($, on) => {
  const seen = engineBottom(on, { 'C:/Home/.claude/DISPATCH-LINES.md': LINES }, { HOME: 'C:/Home' })
  expect(await spawn($, seen, 'code-reviewer')).toContain(EVERY)
})

test('the default skip types are left alone', async ($, on) => {
  const seen = engineBottom(on, DEFAULT_FILES)
  for (const type of ['fork', 'claude-code-guide', 'web-fetch', 'statusline-setup']) {
    expect(await spawn($, seen, type)).toBe(BRIEF)
  }
})

test('skip_types names the types to skip', { options: { skip_types: 'scout, Probe' } }, async ($, on) => {
  const seen = engineBottom(on, DEFAULT_FILES)
  expect(await spawn($, seen, 'probe')).toBe(BRIEF)
  expect(await spawn($, seen, 'scout')).toBe(BRIEF)
  expect(await spawn($, seen, 'fork')).toContain(EVERY)
})

test('a missing lines file spawns the agent unchanged', async ($, on) => {
  const seen = engineBottom(on, {})
  expect(await spawn($, seen, 'lane')).toBe(BRIEF)
})

test('a lines file with one heading has no pacing block', async ($, on) => {
  const seen = engineBottom(on, { [`${CONFIG}/DISPATCH-LINES.md`]: `# Lines
${EVERY}
` })
  expect(await spawn($, seen, 'lane')).toBe(`${BRIEF}

Lines every dispatch includes:

${EVERY}`)
})

test('a lines file with no heading adds nothing', async ($, on) => {
  const seen = engineBottom(on, { [`${CONFIG}/DISPATCH-LINES.md`]: EVERY })
  expect(await spawn($, seen, 'lane')).toBe(BRIEF)
})

test('a pacing_types that is not a valid pattern spawns the agent unchanged', { options: { pacing_types: '([' } }, async ($, on) => {
  const seen = engineBottom(on, DEFAULT_FILES)
  expect(await spawn($, seen, 'lane')).toBe(BRIEF)
  expect(await spawn($, seen, 'code-reviewer')).toBe(BRIEF)
})

// The lines file quotes each bullet, an agent file holds the same rule bare.
const QUOTED = '- "Never paste full test output. Grep for the failures".\n- "Read files by offset and limit."'
const QUOTED_LINES = `# Every dispatch\n\n${QUOTED}\n`
const BARE_RULE = '- Never paste full test output. Grep for the failures. A test log saved to a file is still test output.'

test('a quoted bullet the agent file holds unquoted is not added', async ($, on) => {
  const seen = engineBottom(on, { [`${CONFIG}/DISPATCH-LINES.md`]: QUOTED_LINES, [`${CONFIG}/agents/lane.md`]: `---\nname: lane\n---\n\n${BARE_RULE}\n` })
  expect(await spawn($, seen, 'lane')).toBe(BRIEF)
})

test('a quoted bullet that neither the agent file nor the prompt holds is added once', async ($, on) => {
  const seen = engineBottom(on, { [`${CONFIG}/DISPATCH-LINES.md`]: QUOTED_LINES, [`${CONFIG}/agents/lane.md`]: '---\nname: lane\n---\n\nUse the repo scripts.\n' })
  const out = await spawn($, seen, 'lane')
  expect(out).toBe(`${BRIEF}\n\nLines every dispatch includes:\n\n${QUOTED}`)
  expect(out.split('Never paste full test output').length - 1).toBe(1)
})

test('a prompt that already holds the quoted lines gets nothing added', async ($, on) => {
  const seen = engineBottom(on, { [`${CONFIG}/DISPATCH-LINES.md`]: QUOTED_LINES })
  const prompt = `${BRIEF}\n\n${QUOTED}`
  expect(await spawn($, seen, 'lane', prompt)).toBe(prompt)
})

// A second profile folder (CLAUDE_CONFIG_DIR) usually has no files of its own: the ones under ~/.claude are used.
const PROFILE = { CLAUDE_CONFIG_DIR: 'C:/Work', HOME: 'C:/Home' }

test('a profile folder without its own lines file uses the one under the home folder', async ($, on) => {
  const seen = engineBottom(on, { 'C:/Home/.claude/DISPATCH-LINES.md': LINES }, PROFILE)
  expect(await spawn($, seen, 'code-reviewer')).toBe(`${BRIEF}\n\nLines every dispatch includes:\n\n${EVERY}`)
})

test('a profile folder with its own lines file does not read the home one', async ($, on) => {
  const seen = engineBottom(on, { 'C:/Work/DISPATCH-LINES.md': '# Mine\n\nUse the repo scripts.\n', 'C:/Home/.claude/DISPATCH-LINES.md': LINES }, PROFILE)
  expect(await spawn($, seen, 'code-reviewer')).toBe(`${BRIEF}\n\nLines every dispatch includes:\n\nUse the repo scripts.`)
})

test('a lines_file that is missing is not replaced by the home one', { options: { lines_file: 'D:/missing.md' } }, async ($, on) => {
  const seen = engineBottom(on, { 'C:/Home/.claude/DISPATCH-LINES.md': LINES }, PROFILE)
  expect(await spawn($, seen, 'code-reviewer')).toBe(BRIEF)
})

test('a profile folder without its own agent file finds the one under the home folder', async ($, on) => {
  const seen = engineBottom(on, { 'C:/Home/.claude/DISPATCH-LINES.md': LINES, 'C:/Home/.claude/agents/lane.md': `---\nname: lane\n---\n\n${EVERY}\n\n${PACING}\n` }, PROFILE)
  expect(await spawn($, seen, 'lane')).toBe(BRIEF)
  expect(await spawn($, seen, 'code-reviewer')).toContain(EVERY)
})

test('an agents_dir that lacks the file is not replaced by the home one', { options: { agents_dir: 'D:/Agents' } }, async ($, on) => {
  const seen = engineBottom(on, { 'C:/Home/.claude/DISPATCH-LINES.md': LINES, 'C:/Home/.claude/agents/lane.md': EVERY }, PROFILE)
  expect(await spawn($, seen, 'lane')).toContain(EVERY)
})

// A plugin agent's type is <plugin>:<agent>; its file sits in the plugin's install folder, which Claude Code's registry names (#110).
const REGISTRY = `${CONFIG}/plugins/installed_plugins.json`
const registryOf = (plugins: Record<string, { installPath: string }[]>) => JSON.stringify({ version: 2, plugins })
const LANE_FILE = `---\nname: lane\n---\n\n${EVERY}\n\n${PACING}\n`

test('a plugin agent whose file already carries the lines gets nothing added', async ($, on) => {
  const seen = engineBottom(on, {
    ...DEFAULT_FILES,
    [REGISTRY]: registryOf({ 'subagent-lane@market': [{ installPath: 'C:\\Plug\\subagent-lane\\1.0.0' }] }),
    'C:/Plug/subagent-lane/1.0.0/agents/lane.md': LANE_FILE
  })
  expect(await spawn($, seen, 'subagent-lane:lane')).toBe(BRIEF)
})

test('a plugin agent whose file lacks the lines gets them added', async ($, on) => {
  const seen = engineBottom(on, {
    ...DEFAULT_FILES,
    [REGISTRY]: registryOf({ 'subagent-lane@market': [{ installPath: 'C:/Plug/subagent-lane/1.0.0' }] }),
    'C:/Plug/subagent-lane/1.0.0/agents/lane.md': '---\nname: lane\n---\n\nUse the repo scripts.\n'
  })
  expect(await spawn($, seen, 'subagent-lane:lane')).toBe(`${BRIEF}\n\nLines every dispatch includes:\n\n${EVERY}\n\n${PACING}`)
})

test('a plugin agent is found in any install of the plugin', async ($, on) => {
  const seen = engineBottom(on, {
    ...DEFAULT_FILES,
    [REGISTRY]: registryOf({
      'subagent-lane@a': [{ installPath: 'C:/Plug/a/0.9.0' }],
      'other@a': [{ installPath: 'C:/Plug/other/1.0.0' }],
      'subagent-lane@b': [{ installPath: 'C:/Plug/b/1.0.0' }, { installPath: 'C:/Plug/b/1.1.0' }]
    }),
    'C:/Plug/a/0.9.0/agents/lane.md': 'Old copy with none of the lines.',
    'C:/Plug/b/1.1.0/agents/lane.md': LANE_FILE,
    'C:/Plug/other/1.0.0/agents/lane.md': 'Another plugin.'
  })
  expect(await spawn($, seen, 'subagent-lane:lane')).toBe(BRIEF)
})

test('a plugin agent whose bare name is a pacing type gets the pacing block', async ($, on) => {
  const seen = engineBottom(on, DEFAULT_FILES)
  expect(await spawn($, seen, 'subagent-lane:lane')).toBe(BOTH)
  expect(await spawn($, seen, 'subagent-lane:worker-high')).toContain(PACING)
  expect(await spawn($, seen, 'review-agents:code-reviewer')).not.toContain(PACING)
})

const BOTH = `${BRIEF}\n\nLines every dispatch includes:\n\n${EVERY}\n\n${PACING}`

test('a missing plugin registry leaves the lines added as before', async ($, on) => {
  const seen = engineBottom(on, DEFAULT_FILES)
  expect(await spawn($, seen, 'subagent-lane:lane')).toBe(BOTH)
})

test('a malformed plugin registry leaves the lines added as before', async ($, on) => {
  const seen = engineBottom(on, { ...DEFAULT_FILES, [REGISTRY]: '{ not json' })
  expect(await spawn($, seen, 'subagent-lane:lane')).toBe(BOTH)
})

test('a plugin registry of the wrong shape leaves the lines added as before', async ($, on) => {
  const seen = engineBottom(on, { ...DEFAULT_FILES, [REGISTRY]: '{"plugins":{"subagent-lane@market":"C:/Plug"}}' })
  expect(await spawn($, seen, 'subagent-lane:lane')).toBe(BOTH)
})

test('a profile folder without its own plugin registry uses the one under the home folder', async ($, on) => {
  const seen = engineBottom(on, {
    'C:/Home/.claude/DISPATCH-LINES.md': LINES,
    'C:/Home/.claude/plugins/installed_plugins.json': registryOf({ 'subagent-lane@market': [{ installPath: 'C:/Plug/subagent-lane/1.0.0' }] }),
    'C:/Plug/subagent-lane/1.0.0/agents/lane.md': LANE_FILE
  }, PROFILE)
  expect(await spawn($, seen, 'subagent-lane:lane')).toBe(BRIEF)
})
