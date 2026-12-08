import type { On, UiNotifyResult } from 'claude-code'
import { expect, test } from 'claude-code/testing'

const NO_CHANNEL: UiNotifyResult = { isSent: false, reason: 'no-channel' } as UiNotifyResult

// The engine's side: the tab's focus, recorded notifications and toasts.
// `answer` is what each notification comes back with; Windows Terminal has no channel.
// A test cannot raise a change of the engine's focus value, so the tab coming
// back is played by a typed prompt, which runs the same clear.
const engine = (on: On, answer: UiNotifyResult = NO_CHANNEL) => {
  const tab = { focus: 'focused' as string }
  const sent: string[] = []
  const toasts: string[] = []
  on('state.get', async (_$, e, next) => {
    const ref = e as unknown as { plugin: string; key: string }
    if (ref.plugin === 'engine' && ref.key === 'focus') return { value: { value: tab.focus, version: 1 } } as never
    return next(e)
  })
  on('ui.notify', async (_$, e) => { sent.push(e.text); return { value: answer } as never })
  on('ui.toast', async (_$, e) => { toasts.push(e.text); return { value: undefined } as never })
  on('turn.complete', async (_$, e) => ({ text: e.answer }) as never)
  on('prompt.submit', async (_$, e) => ({ text: e.text }) as never)
  return { tab, sent, toasts }
}

const turnEnd = (extra: Record<string, unknown> = {}) =>
  ({ turnId: 't', answer: '', durationMs: 1, isAborted: false, reason: 'answer', text: '', ...extra }) as never
const typed = { text: 'next question' } as never

test('a turn that ends on another tab sets the ring with the bell, and coming back clears it once', async ($, on) => {
  const { tab, sent } = engine(on)
  tab.focus = 'blurred'
  await $.turn.complete(turnEnd())
  expect(sent).toEqual(['tab-unread:set:bell'])

  tab.focus = 'focused'
  await $.prompt.submit(typed)
  await $.prompt.submit(typed)
  expect(sent).toEqual(['tab-unread:set:bell', 'tab-unread:clear'])
})

test('a turn that ends on the focused tab sets nothing', async ($, on) => {
  const { sent } = engine(on)
  await $.turn.complete(turnEnd())
  await $.prompt.submit(typed)
  expect(sent).toEqual([])
})

test('a subagent turn and an aborted turn set nothing', async ($, on) => {
  const { tab, sent } = engine(on)
  tab.focus = 'blurred'
  await $.turn.complete(turnEnd({ agentId: 'a1' }))
  await $.turn.complete(turnEnd({ isAborted: true }))
  expect(sent).toEqual([])
})

test('bell false sets the ring without the bell', { options: { bell: false } }, async ($, on) => {
  const { tab, sent } = engine(on)
  tab.focus = 'blurred'
  await $.turn.complete(turnEnd())
  expect(sent).toEqual(['tab-unread:set:quiet'])
})

test('a typed prompt clears the ring; a prompt nobody typed, or one on another tab, does not', async ($, on) => {
  const { tab, sent } = engine(on)
  tab.focus = 'blurred'
  await $.turn.complete(turnEnd())
  await $.prompt.submit({ text: 'task finished' } as never)
  tab.focus = 'unknown'
  await $.prompt.submit({ text: 'task finished', isMeta: true } as never)
  expect(sent).toEqual(['tab-unread:set:bell'])

  await $.prompt.submit({ text: 'thanks' } as never)
  expect(sent).toEqual(['tab-unread:set:bell', 'tab-unread:clear'])
})

test('a channel that shows the markers turns the plugin off after one more clear', async ($, on) => {
  const { tab, sent, toasts } = engine(on, { isSent: true, channel: 'ghostty' } as UiNotifyResult)
  tab.focus = 'blurred'
  await $.turn.complete(turnEnd())
  expect(toasts.length).toBe(1)
  expect(toasts[0]).toMatch(/off for this session.*ghostty/)

  tab.focus = 'focused'
  await $.prompt.submit(typed)
  tab.focus = 'blurred'
  await $.turn.complete(turnEnd())
  tab.focus = 'focused'
  await $.prompt.submit(typed)
  expect(sent).toEqual(['tab-unread:set:bell', 'tab-unread:clear'])
})

test('a channel that only rings the bell keeps the plugin on', async ($, on) => {
  const { tab, sent, toasts } = engine(on, { isSent: true, channel: 'terminal_bell' } as UiNotifyResult)
  tab.focus = 'blurred'
  await $.turn.complete(turnEnd())
  tab.focus = 'focused'
  await $.prompt.submit(typed)
  tab.focus = 'blurred'
  await $.turn.complete(turnEnd())
  expect(toasts).toEqual([])
  expect(sent).toEqual(['tab-unread:set:bell', 'tab-unread:clear', 'tab-unread:set:bell'])
})
