import { expect, test } from 'claude-code/testing'

const FOOTER = { plugin: 'model-effort', surface: 'terminal', component: 'SessionMode', props: { modes: ['focus'] } } as const
const SETTINGS = { effortLevel: 'xhigh', modelSettings: { 'claude-opus-5-6': { effortLevel: 'high' } } }

const engine = (on: any, model: { value: string }) => {
  on('session.model', () => ({ value: model.value }))
  on('settings.read', () => ({ value: SETTINGS }))
  on('turn.step', async function* (_: any, e: any) { return { turnId: e.turnId, index: e.index, answer: '', toolUses: [], stopReason: 'end_turn', usage: null } as any })
  on('command.run', (_: any, e: any) => ({ text: e.command === 'effort' && e.args ? `Set effort level to ${e.args}` : undefined }))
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
