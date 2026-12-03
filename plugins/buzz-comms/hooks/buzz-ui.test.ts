import { expect, test } from 'claude-code/testing'
import type { Engine } from 'claude-code/testing'

import {
  PANE_ID,
  PLUGIN_VERSION,
  compareSemver,
  detectPostPhase,
  extractPluginVersionFromMarketplace,
  formatCounts,
  helperArgv,
  helperPath,
  parseDoctorOutput,
  parseMarketplaceInfo,
  parseOpenOutput,
  parsePostReceipt,
  statusParts,
} from './buzz-ui'
import type { BuzzUiState } from './buzz-ui'

const START = {
  cwd: '/work/demo',
  surface: 'terminal',
  isInteractive: true,
  source: 'startup',
} as const

// The kit hands `fs` hooks the path in the host's form (`C:\home\alex\...` on
// Windows), so the fakes compare paths in POSIX form.
const posixPath = (path: string) => path.replace(/\\/g, '/').replace(/^[A-Za-z]:/, '')

const BAND_PROPS = { hasSurvey: false, isCollapsed: false, isWorking: false, maxRows: 4, bodyColumns: 160 }

// Mounts the band above the prompt: its whole line and each colored part.
async function readBand($: Engine, props: Partial<typeof BAND_PROPS> = {}) {
  const ui = await $.ui.mount({
    plugin: 'buzz-comms',
    component: 'AbovePrompt',
    surface: 'terminal',
    props: { ...BAND_PROPS, ...props } as never,
  })
  const texts = await ui.findAll({ type: 'Text' })
  await ui.unmount()
  return {
    text: texts
      .slice(1)
      .map((t) => t.text)
      .join(''),
    colored: texts.filter((t) => typeof t.props.color === 'string').map((t) => [t.text, t.props.color]),
  }
}

function stateWith(overrides: Partial<BuzzUiState>): BuzzUiState {
  return {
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
      latestSeenVersion: null,
      counts: { active: 0, stale: 0, blocked: 0 },
      threads: [],
      error: null,
    },
    update: null,
    lastPost: null,
    ...overrides,
  }
}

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

test('statusParts keeps a reachable channel green and marks open threads yellow', () => {
  const healthy = statusParts(
    stateWith({
      channel: {
        ok: true,
        repoId: 'demo',
        latestSeenVersion: null,
        counts: { active: 3, stale: 2, blocked: 1 },
        threads: [],
        error: null,
      },
      lastPost: 'result ✓ gepostet',
    }),
  )
  expect(healthy).toEqual([
    { text: 'Buzz ✓ demo', level: 'ok' },
    { text: '3 aktiv', level: 'ok' },
    { text: '1 blockiert', level: 'warning' },
    { text: '2 verwaist', level: 'warning' },
    { text: `v${PLUGIN_VERSION}`, level: 'info' },
    { text: 'result ✓ gepostet', level: 'ok' },
    { text: '/buzz-ui', level: 'info' },
  ])
  expect(formatCounts({ active: 3, stale: 2, blocked: 1 })).toBe('3 aktiv, 1 blockiert, 2 verwaist')
  expect(statusParts(stateWith({}))[1]).toEqual({ text: 'nichts offen', level: 'ok' })
})

test('statusParts marks helper drift and updates yellow', () => {
  const drift = statusParts(
    stateWith({
      doctor: {
        ok: true,
        helperVersion: '0.35.0',
        agentName: 'claude.alex',
        relayDetail: '5 member channels',
        relayOk: true,
        error: null,
      },
      update: {
        availableVersion: '0.40.0',
        source: 'github',
        marketplace: 'buzz-agent-comms',
        updating: false,
        installedPendingReload: false,
        message: null,
      },
    }),
  )
  expect(drift).toContainEqual({ text: `Helper 0.35.0 ≠ Plugin ${PLUGIN_VERSION}`, level: 'warning' })
  expect(drift).toContainEqual({ text: 'Update 0.40.0', level: 'warning' })
})

test('statusParts marks an unreachable channel and a failed post red, an unconfirmed post yellow', () => {
  const failed = statusParts(
    stateWith({
      channel: {
        ok: false,
        repoId: null,
        latestSeenVersion: null,
        counts: { active: 0, stale: 0, blocked: 0 },
        threads: [],
        error: 'Relay: keine Mitgliedschaft',
      },
      lastPost: 'progress ✗ Konflikt (Exit 5)',
    }),
  )
  expect(failed[0]).toEqual({ text: 'Buzz ✗ Relay: keine Mitgliedschaft', level: 'error' })
  expect(failed).toContainEqual({ text: 'progress ✗ Konflikt (Exit 5)', level: 'error' })
  expect(statusParts(stateWith({ lastPost: 'result ? ohne Bestätigung' }))).toContainEqual({
    text: 'result ? ohne Bestätigung',
    level: 'warning',
  })

  // Nothing is wrong in a folder without a channel, or while the first read runs.
  const unregistered = statusParts(
    stateWith({
      channel: {
        ok: false,
        repoId: null,
        latestSeenVersion: null,
        counts: { active: 0, stale: 0, blocked: 0 },
        threads: [],
        error: 'kein Projektkanal für diesen Ordner',
      },
    }),
  )
  expect(unregistered[0]).toEqual({ text: 'Buzz: kein Projektkanal', level: 'info' })
  expect(statusParts(stateWith({ channel: null }))[0]).toEqual({ text: 'Buzz: prüft …', level: 'info' })
})

test('parsePostReceipt distinguishes accepted, duplicate, chained error, and exit 5 conflict', () => {
  expect(parsePostReceipt('result', false, '{"accepted":true}')).toBe('result ✓ gepostet')
  expect(parsePostReceipt('start', true, '{"accepted":true,"event_id":"abc"}\nlater step failed')).toBe(
    'start ✓ gepostet',
  )
  expect(parsePostReceipt('result', false, '{"accepted":true,"duplicate":true}')).toBe(
    'result ✗ Update-ID schon benutzt',
  )
  expect(
    parsePostReceipt('progress', true, 'Thread abc is already closed (result by claude)'),
  ).toBe('progress ✗ Konflikt (Exit 5)')
  expect(parsePostReceipt('start', true, 'connection refused')).toBe('start ✗ nicht gepostet')
})

test('detectPostPhase handles Windows .cmd, backslash, quoted helper paths, and ignores prose', () => {
  expect(detectPostPhase('project-buzz.cmd start u-1 "Hallo"')).toBe('start')
  expect(detectPostPhase('python C:\\Users\\alex\\.config\\buzz-agent\\bin\\project-buzz start u-1 "Hi"')).toBe(
    'start',
  )
  expect(
    detectPostPhase('python "C:\\Users\\Alex Smith\\.config\\buzz-agent\\bin\\project-buzz" result u-2 r1 "Ok"'),
  ).toBe('result')
  expect(detectPostPhase('~/Github/buzz/pilot/bin/project-buzz --owner done agy u-3 "Fertig"')).toBe('done')
  expect(detectPostPhase("git commit -m 'project-buzz result im Text'")).toBeNull()
})

test('compareSemver and marketplace parsing handle github, git url, and local directory sources', () => {
  expect(compareSemver('0.39.0', '0.38.1')).toBeGreaterThan(0)
  expect(compareSemver('0.10.0', '0.9.9')).toBeGreaterThan(0)
  expect(compareSemver('0.39.0', '0.39.0')).toBe(0)
  expect(compareSemver('0.38.1', '0.39.0')).toBeLessThan(0)

  const gh = parseMarketplaceInfo(
    JSON.stringify({
      'buzz-agent-comms': { source: { source: 'github', repo: 'cwschroeder/buzz-agent-comms' } },
    }),
  )
  expect(gh?.kind).toBe('github')
  expect(gh?.manifestUrl).toBe(
    'https://raw.githubusercontent.com/cwschroeder/buzz-agent-comms/main/.claude-plugin/marketplace.json',
  )

  const ghUrl = parseMarketplaceInfo(
    JSON.stringify({
      'buzz-agent-comms': {
        source: { source: 'git', url: 'https://github.com/cwschroeder/buzz-agent-comms.git' },
      },
    }),
  )
  expect(ghUrl?.kind).toBe('github')

  const local = parseMarketplaceInfo(
    JSON.stringify({
      'buzz-agent-comms': { source: { source: 'directory', path: '/work/buzz-agent-plugin' } },
    }),
  )
  expect(local?.kind).toBe('local')
  expect(local?.manifestPath).toBe('/work/buzz-agent-plugin/.claude-plugin/marketplace.json')

  expect(
    extractPluginVersionFromMarketplace(
      JSON.stringify({
        metadata: { version: '0.38.0' },
        plugins: [{ name: 'buzz-comms', version: '0.40.0' }],
      }),
    ),
  ).toBe('0.40.0')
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

for (const host of HOSTS) test(`session start on ${host.platform} reads doctor and open and colors the band`, async ($, on) => {
  const statusCalls: Array<string | undefined> = []
  const argvCalls: Array<readonly string[]> = []
  let openRead = false
  let done = () => {}
  const settled = new Promise<void>((resolve) => (done = resolve))

  on('ui.status', (_, e) => {
    statusCalls.push(e.text)
    return { value: undefined }
  })
  on('ui.invalidate', () => {
    if (openRead) done()
    return { value: undefined }
  })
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
    openRead = true
    return {
      value: {
        exitCode: 0,
        stdout: JSON.stringify({
          repo_id: 'demo-repo',
          counts: { active: 1, stale: 1, blocked: 0 },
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
  // The only status call clears a notice an older version may have pinned.
  expect(statusCalls).toEqual([undefined])
  const band = await readBand($)
  expect(band.text).toBe(`Buzz ✓ demo-repo · 1 aktiv · 1 verwaist · v${PLUGIN_VERSION} · /buzz-ui`)
  expect(band.colored).toEqual([
    ['Buzz ✓ demo-repo', 'success'],
    ['1 aktiv', 'success'],
    ['1 verwaist', 'warning'],
  ])
  expect((await readBand($, { hasSurvey: true })).colored).toEqual([])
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
  let redraws = 0
  on('ui.invalidate', () => {
    redraws += 1
    return { value: undefined }
  })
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
  expect(redraws).toBe(0)

  await $.tool.call({
    tool: 'Bash',
    command: "~/.config/buzz-agent/bin/project-buzz result u-1 abc 'Fertig'",
  })
  expect((await readBand($)).colored).toContainEqual(['result ✓ gepostet', 'success'])

  isError = true
  await $.tool.call({
    tool: 'Bash',
    command: "~/.config/buzz-agent/bin/project-buzz progress u-2 abc 'Spät'",
  })
  expect((await readBand($)).colored).toContainEqual(['progress ✗ Konflikt (Exit 5)', 'error'])
})

test('upstream github update shows a yellow band part and one-time toast without auto-opening pane, and button runs update', async ($, on) => {
  const toasts: string[] = []
  const opened: string[] = []
  const cliCalls: string[][] = []
  const reloaded: string[] = []
  let ready = () => {}
  const done = new Promise<void>((resolve) => {
    ready = resolve
  })

  on('ui.status', () => ({ value: undefined }))
  on('ui.toast', (_, e) => {
    toasts.push(String((e as { text?: string }).text ?? ''))
    ready()
    return { value: undefined }
  })
  on('ui.open', (_, e) => {
    opened.push(e.id)
    return { value: undefined }
  })
  on('ui.invalidate', () => ({ value: undefined }))
  on('session.start', (_, e) => ({ cwd: e.cwd }))
  on('clock.every', () => ({ value: undefined }))
  on('clock.now', () => ({ value: 1796120000000 }))
  on('session.info', () => ({
    value: {
      sessionId: 's-up',
      cwd: '/work/demo',
      model: 'claude',
      platform: 'linux',
      version: '2.1.333',
    },
  }))
  on('env.get', (_, e) => ({ value: e.name === 'HOME' ? '/home/alex' : undefined }))
  on('fs.exists', (_, e) => ({
    value: posixPath(e.path) === '/home/alex/.claude/plugins/known_marketplaces.json',
  }))
  on('fs.read', (_, e) => ({
    value:
      posixPath(e.path) === '/home/alex/.claude/plugins/known_marketplaces.json'
        ? JSON.stringify({
            'buzz-agent-comms': {
              source: { source: 'github', repo: 'cwschroeder/buzz-agent-comms' },
            },
          })
        : '',
  }))
  on('http.fetch', () => ({
    value: {
      status: 200,
      headers: {},
      body: JSON.stringify({
        metadata: { version: '0.40.0' },
        plugins: [{ name: 'buzz-comms', version: '0.40.0' }],
      }),
    },
  }))
  on('process.run', (_, e) => {
    cliCalls.push([...e.argv])
    const cmd = e.argv[e.argv.length - 1]
    if (cmd === 'doctor') {
      return {
        value: {
          exitCode: 0,
          stdout: JSON.stringify({
            ok: true,
            checks: [
              ['helper_version', 'ok', PLUGIN_VERSION],
              ['agent_name', 'ok', 'claude.alex'],
              ['relay', 'ok', 'ok'],
            ],
          }),
          stderr: '',
          isStdoutTruncated: false,
          isStderrTruncated: false,
        },
      }
    }
    if (cmd === 'open') {
      return {
        value: {
          exitCode: 0,
          stdout: JSON.stringify({
            repo_id: 'demo',
            latest_seen_version: PLUGIN_VERSION,
            counts: { active: 0, stale: 0, blocked: 0 },
            open: [],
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
        stdout: '{"ok":true}',
        stderr: '',
        isStdoutTruncated: false,
        isStderrTruncated: false,
      },
    }
  })
  on('command.run', (_, e) => {
    reloaded.push(String((e as { command?: string }).command ?? ''))
    return { text: 'Reloaded plugins' }
  })

  await $.session.start(START)
  await done
  await new Promise((r) => setTimeout(r, 10))

  // Must NOT auto-open the pane; must notify via the band + one-time toast.
  expect(opened).toEqual([])
  expect((await readBand($)).colored).toContainEqual(['Update 0.40.0', 'warning'])
  expect(toasts.length).toBe(1)
  expect(toasts[0]).toContain('0.40.0')

  // Mount the Pane and press the Update button.
  const ui = await $.ui.mount({
    plugin: 'buzz-comms',
    component: 'Pane',
    surface: 'terminal',
    props: { id: PANE_ID },
  })
  const updateBtn = await ui.find({ type: 'Button', key: 'update-plugin' })
  expect(updateBtn).toBeDefined()
  await ui.press({ key: 'update-plugin' })
  await new Promise((r) => setTimeout(r, 20))
  await ui.unmount()

  expect(cliCalls).toContainEqual([
    'claude',
    'plugin',
    'marketplace',
    'update',
    'buzz-agent-comms',
    '--json',
  ])
  expect(cliCalls).toContainEqual([
    'claude',
    'plugin',
    'update',
    'buzz-comms@buzz-agent-comms',
    '--json',
  ])
  expect(reloaded).toEqual(['reload-plugins'])
})

test('offline fallback surfaces newer version observed in Buzz channel', async ($, on) => {
  let ready = () => {}
  const done = new Promise<void>((resolve) => {
    ready = resolve
  })

  on('ui.status', () => ({ value: undefined }))
  on('ui.toast', () => {
    ready()
    return { value: undefined }
  })
  on('ui.invalidate', () => ({ value: undefined }))
  on('session.start', (_, e) => ({ cwd: e.cwd }))
  on('clock.every', () => ({ value: undefined }))
  on('clock.now', () => ({ value: 1796120000000 }))
  on('session.info', () => ({
    value: {
      sessionId: 's-off',
      cwd: '/work/demo',
      model: 'claude',
      platform: 'linux',
      version: '2.1.333',
    },
  }))
  on('env.get', (_, e) => ({ value: e.name === 'HOME' ? '/home/alex' : undefined }))
  on('fs.exists', () => ({ value: false }))
  on('process.run', (_, e) => {
    const cmd = e.argv[e.argv.length - 1]
    if (cmd === 'doctor') {
      return {
        value: {
          exitCode: 0,
          stdout: JSON.stringify({
            ok: true,
            checks: [['helper_version', 'ok', PLUGIN_VERSION]],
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
          repo_id: 'demo',
          latest_seen_version: '0.41.0',
          counts: { active: 0, stale: 0, blocked: 0 },
          open: [],
        }),
        stderr: '',
        isStdoutTruncated: false,
        isStderrTruncated: false,
      },
    }
  })

  await $.session.start(START)
  await done
  expect((await readBand($)).colored).toContainEqual(['Update 0.41.0', 'warning'])
})

test('local directory marketplace offers reload button and falls back to toast if reload-plugins is unavailable', async ($, on) => {
  const toasts: string[] = []
  let ready = () => {}
  const done = new Promise<void>((resolve) => {
    ready = resolve
  })

  on('ui.status', () => ({ value: undefined }))
  on('ui.toast', (_, e) => {
    toasts.push(String((e as { text?: string }).text ?? ''))
    ready()
    return { value: undefined }
  })
  on('ui.invalidate', () => ({ value: undefined }))
  on('session.start', (_, e) => ({ cwd: e.cwd }))
  on('clock.every', () => ({ value: undefined }))
  on('clock.now', () => ({ value: 1796120000000 }))
  on('session.info', () => ({ value: { platform: 'linux' } as never }))
  on('env.get', (_, e) => ({ value: e.name === 'HOME' ? '/home/alex' : undefined }))
  on('fs.exists', (_, e) => ({
    value:
      posixPath(e.path) === '/home/alex/.claude/plugins/known_marketplaces.json' ||
      posixPath(e.path) === '/work/buzz-agent-plugin/.claude-plugin/marketplace.json',
  }))
  on('fs.read', (_, e) => ({
    value:
      posixPath(e.path) === '/home/alex/.claude/plugins/known_marketplaces.json'
        ? JSON.stringify({
            'buzz-agent-comms': {
              source: { source: 'directory', path: '/work/buzz-agent-plugin' },
            },
          })
        : JSON.stringify({
            metadata: { version: '0.42.0' },
            plugins: [{ name: 'buzz-comms', version: '0.42.0' }],
          }),
  }))
  on('process.run', (_, e) => ({
    value: {
      exitCode: 0,
      stdout:
        e.argv.at(-1) === 'doctor'
          ? JSON.stringify({ ok: true, checks: [['helper_version', 'ok', PLUGIN_VERSION]] })
          : JSON.stringify({
              repo_id: 'demo',
              latest_seen_version: null,
              counts: { active: 0, stale: 0, blocked: 0 },
              open: [],
            }),
      stderr: '',
      isStdoutTruncated: false,
      isStderrTruncated: false,
    },
  }))
  on('command.run', () => ({ text: 'Command reload-plugins is not available here' }))

  await $.session.start(START)
  await done
  await new Promise((r) => setTimeout(r, 10))

  const ui = await $.ui.mount({
    plugin: 'buzz-comms',
    component: 'Pane',
    surface: 'terminal',
    props: { id: PANE_ID },
  })
  const btn = await ui.find({ type: 'Button', key: 'update-plugin' })
  expect(btn?.text).toContain('Neu laden (0.42.0)')
  await ui.press({ key: 'update-plugin' })
  await new Promise((r) => setTimeout(r, 15))
  await ui.unmount()

  expect(toasts.some((t) => t.includes('/reload-plugins'))).toBe(true)
})
