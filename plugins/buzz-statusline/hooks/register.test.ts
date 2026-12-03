import { expect, test } from 'claude-code/testing'
import type { Engine } from 'claude-code/testing'

import { describe, levelOf, posted } from './register'

const START = { cwd: '/work/demo', surface: 'terminal', isInteractive: true, source: 'startup' } as const

// Mounts the terminal's status line: each colored part and each dim part.
async function readLine($: Engine) {
  const ui = await $.ui.mount({
    plugin: 'buzz-statusline',
    component: 'StatusLine',
    surface: 'terminal',
    props: { text: null, isManaged: false, isWorking: false, maxRows: 5, columns: 160 } as never,
  })
  const texts = await ui.findAll({ type: 'Text' })
  await ui.unmount()
  return {
    colored: texts.filter((t) => typeof t.props.color === 'string').map((t) => [t.text, t.props.color]),
    dim: texts.filter((t) => t.props.dimColor === true).map((t) => t.text),
  }
}

test('a readable channel shows the repo and its open threads', () => {
  expect(describe(0, '{"repo_id":"demo-repo","open":[]}', '')).toBe('Buzz ✓ demo-repo · nichts offen')
  expect(describe(0, '{"repo_id":"demo-repo","open":[{}]}', '')).toBe('Buzz ✓ demo-repo · 1 Thread offen')
  expect(describe(0, '{"repo_id":"demo-repo","open":[{},{},{}]}', '')).toBe('Buzz ✓ demo-repo · 3 Threads offen')
})

test('each known failure names what to do', () => {
  expect(describe(1, '', 'No Buzz project channel registered for /tmp')).toBe('Buzz: kein Projektkanal für diesen Ordner')
  expect(describe(1, '', "No Buzz agent config at /x/config.json. Run '/buzz-comms:buzz-setup' first.")).toBe(
    'Buzz ✗ nicht eingerichtet, /buzz-comms:buzz-setup',
  )
  expect(describe(1, '', 'buzz: relay_membership_required')).toBe('Buzz ✗ Relay: keine Mitgliedschaft')
})

test('an unknown failure shows its first line, cut short', () => {
  expect(describe(1, '', 'connection refused\nmore detail')).toBe('Buzz ✗ connection refused')
  expect(describe(3, '', '')).toBe('Buzz ✗ Exit 3')
  expect(describe(1, '', 'x'.repeat(100))).toBe(`Buzz ✗ ${'x'.repeat(69)}…`)
  expect(describe(0, 'not json', '')).toBe('Buzz ✗ Antwort des Helpers nicht lesbar')
})

test('a receipt decides the post line, not the exit code', () => {
  expect(posted('result', false, '{"accepted":true,"event_id":"e1"}')).toBe('result ✓ gepostet')
  expect(posted('result', false, '{"accepted":true,"duplicate":true}')).toBe('result ✗ Update-ID schon benutzt, nichts gepostet')
  expect(posted('blocked', false, '')).toBe('blocked ? ohne Bestätigung des Relays')
  expect(posted('progress', true, '{"accepted":true}')).toBe('progress ✗ nicht gepostet')
})

test('each part is green when it worked, red when it failed, yellow unconfirmed, dim otherwise', () => {
  expect(levelOf('Buzz ✓ demo-repo · 1 Thread offen')).toBe('ok')
  expect(levelOf('result ✓ gepostet')).toBe('ok')
  expect(levelOf('Buzz ✗ Relay: keine Mitgliedschaft')).toBe('error')
  expect(levelOf('result ✗ Update-ID schon benutzt, nichts gepostet')).toBe('error')
  expect(levelOf('blocked ? ohne Bestätigung des Relays')).toBe('warning')
  expect(levelOf('Buzz: prüft …')).toBe('info')
  expect(levelOf('Buzz: kein Projektkanal für diesen Ordner')).toBe('info')
})

// Windows sessions usually have no HOME; the helper sits under USERPROFILE and
// runs through python, because Windows executes no extensionless file.
const LINUX = { platform: 'linux', env: { HOME: '/home/demo' } as Record<string, string> }
const WINDOWS = { platform: 'windows', env: { USERPROFILE: 'C:\\Users\\demo' } as Record<string, string> }

for (const [name, configured, host, expected] of [
  ['the configured helper, tilde expanded', '~/tools/project-buzz', LINUX, ['/home/demo/tools/project-buzz']],
  ['the installed helper by default', '', LINUX, ['/home/demo/.config/buzz-agent/bin/project-buzz']],
  ['python and USERPROFILE on Windows', '', WINDOWS, ['python', 'C:\\Users\\demo/.config/buzz-agent/bin/project-buzz']],
] as const) {
  test(`session start reads the channel through ${name}`, { options: { helper: configured } }, async ($, on) => {
    const statusCalls: Array<string | undefined> = []
    const calls: Array<readonly string[]> = []
    let opened = false
    let drawn = () => {}
    const read = new Promise<void>(resolve => (drawn = resolve))
    on('ui.status', (_, e) => {
      statusCalls.push(e.text)
      return { value: undefined }
    })
    on('ui.invalidate', () => {
      if (opened) drawn()
      return { value: undefined }
    })
    on('env.get', (_, e) => ({ value: host.env[e.name] }))
    on('session.info', () => ({ value: { platform: host.platform } as never }))
    on('session.start', (_, e) => ({ cwd: e.cwd }))
    on('clock.every', () => ({ value: undefined }))
    on('process.run', (_, e) => {
      calls.push(e.argv)
      opened = true
      return { value: { exitCode: 0, stdout: '{"repo_id":"demo-repo","open":[{}]}', stderr: '', isStdoutTruncated: false, isStderrTruncated: false } }
    })

    await $.session.start(START)
    await read

    expect(calls).toEqual([[...expected, 'open']])
    // The only status call clears a notice an older version may have pinned.
    expect(statusCalls).toEqual([undefined])
    expect((await readLine($)).colored).toEqual([['Buzz ✓ demo-repo · 1 Thread offen', 'success']])
  })
}

test('the person\'s own status line stays above the Buzz line', async ($, on) => {
  on('ui.invalidate', () => ({ value: undefined }))
  const ui = await $.ui.mount({
    plugin: 'buzz-statusline',
    component: 'StatusLine',
    surface: 'terminal',
    props: { text: 'main · 42 %', isManaged: false, isWorking: false, maxRows: 5, columns: 160 } as never,
  })
  // The engine's drawing of `statusLine` output is an opaque node, kept first.
  const drawn = (await ui.drawn()) as unknown as { children: Array<{ type: string }> }
  await ui.unmount()
  expect(drawn.children.map((child) => child.type)).toEqual(['engine', 'Text'])
  const line = await readLine($)
  expect(line.dim).toContain('Buzz: prüft …')
  expect(line.colored).toEqual([])
})

test('a helper that cannot start is named in red', async ($, on) => {
  let opened = false
  let drawn = () => {}
  const read = new Promise<void>(resolve => (drawn = resolve))
  on('ui.status', () => ({ value: undefined }))
  on('ui.invalidate', () => {
    if (opened) drawn()
    return { value: undefined }
  })
  on('env.get', () => ({ value: '/home/demo' }))
  on('session.start', (_, e) => ({ cwd: e.cwd }))
  on('clock.every', () => ({ value: undefined }))
  on('process.run', () => {
    opened = true
    throw new Error('ENOENT')
  })

  await $.session.start(START)
  await read

  expect((await readLine($)).colored).toEqual([
    ['Buzz ✗ Helper nicht startbar oder zu langsam: /home/demo/.config/buzz-agent/bin/project-buzz', 'error'],
  ])
})

test('a publish adds its colored receipt, quoted mentions and other commands change nothing', async ($, on) => {
  let redraws = 0
  on('ui.invalidate', () => {
    redraws += 1
    return { value: undefined }
  })
  let stdout = '{"accepted":true}'
  let isError = false
  on('tool.call', () => (isError ? { result: { stdout: '', stderr: 'denied', interrupted: false }, isError: true } : { result: { stdout, stderr: '', interrupted: false } }))

  await $.tool.call({ tool: 'Bash', command: 'git status' })
  await $.tool.call({ tool: 'Bash', command: "git commit -m 'project-buzz result im Text'" })
  expect(redraws).toBe(0)

  await $.tool.call({ tool: 'Bash', command: "~/.config/buzz-agent/bin/project-buzz result claude id-1 root 'Fertig'" })
  expect((await readLine($)).colored).toEqual([['result ✓ gepostet', 'success']])

  stdout = '{"accepted":true,"duplicate":true}'
  await $.tool.call({ tool: 'Bash', command: "project-buzz correct claude id-2 'Neu' --supersedes abc" })
  expect((await readLine($)).colored).toEqual([['correct ✗ Update-ID schon benutzt, nichts gepostet', 'error']])

  isError = true
  await $.tool.call({ tool: 'Bash', command: "project-buzz start claude id-3 'Los'" })
  const line = await readLine($)
  expect(line.colored).toEqual([['start ✗ nicht gepostet', 'error']])
  expect(line.dim).toContain('Buzz: prüft …')
})
