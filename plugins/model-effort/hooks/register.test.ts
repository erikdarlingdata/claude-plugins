import { expect, test } from 'claude-code/testing'

const FOOTER = { plugin: 'model-effort', surface: 'terminal', component: 'SessionMode', props: { modes: ['focus'] } } as const
const SETTINGS = { effortLevel: 'xhigh', modelSettings: { 'claude-opus-5-6': { effortLevel: 'high' } } }

// The words /effort prints in Claude Code 2.1.354.
const effortText = (args: string) =>
  args === '' ? undefined
  : args === 'auto' ? 'Effort level set to auto (this session only)'
  : ['low', 'medium', 'high', 'xhigh', 'max'].includes(args) ? `Set effort level to ${args} (this session only): how it works`
  : `Unknown option: ${args}. Options: low, medium, high, xhigh, max, auto, ultracode [on|off]`

// `picked` is what a picker saves when it runs without arguments; without it the picker is closed.
const engine = (on: any, model: { value: string }, picked?: object) => {
  let settings: object = SETTINGS
  on('session.model', () => ({ value: model.value }))
  on('settings.read', () => ({ value: settings }))
  on('turn.step', async function* (_: any, e: any) { return { turnId: e.turnId, index: e.index, answer: '', toolUses: [], stopReason: 'end_turn', usage: null } as any })
  on('command.run', (_: any, e: any) => {
    if (e.args === '' && picked) settings = picked
    return { text: e.command === 'effort' ? effortText(e.args) : undefined }
  })
  on('ui.render', ($: any, e: any) => { const { Text } = $.ui.resolve(e); return h(Text, null, e.props.modes.join(' & ')) })
}
const label = async ($: any) => {
  const ui = await $.ui.mount(FOOTER)
  const text = (await ui.find({ type: 'Text' }))?.text
  await ui.unmount()
  return text
}
const step = async ($: any, over: object) => {
  for await (const _ of $.turn.step({ turnId: 't', index: 0, model: 'claude-opus-5-6', messageCount: 1, ...over })) { /* drain */ }
}

test('before a request it shows the saved level of the model', async ($, on) => {
  engine(on, { value: 'claude-opus-5-6[1m]' })
  expect(await label($)).toBe('focus & Opus 5.6 high')
})

test('a request shows what it ran on, and a subagent changes nothing', async ($, on) => {
  engine(on, { value: 'opus' })
  await step($, { effort: 'medium' })
  await step($, { effort: 'low', model: 'claude-haiku-5-5', agentId: 'a1' })
  expect(await label($)).toBe('focus & Opus 5.6 medium')
})

test('/effort shows at once, before the next request', async ($, on) => {
  engine(on, { value: 'claude-opus-5-6' })
  await step($, { effort: 'high' })
  await $.command.run({ command: 'effort', args: 'max' } as any)
  expect(await label($)).toBe('focus & Opus 5.6 max')
})

test('/effort with a mistyped level changes nothing, and auto shows as auto', async ($, on) => {
  engine(on, { value: 'claude-opus-5-6' })
  await step($, { effort: 'high' })
  await $.command.run({ command: 'effort', args: 'hgih' } as any)
  expect(await label($)).toBe('focus & Opus 5.6 high')
  await $.command.run({ command: 'effort', args: 'auto' } as any)
  expect(await label($)).toBe('focus & Opus 5.6 auto')
})

test('a picker closed without a choice keeps the level of the session', async ($, on) => {
  engine(on, { value: 'claude-opus-5-6' })
  await $.command.run({ command: 'effort', args: 'max' } as any)
  await $.command.run({ command: 'model', args: '' } as any)
  expect(await label($)).toBe('focus & Opus 5.6 max')
  await $.command.run({ command: 'effort', args: '' } as any)
  expect(await label($)).toBe('focus & Opus 5.6 max')
})

test('a level saved in a picker that prints nothing shows at once', async ($, on) => {
  engine(on, { value: 'claude-opus-5-6' }, { effortLevel: 'low' })
  await step($, { effort: 'high' })
  await $.command.run({ command: 'effort', args: '' } as any)
  expect(await label($)).toBe('focus & Opus 5.6 low')
})

test('an id with a dotted version keeps its minor version', async ($, on) => {
  engine(on, { value: 'anthropic/claude-opus-5.5' })
  expect(await label($)).toBe('focus & Opus 5.5 xhigh')
})

test('a model changed between requests replaces the last one', async ($, on) => {
  const model = { value: 'claude-opus-5-6' }
  engine(on, model)
  await step($, { effort: 'high' })
  model.value = 'claude-fable-5'
  expect(await label($)).toBe('focus & Fable 5 xhigh')
})

test('a model that takes no effort shows none', async ($, on) => {
  engine(on, { value: 'claude-haiku-4-5' })
  await step($, { model: 'claude-haiku-4-5-20251001' })
  expect(await label($)).toBe('focus & Haiku 4.5')
})
