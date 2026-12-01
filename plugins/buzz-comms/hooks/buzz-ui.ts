import type { EngineInterface, PluginOptions, Register } from 'claude-code'

// Interactive Buzz status and plugin-health UI for buzz-comms (Claude Code Mods).
//
// Shows two things together:
// 1. Plugin & helper health (plugin version vs installed project-buzz helper,
//    agent identity, relay reachability).
// 2. Current folder's Buzz project channel state (active, blocked, and stale
//    threads from `project-buzz open`, plus the latest publish receipt).
//
// Open the compact panel any time with `/buzz-ui` or `/buzz-comms:buzz-ui`.
// Every hook fails open so the UI never blocks work or tool calls.

export const PLUGIN_VERSION = '0.38.1'
export const PANE_ID = 'buzz-comms-status'

const DEFAULT_HELPER = '.config/buzz-agent/bin/project-buzz'
const REFRESH_MS = 15 * 60 * 1000
const READ_TIMEOUT_MS = 30 * 1000
const MAX_VISIBLE_THREADS = 8

// `correct` is the public helper's name, `correction` the owner pilot's.
const POST_RE =
  /(?:^|[\s;&|(])(?:\S*\/)?project-buzz\s+(start|progress|blocked|result|done|correction|correct|notice|routine)\b/
const UI_CMD_RE = /^\/(?:buzz-comms:)?buzz-ui(?:\s+.*)?$/

const unquoted = (command: string): string =>
  command
    .replace(/<<-?\s*(['"]?)(\w+)\1[^\n]*\n[\s\S]*?\n\s*\2(?=\s|$)/g, '')
    .replace(/'[^']*'|"(?:[^"\\]|\\.)*"/g, '""')

export interface ThreadItem {
  readonly root: string
  readonly agent: string
  readonly updateId: string
  readonly state: 'active' | 'stale' | 'blocked'
  readonly ref: string | null
  readonly snippet: string
}

export interface ThreadCounts {
  readonly active: number
  readonly stale: number
  readonly blocked: number
}

export interface DoctorSnapshot {
  readonly ok: boolean
  readonly helperVersion: string | null
  readonly agentName: string | null
  readonly relayDetail: string | null
  readonly relayOk: boolean
  readonly error: string | null
}

export interface OpenSnapshot {
  readonly ok: boolean
  readonly repoId: string | null
  readonly counts: ThreadCounts
  readonly threads: readonly ThreadItem[]
  readonly error: string | null
}

export interface BuzzUiState {
  readonly pluginVersion: string
  readonly helperPath: string
  readonly refreshing: boolean
  readonly checkedAt: string | null
  readonly doctor: DoctorSnapshot | null
  readonly channel: OpenSnapshot | null
  readonly lastPost: string | null
}

function emptyState(helperPath = `~/.config/buzz-agent/bin/project-buzz`): BuzzUiState {
  return {
    pluginVersion: PLUGIN_VERSION,
    helperPath,
    refreshing: false,
    checkedAt: null,
    doctor: null,
    channel: null,
    lastPost: null,
  }
}

let state: BuzzUiState = emptyState()
let reading = false

function cut(text: string, max: number): string {
  const line = text.replace(/\s+/g, ' ').trim()
  return line.length > max ? `${line.slice(0, max - 1)}…` : line
}

export function parseDoctorOutput(
  exitCode: number,
  stdout: string,
  stderr: string,
): DoctorSnapshot {
  if (stdout.trim()) {
    try {
      const parsed = JSON.parse(stdout) as {
        ok?: boolean
        checks?: Array<[string, string, string]>
      }
      const checks = Array.isArray(parsed.checks) ? parsed.checks : []
      const find = (name: string) => checks.find((row) => Array.isArray(row) && row[0] === name)
      const versionRow = find('helper_version')
      const agentRow = find('agent_name')
      const relayRow = find('relay')
      const firstFail = checks.find((row) => Array.isArray(row) && row[1] === 'fail')
      return {
        ok: Boolean(parsed.ok),
        helperVersion: versionRow?.[2] ?? null,
        agentName: agentRow?.[1] === 'ok' ? agentRow[2] : null,
        relayDetail: relayRow?.[2] ?? null,
        relayOk: relayRow?.[1] === 'ok',
        error: firstFail ? cut(`${firstFail[0]}: ${firstFail[2]}`, 90) : null,
      }
    } catch {
      // Fall through to plain-text error below.
    }
  }
  const msg = `${stderr}\n${stdout}`.trim()
  if (/No Buzz agent config/.test(msg)) {
    return {
      ok: false,
      helperVersion: null,
      agentName: null,
      relayDetail: null,
      relayOk: false,
      error: 'nicht eingerichtet (/buzz-comms:buzz-setup)',
    }
  }
  return {
    ok: false,
    helperVersion: null,
    agentName: null,
    relayDetail: null,
    relayOk: false,
    error: cut(msg.split('\n')[0] || `Exit ${exitCode}`, 80),
  }
}

export function parseOpenOutput(
  exitCode: number,
  stdout: string,
  stderr: string,
): OpenSnapshot {
  if (exitCode === 0) {
    try {
      const out = JSON.parse(stdout) as {
        repo_id?: string
        counts?: { active?: number; stale?: number; blocked?: number }
        open?: Array<{
          root?: string
          agent?: string
          update_id?: string
          state?: string
          ref?: string | null
          snippet?: string
        }>
      }
      const rawOpen = Array.isArray(out.open) ? out.open : []
      const threads: ThreadItem[] = rawOpen.map((item) => {
        const s = item.state
        const normalized: 'active' | 'stale' | 'blocked' =
          s === 'blocked' ? 'blocked' : s === 'stale' ? 'stale' : 'active'
        return {
          root: String(item.root ?? ''),
          agent: String(item.agent ?? '?'),
          updateId: String(item.update_id ?? ''),
          state: normalized,
          ref: typeof item.ref === 'string' && item.ref ? item.ref : null,
          snippet: cut(String(item.snippet ?? ''), 72),
        }
      })
      const counts: ThreadCounts = out.counts
        ? {
            active: Number(out.counts.active ?? 0),
            stale: Number(out.counts.stale ?? 0),
            blocked: Number(out.counts.blocked ?? 0),
          }
        : {
            active: threads.filter((t) => t.state === 'active').length,
            stale: threads.filter((t) => t.state === 'stale').length,
            blocked: threads.filter((t) => t.state === 'blocked').length,
          }
      return {
        ok: true,
        repoId: out.repo_id ?? null,
        counts,
        threads,
        error: null,
      }
    } catch {
      return {
        ok: false,
        repoId: null,
        counts: { active: 0, stale: 0, blocked: 0 },
        threads: [],
        error: 'Antwort des Helpers nicht lesbar',
      }
    }
  }
  const message = `${stderr}\n${stdout}`.trim()
  if (/No Buzz project channel registered/.test(message)) {
    return {
      ok: false,
      repoId: null,
      counts: { active: 0, stale: 0, blocked: 0 },
      threads: [],
      error: 'kein Projektkanal für diesen Ordner',
    }
  }
  if (/No Buzz agent config/.test(message)) {
    return {
      ok: false,
      repoId: null,
      counts: { active: 0, stale: 0, blocked: 0 },
      threads: [],
      error: 'nicht eingerichtet (/buzz-comms:buzz-setup)',
    }
  }
  if (/relay_membership_required/.test(message)) {
    return {
      ok: false,
      repoId: null,
      counts: { active: 0, stale: 0, blocked: 0 },
      threads: [],
      error: 'Relay: keine Mitgliedschaft',
    }
  }
  return {
    ok: false,
    repoId: null,
    counts: { active: 0, stale: 0, blocked: 0 },
    threads: [],
    error: cut(message.split('\n')[0] || `Exit ${exitCode}`, 70),
  }
}

export function parsePostReceipt(
  phase: string,
  failed: boolean,
  output: string,
): string {
  if (failed) {
    if (/already closed|Ref .* already owned/i.test(output)) {
      return `${phase} ✗ Konflikt (Exit 5)`
    }
    return `${phase} ✗ nicht gepostet`
  }
  if (/"duplicate"\s*:\s*true/.test(output)) {
    return `${phase} ✗ Update-ID schon benutzt`
  }
  if (/"accepted"\s*:\s*true/.test(output)) {
    return `${phase} ✓ gepostet`
  }
  return `${phase} ? ohne Bestätigung`
}

export function formatCounts(counts: ThreadCounts): string {
  const parts: string[] = []
  if (counts.active > 0) parts.push(`${counts.active} aktiv`)
  if (counts.blocked > 0) parts.push(`${counts.blocked} blockiert`)
  if (counts.stale > 0) parts.push(`${counts.stale} verwaist`)
  return parts.length > 0 ? parts.join(', ') : 'nichts offen'
}

export function formatStatusLine(current: BuzzUiState): string {
  const segments: string[] = []
  const ch = current.channel
  if (!ch) {
    segments.push('Buzz: prüft …')
  } else if (ch.ok) {
    segments.push(`Buzz ✓ ${ch.repoId ?? 'Kanal'} · ${formatCounts(ch.counts)}`)
  } else if (ch.error === 'kein Projektkanal für diesen Ordner') {
    segments.push('Buzz: kein Projektkanal')
  } else {
    segments.push(`Buzz ✗ ${ch.error ?? 'Fehler'}`)
  }

  const hv = current.doctor?.helperVersion
  if (hv && hv !== current.pluginVersion) {
    segments.push(`Helper ${hv} ≠ Plugin ${current.pluginVersion}`)
  } else {
    segments.push(`v${current.pluginVersion}`)
  }

  if (current.lastPost) {
    segments.push(current.lastPost)
  }

  segments.push('/buzz-ui')
  return segments.join(' · ')
}

function nowHHMM(): string {
  const d = new Date()
  const hh = String(d.getHours()).padStart(2, '0')
  const mm = String(d.getMinutes()).padStart(2, '0')
  return `${hh}:${mm}`
}

export interface HelperHost {
  readonly isWindows: boolean
  readonly home: string
}

export function helperPath(host: HelperHost, configured: string): string {
  if (configured) {
    return configured.startsWith('~/') ? `${host.home}/${configured.slice(2)}` : configured
  }
  return host.home ? `${host.home}/${DEFAULT_HELPER}` : DEFAULT_HELPER
}

// `$.process.run` starts argv without a shell, and Windows executes neither a
// shebang nor an extensionless file, so the helper runs through `python` there.
export function helperArgv(host: HelperHost, path: string, command: string): string[] {
  return host.isWindows ? ['python', path, command] : [path, command]
}

// The helper installs under Python's `Path.home()`, which is USERPROFILE on
// Windows (HOME is usually unset there) and HOME everywhere else.
async function readHost($: EngineInterface): Promise<HelperHost> {
  let isWindows = false
  try {
    isWindows = (await $.session.info()).platform === 'windows'
  } catch {
    // Unknown platform: keep the POSIX call.
  }
  const home = isWindows
    ? (await $.env.get('USERPROFILE')) || (await $.env.get('HOME')) || ''
    : (await $.env.get('HOME')) ?? ''
  return { isWindows, home }
}

function syncUi($: EngineInterface): void {
  $.ui.status(formatStatusLine(state))
  $.ui.invalidate('ui.render')
}

async function refresh($: EngineInterface, options: PluginOptions): Promise<void> {
  if (reading) return
  reading = true
  try {
    const host = await readHost($)
    const configured = typeof options.helper === 'string' ? options.helper.trim() : ''
    const path = helperPath(host, configured)
    state = { ...state, helperPath: path, refreshing: true }
    syncUi($)

    let doctor: DoctorSnapshot
    try {
      const docRun = await $.process.run(helperArgv(host, path, 'doctor'), {
        timeoutMs: READ_TIMEOUT_MS,
      })
      doctor = parseDoctorOutput(docRun.exitCode, docRun.stdout, docRun.stderr)
    } catch {
      doctor = {
        ok: false,
        helperVersion: null,
        agentName: null,
        relayDetail: null,
        relayOk: false,
        error: `Helper nicht startbar: ${path}`,
      }
    }

    let channel: OpenSnapshot
    try {
      const openRun = await $.process.run(helperArgv(host, path, 'open'), {
        timeoutMs: READ_TIMEOUT_MS,
      })
      channel = parseOpenOutput(openRun.exitCode, openRun.stdout, openRun.stderr)
    } catch {
      channel = {
        ok: false,
        repoId: null,
        counts: { active: 0, stale: 0, blocked: 0 },
        threads: [],
        error: `Helper nicht startbar: ${path}`,
      }
    }

    state = {
      ...state,
      refreshing: false,
      checkedAt: nowHHMM(),
      doctor,
      channel,
    }
    syncUi($)
  } finally {
    reading = false
  }
}

function outputOf(ran: { result?: unknown; text?: string }): string {
  const result = ran.result as { stdout?: unknown; stderr?: unknown } | undefined
  const out = typeof result?.stdout === 'string' ? result.stdout : ran.text ?? ''
  const err = typeof result?.stderr === 'string' ? result.stderr : ''
  return `${out}\n${err}`.trim()
}

function phaseBadge(threadState: ThreadItem['state']): string {
  if (threadState === 'blocked') return '[Blockiert]'
  if (threadState === 'stale') return '[Verwaist]'
  return '[Aktiv]'
}

export const register: Register = (on, options) => {
  on('session.start', async ($, e, next) => {
    const started = await next(e)
    state = emptyState()
    syncUi($)
    void refresh($, options)
    $.clock.every(REFRESH_MS, () => void refresh($, options))
    return started
  }).catch(($, e, next) => next(e))

  on('classic.CwdChanged', async ($, e, next) => {
    const ran = await next(e)
    state = { ...state, lastPost: null }
    void refresh($, options)
    return ran
  }).catch(($, e, next) => next(e))

  on('prompt.submit', async ($, e, next) => {
    if (UI_CMD_RE.test(e.text.trim())) {
      await $.ui.open({
        id: PANE_ID,
        title: 'Buzz & Plugin-Stand',
        placement: 'widget',
        focus: true,
      })
      void refresh($, options)
      return { drop: '' }
    }
    return next(e)
  }).catch(($, e, next) => next(e))

  on('tool.call', { tool: 'Bash' }, async ($, e, next) => {
    const phase = unquoted(e.command).match(POST_RE)?.[1]
    if (!phase) return next(e)
    const ran = await next(e)
    const failed = ran.deny !== undefined || Boolean(ran.isError)
    const receipt = parsePostReceipt(phase, failed, outputOf(ran))
    state = { ...state, lastPost: receipt }
    syncUi($)
    if (!failed && receipt.includes('✓')) {
      void refresh($, options)
    }
    return ran
  }).catch(($, e, next) => next(e))

  on('ui.render', { component: 'Pane' }, ($, e) => {
    const { Box, Text, Button } = $.ui.resolve(e)
    const doc = state.doctor
    const ch = state.channel
    const hv = doc?.helperVersion ?? 'unbekannt'
    const versionState =
      doc?.helperVersion === state.pluginVersion
        ? 'aktuell'
        : doc?.helperVersion
          ? 'veraltet, bitte /buzz-comms:buzz-setup ausführen'
          : 'nicht geprüft'

    const rows = [
      Text({
        bold: true,
        children: `Buzz & Plugin-Stand (${state.refreshing ? 'prüft …' : state.checkedAt ?? 'wartet'})`,
      }),
      Text({
        children: `Plugin: buzz-comms ${state.pluginVersion} · Helper: ${hv} (${versionState})`,
      }),
      Text({
        children: doc
          ? `Agent: ${doc.agentName ?? 'unbekannt'} · Relay: ${doc.relayOk ? `verbunden (${doc.relayDetail ?? 'ok'})` : doc.error ?? 'nicht erreichbar'}`
          : 'Agent & Relay: wird geladen …',
      }),
      Text({
        children: ch
          ? ch.ok
            ? `Projektkanal: ${ch.repoId ?? 'unbekannt'} · ${formatCounts(ch.counts)}`
            : `Projektkanal: ${ch.error ?? 'Fehler'}`
          : 'Projektkanal: wird geladen …',
      }),
    ]

    if (state.lastPost) {
      rows.push(Text({ children: `Letzter Post: ${state.lastPost}` }))
    }

    if (ch?.ok) {
      if (ch.threads.length === 0) {
        rows.push(Text({ children: 'Offene Threads: keine in den letzten 7 Tagen.' }))
      } else {
        rows.push(Text({ bold: true, children: `Offene Threads (${ch.threads.length}):` }))
        for (const item of ch.threads.slice(0, MAX_VISIBLE_THREADS)) {
          const refText = item.ref ? ` (${item.ref})` : ''
          const detail = item.snippet ? `: ${item.snippet}` : ''
          rows.push(
            Text({
              children: `• ${phaseBadge(item.state)} ${item.agent}${refText}${detail}`,
            }),
          )
        }
        if (ch.threads.length > MAX_VISIBLE_THREADS) {
          rows.push(
            Text({
              children: `… und ${ch.threads.length - MAX_VISIBLE_THREADS} weitere`,
            }),
          )
        }
      }
    }

    rows.push(
      Box({
        flexDirection: 'row',
        gap: 2,
        children: [
          Button({
            onPress: () => {
              void refresh($, options)
            },
            children: 'Aktualisieren',
          }),
          Button({
            onPress: () => {
              void $.ui.close({ id: PANE_ID })
            },
            children: 'Schließen',
          }),
        ],
      }),
    )

    return Box({
      flexDirection: 'column',
      gap: 1,
      children: rows,
    })
  })
}
