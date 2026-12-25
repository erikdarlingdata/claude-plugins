import type { On } from 'claude-code'
import type { Engine } from 'claude-code/testing'
import { expect, mock, test } from 'claude-code/testing'

const MIN = 60000

// The engine's side: every tool answers "ok"; a spawn starts `id`; a step reports `context` tokens.
const engine = (on: On, id: string, context = 1000) => {
  on('tool.call', async () => ({ result: 'ok', text: 'ok' }) as never)
  on('agent.spawn', async () => ({ model: 'claude-sonnet-5-5', agentId: id }))
  on('turn.complete', async (_$, e) => ({ text: e.answer }))
  on('turn.step', async function* (_$, e) {
    return { turnId: e.turnId, index: e.index, answer: '', toolUses: [], stopReason: 'tool_use',
      usage: { model: 'claude-sonnet-5-5', input_tokens: 0, output_tokens: 0, cache_read_input_tokens: context, cache_creation_input_tokens: 0 } }
  })
}
const call = (agentId: string | undefined, input: Record<string, unknown>) =>
  ({ tool_use_id: 'u', ...(agentId ? { agentId } : {}), ...input }) as never

test('a subagent is warned at 45 minutes and limited to git, gh and note writes at 60', async ($, on) => {
  const clock = mock.clock(on, { now: 0 })
  engine(on, 'a1')
  await $.agent.spawn({ prompt: 'x', description: 'x', subagentType: 'Explore' })

  await clock.advance(44 * MIN)
  expect((await $.tool.call(call('a1', { tool: 'Bash', command: 'ls' }))).context?.[0]).toMatch(/44 of 60 minutes used/)

  await clock.advance(1 * MIN)
  const warned = await $.tool.call(call('a1', { tool: 'Bash', command: 'ls' }))
  expect(warned.context).toHaveLength(1)
  expect(warned.context?.[0]).toMatch(/45 minutes in\. At 60 minutes only git, gh/)
  expect((await $.tool.call(call('a1', { tool: 'Bash', command: 'ls' }))).context ?? []).toEqual([])

  await clock.advance(15 * MIN)
  expect((await $.tool.call(call('a1', { tool: 'Bash', command: 'ls' }))).deny).toMatch(/60 minutes, at or past the 60-minute limit/)
  expect((await $.tool.call(call('a1', { tool: 'Read', file_path: 'C:/x.cs' }))).deny).toBeDefined()
  expect((await $.tool.call(call('a1', { tool: 'Write', file_path: 'C:/x.cs', content: '' }))).deny).toBeDefined()
  expect((await $.tool.call(call('a1', { tool: 'Bash', command: '  git push origin fix' }))).deny).toBeUndefined()
  expect((await $.tool.call(call('a1', { tool: 'PowerShell', command: 'gh pr view 1' }))).deny).toBeUndefined()
  expect((await $.tool.call(call('a1', { tool: 'Write', file_path: 'C:/notes/HANDOFF.MD', content: '' }))).deny).toBeUndefined()
  expect((await $.tool.call(call('a1', { tool: 'Bash', command: 'github-cli x' }))).deny).toBeDefined()
})

test('the main loop and a finished subagent are never limited', async ($, on) => {
  const clock = mock.clock(on, { now: 0 })
  engine(on, 'a2')
  await $.agent.spawn({ prompt: 'x', description: 'x', subagentType: 'general-purpose' })
  await clock.advance(90 * MIN)
  expect((await $.tool.call(call(undefined, { tool: 'Bash', command: 'ls' }))).deny).toBeUndefined()
  await $.turn.complete({ turnId: 't', answer: '', durationMs: 1, isAborted: false, reason: 'answer', text: '', agentId: 'a2' })
  expect((await $.tool.call(call('a2', { tool: 'Bash', command: 'ls' }))).deny).toBeUndefined()
})

const step = async ($: Engine, agentId: string) => {
  const s = $.turn.step({ turnId: 't', index: 0, model: 'x', effort: 'high', messageCount: 1, agentId })
  for await (const _ of s) { /* drain */ }
  await s.result
}

test('a code-changing agent past 100k with no edit is nudged once', async ($, on) => {
  mock.clock(on, { now: 0 })
  engine(on, 'a3', 120000)
  await $.agent.spawn({ prompt: 'x', description: 'x', subagentType: 'general-purpose' })
  await step($, 'a3')
  const nudged = await $.tool.call(call('a3', { tool: 'Grep', pattern: 'x' }))
  expect(nudged.context?.[0]).toMatch(/about 120k tokens of context and no file edited yet/)
  expect(nudged.context?.[0]).toMatch(/If it is read-only, such as a review, carry on/)
  expect((await $.tool.call(call('a3', { tool: 'Grep', pattern: 'x' }))).context ?? []).toEqual([])
})

test('the nudge skips an agent that edited and every other agent type', async ($, on) => {
  mock.clock(on, { now: 0 })
  let n = 0
  on('tool.call', async () => ({ result: 'ok', text: 'ok' }) as never)
  on('agent.spawn', async () => ({ model: 'claude-sonnet-5-5', agentId: `b${++n}` }))
  on('turn.step', async function* (_$, e) {
    return { turnId: e.turnId, index: e.index, answer: '', toolUses: [], stopReason: 'tool_use',
      usage: { model: 'claude-sonnet-5-5', input_tokens: 0, output_tokens: 0, cache_read_input_tokens: 150000, cache_creation_input_tokens: 0 } }
  })
  await $.agent.spawn({ prompt: 'x', description: 'x', subagentType: 'general-purpose' })
  await $.agent.spawn({ prompt: 'x', description: 'x', subagentType: 'Explore' })
  await $.tool.call(call('b1', { tool: 'Edit', file_path: 'C:/x.cs', old_string: 'a', new_string: 'b' }))
  await step($, 'b1')
  await step($, 'b2')
  expect((await $.tool.call(call('b1', { tool: 'Grep', pattern: 'x' }))).context ?? []).toEqual([])
  expect((await $.tool.call(call('b2', { tool: 'Grep', pattern: 'x' }))).context ?? []).toEqual([])
})

test('calls that run at the same time send one nudge, one report and one warning', async ($, on) => {
  const clock = mock.clock(on, { now: 0 })
  engine(on, 'p1', 120000)
  await $.agent.spawn({ prompt: 'x', description: 'x', subagentType: 'general-purpose' })
  await step($, 'p1')
  const notes = async () =>
    (await Promise.all([1, 2, 3, 4].map(() => $.tool.call(call('p1', { tool: 'Grep', pattern: 'x' }))))).flatMap(r => r.context ?? [])
  expect(await notes()).toHaveLength(1)
  await clock.advance(16 * MIN)
  expect(await notes()).toHaveLength(1)
  await clock.advance(30 * MIN)
  expect(await notes()).toHaveLength(1)
})

test('a resumed subagent that edited before is not nudged', async ($, on) => {
  mock.clock(on, { now: 0 })
  engine(on, 'p2', 150000)
  await $.agent.spawn({ prompt: 'x', description: 'x', subagentType: 'general-purpose' })
  await $.tool.call(call('p2', { tool: 'Edit', file_path: 'C:/x.cs', old_string: 'a', new_string: 'b' }))
  await $.turn.complete({ turnId: 't', answer: '', durationMs: 1, isAborted: false, reason: 'answer', text: '', agentId: 'p2' })
  await $.agent.spawn({ prompt: 'x', description: 'x', subagentType: 'general-purpose' })
  await step($, 'p2')
  expect((await $.tool.call(call('p2', { tool: 'Grep', pattern: 'x' }))).context ?? []).toEqual([])
})

for (const [command, isEdit] of [
  ["sed -i '' 's/a/b/' x.cs", true],
  ["perl -pi -e 's/a/b/' x.cs", true],
  ["python3 -c \"open('x.cs','wb').write(b'')\"", true],
  ['git -C /w -c user.name="A B" commit -m x', true],
  ['git log --oneline -5', false],
  ["sed -n '1,40p' x.cs", false],
] as const) {
  test(`${command} ${isEdit ? 'counts' : 'does not count'} as an edit`, async ($, on) => {
    mock.clock(on, { now: 0 })
    engine(on, 'p3', 150000)
    await $.agent.spawn({ prompt: 'x', description: 'x', subagentType: 'general-purpose' })
    await $.tool.call(call('p3', { tool: 'Bash', command }))
    await step($, 'p3')
    expect((await $.tool.call(call('p3', { tool: 'Grep', pattern: 'x' }))).context ?? []).toHaveLength(isEdit ? 0 : 1)
  })
}

const ls = (agentId: string) => call(agentId, { tool: 'Bash', command: 'ls' })

test('a subagent is told its time and context every 15 minutes before the warning', async ($, on) => {
  const clock = mock.clock(on, { now: 0 })
  engine(on, 'r1', 42000)
  await $.agent.spawn({ prompt: 'x', description: 'x', subagentType: 'Explore' })
  await step($, 'r1')

  await clock.advance(14 * MIN)
  expect((await $.tool.call(ls('r1'))).context ?? []).toEqual([])

  await clock.advance(2 * MIN)
  const first = await $.tool.call(ls('r1'))
  expect(first.context).toHaveLength(1)
  expect(first.context?.[0]).toBe('subagent-wall: 16 of 60 minutes used, about 42k tokens of context.')
  expect((await $.tool.call(ls('r1'))).context ?? []).toEqual([])

  await clock.advance(15 * MIN)
  const second = await $.tool.call(ls('r1'))
  expect(second.context).toHaveLength(1)
  expect(second.context?.[0]).toMatch(/31 of 60 minutes used/)

  await clock.advance(15 * MIN)
  const warned = await $.tool.call(ls('r1'))
  expect(warned.context).toHaveLength(1)
  expect(warned.context?.[0]).toMatch(/46 minutes in\. At 60 minutes only git, gh/)
})

test('reportEveryMinutes 0 turns the report off', { options: { reportEveryMinutes: 0 } }, async ($, on) => {
  const clock = mock.clock(on, { now: 0 })
  engine(on, 'r2')
  await $.agent.spawn({ prompt: 'x', description: 'x', subagentType: 'Explore' })
  await clock.advance(31 * MIN)
  expect((await $.tool.call(ls('r2'))).context ?? []).toEqual([])
})

test('reportEveryMinutes moves the interval', { options: { reportEveryMinutes: 5 } }, async ($, on) => {
  const clock = mock.clock(on, { now: 0 })
  engine(on, 'r3')
  await $.agent.spawn({ prompt: 'x', description: 'x', subagentType: 'Explore' })
  await clock.advance(5 * MIN)
  expect((await $.tool.call(ls('r3'))).context?.[0]).toMatch(/5 of 60 minutes used/)
})

test('the report names no limit when the limit is off', { options: { limitMinutes: 0 } }, async ($, on) => {
  const clock = mock.clock(on, { now: 0 })
  engine(on, 'r4')
  await $.agent.spawn({ prompt: 'x', description: 'x', subagentType: 'Explore' })
  await clock.advance(16 * MIN)
  expect((await $.tool.call(ls('r4'))).context?.[0]).toBe('subagent-wall: 16 minutes used, about 0k tokens of context.')
})

test('an agent stored by an older version, without lastReportSlot, still reports', async ($, on) => {
  const clock = mock.clock(on, { now: 0 })
  engine(on, 'r5')
  // The first read of the stored agents after the spawn comes back as the older version wrote it.
  let older = false
  on('state.get', async (_$, e, next) => {
    const got = await next(e) as unknown as { value?: { value?: Record<string, Record<string, unknown>> } }
    const ref = e as unknown as { plugin: string; key: string }
    if (older && ref.plugin === 'subagent-wall' && ref.key === 'agents' && got.value?.value) {
      older = false
      for (const t of Object.values(got.value.value)) delete t.lastReportSlot
    }
    return got as never
  })
  await $.agent.spawn({ prompt: 'x', description: 'x', subagentType: 'Explore' })
  await clock.advance(16 * MIN)
  older = true
  expect((await $.tool.call(ls('r5'))).context?.[0]).toMatch(/16 of 60 minutes used/)
  expect(older).toBe(false)
  expect((await $.tool.call(ls('r5'))).context ?? []).toEqual([])
})

test('a zsh expansion flag is refused at once in a subagent, and only there', async ($, on) => {
  engine(on, 'z1')
  const deny = async (command: string, id: string | undefined = 'z1') =>
    (await $.tool.call(call(id, { tool: 'Bash', command }))).deny
  for (const command of [
    'F=$(git ls-files); for f in ${(f)F}; do cat $f; done',
    'P=(${(f)"$(git diff --name-only dev)"})',
    'files=("${(@f)$(git diff --name-only)}")',
    'for f in ${(u)=F}; do echo $f; done',
    'echo ${#${(j: :)args}}',
    "cat <<'E' > a.txt\nx\nE\necho ${(z)H}",
  ]) expect(await deny(command)).toMatch(/zsh expansion flag/)

  for (const command of [
    'for f in $F; do echo ${f%.cs} ${#F} ${F:-x} $(date); done',
    "cat <<'E' > run.zsh\nfor f in ${(f)F}; do echo $f; done\nE",
    'node -e \'console.log(`${(from||"").slice(5)}`, `${(a + b).toFixed()}`, `${(x)}`)\'',
    "python3 -c 'print(f\"${(c+o)*p/1e6:.0f}\")'",
    'git grep "ANY(${(scopedToServer ? 1 : 2)}"',
  ]) expect(await deny(command)).toBeUndefined()

  expect((await $.tool.call(call(undefined, { tool: 'Bash', command: 'echo ${(f)F}' }))).deny).toBeUndefined()
})
