import { expect, test } from 'claude-code/testing'

import {
  PANE_ID,
  PLUGIN_VERSION,
  formatStatusLine,
  helperArgv,
  helperPath,
  parseDoctorOutput,
  parseOpenOutput,
  parsePostReceipt,
} from './buzz-ui'

const START = {
  cwd: '/work/demo',
  surface: 'terminal',
  isInteractive: true,
  source: 'startup',
} as const

test('parseOpenOutput reads 0.36+ counts, states, and refs', () => {
  const snap = parseOpenOutput(
    0,
    JSON.stringify({
      repo_id: 'demo-repo',
      counts: { active: 1, stale: 1, blocked: 2 },
      open: [
        {
          root: 'r1',
          agent: 'claude.alex',
          update_id: 'u1',
          state: 'active',
          ref: 'mr:demo!4',
          snippet: '**Titel** Kurztext',
        },
        {
          root: 'r2',
          agent: 'claude.pat',
          update_id: 'u2',
          state: 'blocked',
          ref: null,
          snippet: 'Wartet auf Freigabe',
        },
      ],
    }),
    '',
  )
  expect(snap.ok).toBe(true)
  expect(snap.repoId).toBe('demo-repo')
  expect(snap.counts).toEqual({ active: 1, stale: 1, blocked: 2 })
  expect(snap.threads[0]?.ref).toBe('mr:demo!4')
  expect(snap.threads[1]?.state).toBe('blocked')
})

test('parseDoctorOutput extracts helper version, agent, and relay state', () => {
  const ok = parseDoctorOutput(
    0,
    JSON.stringify({
      ok: true,
      checks: [
        ['helper_version', 'ok', PLUGIN_VERSION],
        ['agent_name', 'ok', 'claude.alex'],
        ['relay', 'ok', '8 member channels'],
      ],
    }),
    '',
  )
  expect(ok.ok).toBe(true)
  expect(ok.helperVersion).toBe(PLUGIN_VERSION)
  expect(ok.agentName).toBe('claude.alex')
  expect(ok.relayOk).toBe(true)

  const missing = parseDoctorOutput(1, '', 'No Buzz agent config at /x/config.json')
  expect(missing.ok).toBe(false)
  expect(missing.error).toContain('/buzz-comms:buzz-setup')
})

test('formatStatusLine surfaces channel counts, helper drift, and post receipt', () => {
  const healthy = formatStatusLine({
    pluginVersion: PLUGIN_VERSION,
    helperPath: '/h/project-buzz',
    refreshing: false,
    checkedAt: '09:45',
    doctor: {
      ok: true,
      helperVersion: PLUGIN_VERSION,
      agentName: 'claude.alex',
      relayDetail: '5 member channels',
      relayOk: true,
      error: null,
    },
    channel: {
      ok: true,
      repoId: 'demo',
      counts: { active: 1, stale: 0, blocked: 2 },
      threads: [],
      error: null,
    },
    lastPost: 'result ✓ gepostet',
  })
  expect(healthy).toBe(
    `Buzz ✓ demo · 1 aktiv, 2 blockiert · v${PLUGIN_VERSION} · result ✓ gepostet · /buzz-ui`,
  )

  const drift = formatStatusLine({
    pluginVersion: PLUGIN_VERSION,
    helperPath: '/h/project-buzz',
    refreshing: false,
    checkedAt: '09:45',
    doctor: {
      ok: true,
      helperVersion: '0.35.0',
      agentName: 'claude.alex',
      relayDetail: '5 member channels',
      relayOk: true,
      error: null,
    },
    channel: {
      ok: true,
      repoId: 'demo',
      counts: { active: 0, stale: 0, blocked: 0 },
      threads: [],
      error: null,
    },
    lastPost: null,
  })
  expect(drift).toContain(`Helper 0.35.0 ≠ Plugin ${PLUGIN_VERSION}`)
})

test('parsePostReceipt distinguishes accepted, duplicate, and exit 5 conflict', () => {
  expect(parsePostReceipt('result', false, '{"accepted":true}')).toBe('result ✓ gepostet')
  expect(parsePostReceipt('result', false, '{"accepted":true,"duplicate":true}')).toBe(
    'result ✗ Update-ID schon benutzt',
  )
  expect(
    parsePostReceipt('progress', true, 'Thread abc is already closed (result by claude)'),
  ).toBe('progress ✗ Konflikt (Exit 5)')
  expect(parsePostReceipt('start', true, 'connection refused')).toBe('start ✗ nicht gepostet')
})

test('helperPath and helperArgv run the helper through python only on Windows', () => {
  const posix = { isWindows: false, home: '/home/demo' }
  const windows = { isWindows: true, home: 'C:\\Users\\demo' }
  expect(helperArgv(posix, helperPath(posix, ''), 'open')).toEqual([
    '/home/demo/.config/buzz-agent/bin/project-buzz',
    'open',
  ])
  expect(helperArgv(windows, helperPath(windows, ''), 'open')).toEqual([
    'python',
    'C:\\Users\\demo/.config/buzz-agent/bin/project-buzz',
    'open',
  ])
  expect(helperPath(posix, '~/bin/project-buzz')).toBe('/home/demo/bin/project-buzz')
  expect(helperPath(windows, 'D:/tools/project-buzz')).toBe('D:/tools/project-buzz')
})

// Windows sessions usually have no HOME; the helper sits under USERPROFILE.
const HOSTS = [
  {
    platform: 'linux',
    env: { HOME: '/home/demo' } as Record<string, string>,
    helper: ['/home/demo/.config/buzz-agent/bin/project-buzz'],
  },
  {
    platform: 'windows',
    env: { USERPROFILE: 'C:\\Users\\demo' } as Record<string, string>,
    helper: ['python', 'C:\\Users\\demo/.config/buzz-agent/bin/project-buzz'],
  },
] as const

for (const host of HOSTS) test(`session start on ${host.platform} reads doctor and open and updates the status line`, async ($, on) => {
  const statusLines: Array<string | undefined> = []
  const argvCalls: Array<readonly string[]> = []
  let done = () => {}
  const settled = new Promise<void>((resolve) => (done = resolve))

  on('ui.status', (_, e) => {
    statusLines.push(e.text)
    if (e.text?.startsWith('Buzz ✓')) done()
    return { value: undefined }
  })
  on('ui.invalidate', () => ({ value: undefined }))
  on('env.get', (_, e) => ({ value: host.env[e.name] }))
  on('session.info', () => ({ value: { platform: host.platform } as never }))
  on('session.start', (_, e) => ({ cwd: e.cwd }))
  on('clock.every', () => ({ value: undefined }))
  on('process.run', (_, e) => {
    argvCalls.push(e.argv)
    if (e.argv.at(-1) === 'doctor') {
      return {
        value: {
          exitCode: 0,
          stdout: JSON.stringify({
            ok: true,
            checks: [
              ['helper_version', 'ok', PLUGIN_VERSION],
              ['agent_name', 'ok', 'claude.alex'],
              ['relay', 'ok', '4 member channels'],
            ],
          }),
          stderr: '',
          isStdoutTruncated: false,
          isStderrTruncated: false,
        },
      }
    }
    return {
      value: {
        exitCode: 0,
        stdout: JSON.stringify({
          repo_id: 'demo-repo',
          counts: { active: 1, stale: 0, blocked: 0 },
          open: [{ root: 'r1', agent: 'claude.alex', update_id: 'u1', state: 'active', snippet: 'Arbeit' }],
        }),
        stderr: '',
        isStdoutTruncated: false,
        isStderrTruncated: false,
      },
    }
  })

  await $.session.start(START)
  await settled

  expect(argvCalls).toEqual([
    [...host.helper, 'doctor'],
    [...host.helper, 'open'],
  ])
  expect(statusLines.at(-1)).toBe(
    `Buzz ✓ demo-repo · 1 aktiv · v${PLUGIN_VERSION} · /buzz-ui`,
  )
})

test('/buzz-ui opens the widget pane and drops the prompt; normal prompts pass through', async ($, on) => {
  const opened: string[] = []
  on('ui.open', (_, e) => {
    opened.push(e.id)
    return { value: { ok: true } as never }
  })
  on('ui.status', () => ({ value: undefined }))
  on('ui.invalidate', () => ({ value: undefined }))
  on('env.get', () => ({ value: '/home/demo' }))
  on('process.run', () => ({
    value: {
      exitCode: 0,
      stdout: '{"ok":true,"checks":[],"repo_id":"demo","counts":{"active":0,"stale":0,"blocked":0},"open":[]}',
      stderr: '',
      isStdoutTruncated: false,
      isStderrTruncated: false,
    },
  }))
  on('prompt.submit', (_, e) => ({ text: e.text }))

  const dropped = await $.prompt.submit({
    text: '/buzz-comms:buzz-ui',
    origin: { kind: 'user' } as never,
    wait: false,
  })
  expect(opened).toEqual([PANE_ID])
  expect(dropped).toEqual({ drop: '' })

  const normal = await $.prompt.submit({
    text: 'Bitte prüfe die Tests',
    origin: { kind: 'user' } as never,
    wait: false,
  })
  expect(normal).toEqual({ text: 'Bitte prüfe die Tests' })
})

test('tool.call updates last post receipt for real project-buzz calls only', async ($, on) => {
  const statusLines: Array<string | undefined> = []
  on('ui.status', (_, e) => {
    statusLines.push(e.text)
    return { value: undefined }
  })
  on('ui.invalidate', () => ({ value: undefined }))
  on('env.get', () => ({ value: '/home/demo' }))
  on('process.run', () => ({
    value: {
      exitCode: 0,
      stdout: '{"ok":true,"checks":[],"repo_id":"demo","counts":{"active":0,"stale":0,"blocked":0},"open":[]}',
      stderr: '',
      isStdoutTruncated: false,
      isStderrTruncated: false,
    },
  }))
  let stdout = '{"accepted":true,"event_id":"e1"}'
  let isError = false
  on('tool.call', () =>
    isError
      ? {
          result: { stdout: '', stderr: 'Thread abc is already closed', interrupted: false },
          isError: true,
        }
      : { result: { stdout, stderr: '', interrupted: false } },
  )

  await $.tool.call({ tool: 'Bash', command: "git commit -m 'project-buzz result im Text'" })
  expect(statusLines).toEqual([])

  await $.tool.call({
    tool: 'Bash',
    command: "~/.config/buzz-agent/bin/project-buzz result u-1 abc 'Fertig'",
  })
  expect(statusLines.some((l) => l?.includes('result ✓ gepostet'))).toBe(true)

  isError = true
  await $.tool.call({
    tool: 'Bash',
    command: "~/.config/buzz-agent/bin/project-buzz progress u-2 abc 'Spät'",
  })
  expect(statusLines.at(-1)).toContain('progress ✗ Konflikt (Exit 5)')
})
