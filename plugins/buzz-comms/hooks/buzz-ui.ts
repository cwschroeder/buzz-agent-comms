import type { EngineInterface, PluginOptions, Register, RenderElement } from 'claude-code'

// Interactive Buzz status and plugin-health UI for buzz-comms (Claude Code Mods).
//
// Shows three things together:
// 1. Plugin & helper health (plugin version vs installed project-buzz helper,
//    upstream update availability with one-click update button, agent identity,
//    relay reachability).
// 2. Current folder's Buzz project channel state (active, blocked, and stale
//    threads from `project-buzz open`, plus the latest publish receipt).
// 3. Offline/intranet version fallback using `latest_seen_version` from the
//    project channel when upstream GitHub is unreachable.
//
// Open the compact panel any time with `/buzz-ui` or `/buzz-comms:buzz-ui`.
// Never auto-opens the pane; surfaces updates via a colored band above the
// prompt, one-time toast, and an explicit button inside `/buzz-ui`. Every hook
// fails open so the UI never blocks work or tool calls.

export const PLUGIN_VERSION = '0.39.1'
export const PANE_ID = 'buzz-comms-status'

const DEFAULT_HELPER = '.config/buzz-agent/bin/project-buzz'
const DEFAULT_MARKETPLACE = 'buzz-agent-comms'
const REFRESH_MS = 15 * 60 * 1000
const UPSTREAM_CHECK_MS = 4 * 60 * 60 * 1000
const READ_TIMEOUT_MS = 30 * 1000
const UPDATE_TIMEOUT_MS = 60 * 1000
const MAX_VISIBLE_THREADS = 8

// `correct` is the public helper's name, `correction` the owner pilot's.
// Supports POSIX paths, Windows backslash paths, `.cmd` launchers, and `--owner`.
const POST_RE =
  /(?:^|[\s;&|(])(?:[^\s"'`]*[\\/])?project-buzz(?:\.cmd)?(?:\s+--owner)?\s+(start|progress|blocked|result|done|correction|correct|notice|routine)\b/i
const QUOTED_HELPER_RE = /^(?:[^'"\r\n]*[\\/])?project-buzz(?:\.cmd)?$/i
const UI_CMD_RE = /^\/(?:buzz-comms:)?buzz-ui(?:\s+.*)?$/
const SEMVER_RE = /^[0-9]+(?:\.[0-9]+)*$/

const unquoted = (command: string): string =>
  command
    .replace(/<<-?\s*(['"]?)(\w+)\1[^\n]*\n[\s\S]*?\n\s*\2(?=\s|$)/g, '')
    .replace(/'([^']*)'|"((?:[^"\\]|\\.)*)"/g, (_full, single?: string, dbl?: string) => {
      const inner = single ?? dbl ?? ''
      return QUOTED_HELPER_RE.test(inner.trim()) ? 'project-buzz' : '""'
    })

export function detectPostPhase(command: string): string | null {
  const match = unquoted(command).match(POST_RE)
  return match?.[1] ? match[1].toLowerCase() : null
}

export function compareSemver(a: string, b: string): number {
  if (!SEMVER_RE.test(a) || !SEMVER_RE.test(b)) return 0
  const pa = a.split('.').map((n) => Number.parseInt(n, 10))
  const pb = b.split('.').map((n) => Number.parseInt(n, 10))
  const len = Math.max(pa.length, pb.length)
  for (let i = 0; i < len; i += 1) {
    const da = pa[i] ?? 0
    const db = pb[i] ?? 0
    if (da !== db) return da - db
  }
  return 0
}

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
  readonly latestSeenVersion: string | null
  readonly counts: ThreadCounts
  readonly threads: readonly ThreadItem[]
  readonly error: string | null
}

export interface MarketplaceInfo {
  readonly name: string
  readonly kind: 'github' | 'local' | 'remote'
  readonly manifestUrl: string | null
  readonly manifestPath: string | null
}

export interface UpdateSnapshot {
  readonly availableVersion: string | null
  readonly source: 'github' | 'local' | 'channel' | null
  readonly marketplace: string
  readonly updating: boolean
  readonly installedPendingReload: boolean
  readonly message: string | null
}

export interface BuzzUiState {
  readonly pluginVersion: string
  readonly helperPath: string
  readonly refreshing: boolean
  readonly checkedAt: string | null
  readonly doctor: DoctorSnapshot | null
  readonly channel: OpenSnapshot | null
  readonly update: UpdateSnapshot | null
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
    update: null,
    lastPost: null,
  }
}

let state: BuzzUiState = emptyState()
let reading = false
let updating = false
let lastUpstreamCheckMs = 0
let lastUpstreamResult: { version: string | null; source: 'github' | 'local' | null; marketplace: string } = {
  version: null,
  source: null,
  marketplace: DEFAULT_MARKETPLACE,
}
let notifiedVersion: string | null = null

function cut(text: string, max: number): string {
  const line = text.replace(/\s+/g, ' ').trim()
  return line.length > max ? `${line.slice(0, max - 1)}…` : line
}

export function extractPluginVersionFromMarketplace(jsonText: string): string | null {
  try {
    const parsed = JSON.parse(jsonText) as {
      metadata?: { version?: unknown }
      plugins?: Array<{ name?: unknown; version?: unknown }>
    }
    if (Array.isArray(parsed.plugins)) {
      const entry = parsed.plugins.find((p) => p && p.name === 'buzz-comms')
      if (typeof entry?.version === 'string' && SEMVER_RE.test(entry.version.trim())) {
        return entry.version.trim()
      }
    }
    if (typeof parsed.metadata?.version === 'string' && SEMVER_RE.test(parsed.metadata.version.trim())) {
      return parsed.metadata.version.trim()
    }
  } catch {
    // Malformed marketplace JSON: fail open.
  }
  return null
}

function githubRepoFromUrl(url: string): string | null {
  const match = url.trim().match(/^https?:\/\/github\.com\/([A-Za-z0-9_.-]+\/[A-Za-z0-9_.-]+?)(?:\.git)?\/?$/i)
  return match?.[1] ?? null
}

export function parseMarketplaceInfo(
  knownJson: string | null,
  installedJson?: string | null,
): MarketplaceInfo | null {
  let marketplaceName = DEFAULT_MARKETPLACE
  if (installedJson) {
    try {
      const parsed = JSON.parse(installedJson) as { plugins?: Record<string, unknown> }
      const keys = Object.keys(parsed.plugins ?? {})
      const hit = keys.find((k) => k.startsWith('buzz-comms@'))
      if (hit) {
        marketplaceName = hit.slice('buzz-comms@'.length) || DEFAULT_MARKETPLACE
      }
    } catch {
      // Fall back to default marketplace name.
    }
  }
  if (!knownJson) return null
  try {
    const known = JSON.parse(knownJson) as Record<
      string,
      {
        source?: { source?: string; repo?: string; url?: string; path?: string }
        installLocation?: string
      }
    >
    const entry = known[marketplaceName] ?? known[DEFAULT_MARKETPLACE]
    const resolvedName = known[marketplaceName]
      ? marketplaceName
      : known[DEFAULT_MARKETPLACE]
        ? DEFAULT_MARKETPLACE
        : marketplaceName
    if (!entry) return null
    const src = entry.source ?? {}
    if (src.source === 'directory') {
      const base = (src.path || entry.installLocation || '').replace(/[\\/]+$/, '')
      return {
        name: resolvedName,
        kind: 'local',
        manifestUrl: null,
        manifestPath: base ? `${base}/.claude-plugin/marketplace.json` : null,
      }
    }
    if (src.source === 'github' && typeof src.repo === 'string' && src.repo.includes('/')) {
      return {
        name: resolvedName,
        kind: 'github',
        manifestUrl: `https://raw.githubusercontent.com/${src.repo}/main/.claude-plugin/marketplace.json`,
        manifestPath: null,
      }
    }
    if (typeof src.url === 'string') {
      const ghRepo = githubRepoFromUrl(src.url)
      if (ghRepo) {
        return {
          name: resolvedName,
          kind: 'github',
          manifestUrl: `https://raw.githubusercontent.com/${ghRepo}/main/.claude-plugin/marketplace.json`,
          manifestPath: null,
        }
      }
    }
    return {
      name: resolvedName,
      kind: 'remote',
      manifestUrl: null,
      manifestPath: null,
    }
  } catch {
    return null
  }
}

export function resolveUpdateSnapshot(
  currentVersion: string,
  upstream: { version: string | null; source: 'github' | 'local' | null; marketplace: string },
  channelLatestVersion: string | null,
  previous: UpdateSnapshot | null,
): UpdateSnapshot | null {
  let bestVersion: string | null = null
  let bestSource: 'github' | 'local' | 'channel' | null = null

  if (upstream.version && compareSemver(upstream.version, currentVersion) > 0) {
    bestVersion = upstream.version
    bestSource = upstream.source
  }
  if (
    channelLatestVersion &&
    compareSemver(channelLatestVersion, currentVersion) > 0 &&
    (!bestVersion || compareSemver(channelLatestVersion, bestVersion) > 0)
  ) {
    bestVersion = channelLatestVersion
    bestSource = 'channel'
  }

  if (!bestVersion && !previous?.updating && !previous?.installedPendingReload) {
    return null
  }
  return {
    availableVersion: bestVersion,
    source: bestSource,
    marketplace: upstream.marketplace || previous?.marketplace || DEFAULT_MARKETPLACE,
    updating: previous?.updating ?? false,
    installedPendingReload: previous?.installedPendingReload ?? false,
    message: previous?.message ?? null,
  }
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
        latest_seen_version?: string | null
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
      const latestSeen =
        typeof out.latest_seen_version === 'string' && SEMVER_RE.test(out.latest_seen_version.trim())
          ? out.latest_seen_version.trim()
          : null
      return {
        ok: true,
        repoId: out.repo_id ?? null,
        latestSeenVersion: latestSeen,
        counts,
        threads,
        error: null,
      }
    } catch {
      return {
        ok: false,
        repoId: null,
        latestSeenVersion: null,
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
      latestSeenVersion: null,
      counts: { active: 0, stale: 0, blocked: 0 },
      threads: [],
      error: 'kein Projektkanal für diesen Ordner',
    }
  }
  if (/No Buzz agent config/.test(message)) {
    return {
      ok: false,
      repoId: null,
      latestSeenVersion: null,
      counts: { active: 0, stale: 0, blocked: 0 },
      threads: [],
      error: 'nicht eingerichtet (/buzz-comms:buzz-setup)',
    }
  }
  if (/relay_membership_required/.test(message)) {
    return {
      ok: false,
      repoId: null,
      latestSeenVersion: null,
      counts: { active: 0, stale: 0, blocked: 0 },
      threads: [],
      error: 'Relay: keine Mitgliedschaft',
    }
  }
  return {
    ok: false,
    repoId: null,
    latestSeenVersion: null,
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
  // Check relay confirmation before `failed`: a chained Bash command can fail
  // on a later step after `project-buzz` already printed `{"accepted":true}`.
  if (/"duplicate"\s*:\s*true/.test(output)) {
    return `${phase} ✗ Update-ID schon benutzt`
  }
  if (/"accepted"\s*:\s*true/.test(output)) {
    return `${phase} ✓ gepostet`
  }
  if (failed) {
    if (/already closed|Ref .* already owned/i.test(output)) {
      return `${phase} ✗ Konflikt (Exit 5)`
    }
    return `${phase} ✗ nicht gepostet`
  }
  return `${phase} ? ohne Bestätigung`
}

// The band colors each part by its own level: green ok, yellow warning, red
// error, dim for plain information. A reachable channel therefore stays green
// while a stale thread or a pending update beside it shows yellow.
export type StatusLevel = 'ok' | 'warning' | 'error' | 'info'

export interface StatusPart {
  readonly text: string
  readonly level: StatusLevel
}

const LEVEL_COLOR = { ok: 'success', warning: 'warning', error: 'error' } as const

function countParts(counts: ThreadCounts): StatusPart[] {
  const parts: StatusPart[] = []
  if (counts.active > 0) parts.push({ text: `${counts.active} aktiv`, level: 'ok' })
  if (counts.blocked > 0) parts.push({ text: `${counts.blocked} blockiert`, level: 'warning' })
  if (counts.stale > 0) parts.push({ text: `${counts.stale} verwaist`, level: 'warning' })
  return parts.length > 0 ? parts : [{ text: 'nichts offen', level: 'ok' }]
}

export function formatCounts(counts: ThreadCounts): string {
  return countParts(counts)
    .map((part) => part.text)
    .join(', ')
}

function receiptLevel(receipt: string): StatusLevel {
  if (receipt.includes('✗')) return 'error'
  if (receipt.includes('✓')) return 'ok'
  return 'warning'
}

export function statusParts(current: BuzzUiState): StatusPart[] {
  const parts: StatusPart[] = []
  const ch = current.channel
  if (!ch) {
    parts.push({ text: 'Buzz: prüft …', level: 'info' })
  } else if (ch.ok) {
    parts.push({ text: `Buzz ✓ ${ch.repoId ?? 'Kanal'}`, level: 'ok' }, ...countParts(ch.counts))
  } else if (ch.error === 'kein Projektkanal für diesen Ordner') {
    parts.push({ text: 'Buzz: kein Projektkanal', level: 'info' })
  } else {
    parts.push({ text: `Buzz ✗ ${ch.error ?? 'Fehler'}`, level: 'error' })
  }

  const hv = current.doctor?.helperVersion
  if (hv && hv !== current.pluginVersion) {
    parts.push({ text: `Helper ${hv} ≠ Plugin ${current.pluginVersion}`, level: 'warning' })
  } else {
    parts.push({ text: `v${current.pluginVersion}`, level: 'info' })
  }

  if (current.update?.installedPendingReload) {
    parts.push({ text: 'Neu laden (/reload-plugins)', level: 'warning' })
  } else if (current.update?.availableVersion) {
    parts.push({ text: `Update ${current.update.availableVersion}`, level: 'warning' })
  }

  if (current.lastPost) {
    parts.push({ text: current.lastPost, level: receiptLevel(current.lastPost) })
  }

  parts.push({ text: '/buzz-ui', level: 'info' })
  return parts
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

export function claudeArgv(host: HelperHost, args: readonly string[]): string[] {
  return host.isWindows ? ['cmd', '/c', 'claude', ...args] : ['claude', ...args]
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

// Redraws the band and the pane. `$.ui.status` is not used: Claude Code draws
// it as a yellow `⚠ <plugin>:` notice, whatever the text says.
function syncUi($: EngineInterface): void {
  $.ui.invalidate('ui.render')
}

async function safeReadFile($: EngineInterface, path: string): Promise<string | null> {
  try {
    if (!(await $.fs.exists(path))) return null
    return await $.fs.read(path)
  } catch {
    return null
  }
}

async function checkUpstream(
  $: EngineInterface,
  host: HelperHost,
  force: boolean,
): Promise<{ version: string | null; source: 'github' | 'local' | null; marketplace: string }> {
  const now = await $.clock.now().catch(() => Date.now())
  if (!force && lastUpstreamCheckMs > 0 && now - lastUpstreamCheckMs < UPSTREAM_CHECK_MS) {
    return lastUpstreamResult
  }
  lastUpstreamCheckMs = now
  if (!host.home) return lastUpstreamResult

  const known = await safeReadFile($, `${host.home}/.claude/plugins/known_marketplaces.json`)
  const installed = await safeReadFile($, `${host.home}/.claude/plugins/installed_plugins.json`)
  const mp = parseMarketplaceInfo(known, installed)
  if (!mp) return lastUpstreamResult

  let version: string | null = null
  let source: 'github' | 'local' | null = null
  if (mp.kind === 'local' && mp.manifestPath) {
    const raw = await safeReadFile($, mp.manifestPath)
    if (raw) {
      version = extractPluginVersionFromMarketplace(raw)
      if (version) source = 'local'
    }
  } else if (mp.kind === 'github' && mp.manifestUrl) {
    try {
      const response = await $.http.fetch(mp.manifestUrl, {
        method: 'GET',
        headers: { accept: 'application/json' },
      })
      if (response.status >= 200 && response.status < 300 && typeof response.body === 'string') {
        version = extractPluginVersionFromMarketplace(response.body)
        if (version) source = 'github'
      }
    } catch {
      // Offline or blocked GitHub: fall back cleanly to channel latest_seen_version.
    }
  }

  lastUpstreamResult = { version, source, marketplace: mp.name }
  return lastUpstreamResult
}

async function runClaudeCli(
  $: EngineInterface,
  host: HelperHost,
  args: readonly string[],
): Promise<{ exitCode: number; stdout: string; stderr: string }> {
  const primary = host.isWindows ? ['claude', ...args] : ['claude', ...args]
  try {
    return await $.process.run(primary, { timeoutMs: UPDATE_TIMEOUT_MS })
  } catch (err) {
    if (!host.isWindows) throw err
    return await $.process.run(claudeArgv(host, args), { timeoutMs: UPDATE_TIMEOUT_MS })
  }
}

async function reloadPlugins($: EngineInterface, installedVersion: string | null): Promise<void> {
  const fallback = installedVersion
    ? `Update auf ${installedVersion} installiert: bitte /reload-plugins eingeben oder Claude Code neu starten.`
    : 'Neu laden geht hier nicht per Knopf: bitte /reload-plugins eingeben oder Claude Code neu starten.'
  try {
    const res = await $.command.run({
      command: 'reload-plugins',
    } as Parameters<typeof $.command.run>[0])
    const text = String((res as { text?: unknown } | undefined)?.text ?? '')
    if (/isn.t available|not available|unknown/i.test(text)) {
      $.ui.toast(fallback)
    }
  } catch {
    $.ui.toast(fallback)
  }
}

async function runPluginUpdate($: EngineInterface, options: PluginOptions): Promise<void> {
  if (updating) return
  const currentUpdate = state.update
  if (!currentUpdate?.availableVersion) return
  updating = true

  const targetVersion = currentUpdate.availableVersion
  const marketplace = currentUpdate.marketplace || DEFAULT_MARKETPLACE
  state = {
    ...state,
    update: {
      ...currentUpdate,
      updating: true,
      message: `Aktualisiere auf ${targetVersion} …`,
    },
  }
  syncUi($)

  try {
    const host = await readHost($)
    if (currentUpdate.source === 'local') {
      state = {
        ...state,
        update: {
          ...currentUpdate,
          updating: false,
          installedPendingReload: true,
          message: 'Lokale Version liegt bereit, lade Plugins neu …',
        },
      }
      syncUi($)
      await reloadPlugins($, targetVersion)
      return
    }

    const mpRun = await runClaudeCli($, host, ['plugin', 'marketplace', 'update', marketplace, '--json'])
    if (mpRun.exitCode !== 0) {
      const errMsg = cut(`${mpRun.stderr}\n${mpRun.stdout}`.trim() || `Exit ${mpRun.exitCode}`, 90)
      state = {
        ...state,
        update: {
          ...currentUpdate,
          updating: false,
          message: `Marketplace-Update fehlgeschlagen: ${errMsg}`,
        },
      }
      syncUi($)
      return
    }

    const pluginRun = await runClaudeCli($, host, [
      'plugin',
      'update',
      `buzz-comms@${marketplace}`,
      '--json',
    ])
    if (pluginRun.exitCode !== 0) {
      const errMsg = cut(`${pluginRun.stderr}\n${pluginRun.stdout}`.trim() || `Exit ${pluginRun.exitCode}`, 90)
      state = {
        ...state,
        update: {
          ...currentUpdate,
          updating: false,
          message: `Plugin-Update fehlgeschlagen: ${errMsg}`,
        },
      }
      syncUi($)
      return
    }

    state = {
      ...state,
      update: {
        ...currentUpdate,
        updating: false,
        installedPendingReload: true,
        message: `Auf ${targetVersion} aktualisiert. Bitte /reload-plugins ausführen oder neu starten.`,
      },
    }
    syncUi($)
    await reloadPlugins($, targetVersion)
    void refresh($, options, false)
  } catch (err) {
    const detail = err instanceof Error ? err.message : 'unbekannter Fehler'
    state = {
      ...state,
      update: {
        ...currentUpdate,
        updating: false,
        message: `Update nicht startbar: ${cut(detail, 80)}`,
      },
    }
    syncUi($)
  } finally {
    updating = false
  }
}

async function refresh(
  $: EngineInterface,
  options: PluginOptions,
  forceUpstream = false,
): Promise<void> {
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
        latestSeenVersion: null,
        counts: { active: 0, stale: 0, blocked: 0 },
        threads: [],
        error: `Helper nicht startbar: ${path}`,
      }
    }

    const upstream = await checkUpstream($, host, forceUpstream)
    const update = resolveUpdateSnapshot(
      state.pluginVersion,
      upstream,
      channel.latestSeenVersion,
      state.update,
    )

    state = {
      ...state,
      refreshing: false,
      checkedAt: nowHHMM(),
      doctor,
      channel,
      update,
    }
    syncUi($)

    if (
      update?.availableVersion &&
      !update.installedPendingReload &&
      notifiedVersion !== update.availableVersion
    ) {
      notifiedVersion = update.availableVersion
      $.ui.toast(
        `buzz-comms ${update.availableVersion} verfügbar (aktuell ${state.pluginVersion}). Öffne /buzz-ui zum Aktualisieren.`,
      )
    }
  } finally {
    reading = false
  }
}

function outputOf(ran: { result?: unknown; text?: string }): string {
  if (typeof ran.result === 'string') return ran.result.trim()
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

function updateSourceLabel(source: UpdateSnapshot['source']): string {
  if (source === 'github') return 'GitHub-Marketplace'
  if (source === 'local') return 'lokaler Klon'
  if (source === 'channel') return 'im Buzz-Kanal aktiv'
  return 'Upstream'
}

export const register: Register = (on, options) => {
  on('session.start', async ($, e, next) => {
    const started = await next(e)
    state = emptyState()
    lastUpstreamCheckMs = 0
    lastUpstreamResult = { version: null, source: null, marketplace: DEFAULT_MARKETPLACE }
    notifiedVersion = null
    updating = false
    // Up to 0.39.0 the state was a pinned status notice; a plugin reload
    // would otherwise leave that last notice standing beside the band.
    $.ui.status(undefined)
    syncUi($)
    void refresh($, options, true)
    $.clock.every(REFRESH_MS, () => void refresh($, options, false))
    return started
  }).catch(($, e, next) => next(e))

  on('classic.CwdChanged', async ($, e, next) => {
    const ran = await next(e)
    state = { ...state, lastPost: null }
    void refresh($, options, false)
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
      void refresh($, options, true)
      return { drop: '' }
    }
    return next(e)
  }).catch(($, e, next) => next(e))

  on('tool.call', { tool: 'Bash' }, async ($, e, next) => {
    const phase = detectPostPhase(e.command)
    if (!phase) return next(e)
    const ran = await next(e)
    const failed = ran.deny !== undefined || Boolean(ran.isError)
    const receipt = parsePostReceipt(phase, failed, outputOf(ran))
    state = { ...state, lastPost: receipt }
    syncUi($)
    if (receipt.includes('✓')) {
      void refresh($, options, false)
    }
    return ran
  }).catch(($, e, next) => next(e))

  on('ui.render', { component: 'AbovePrompt' }, ($, e, next) => {
    if (e.props.hasSurvey) return next(e)
    const { Text } = $.ui.resolve(e)
    const children: RenderElement[] = []
    statusParts(state).forEach((part, index) => {
      if (index > 0) children.push(Text({ dimColor: true, children: ' · ' }))
      children.push(
        part.level === 'info'
          ? Text({ dimColor: true, children: part.text })
          : Text({ color: LEVEL_COLOR[part.level], children: part.text }),
      )
    })
    return Text({ wrap: 'truncate-end', children })
  }).catch(($, e, next) => next(e))

  on('ui.render', { component: 'Pane' }, ($, e) => {
    const { Box, Text, Button } = $.ui.resolve(e)
    const doc = state.doctor
    const ch = state.channel
    const up = state.update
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
    ]

    if (up?.availableVersion || up?.message) {
      const headline = up.availableVersion
        ? `Update verfügbar: buzz-comms ${up.availableVersion} (${updateSourceLabel(up.source)})`
        : 'Plugin-Update'
      rows.push(Text({ bold: true, children: up.message ? `${headline} · ${up.message}` : headline }))
    }

    rows.push(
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
    )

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

    const buttons = []
    if (up?.availableVersion && !up.updating && !up.installedPendingReload) {
      buttons.push(
        Button({
          key: 'update-plugin',
          onPress: () => {
            void runPluginUpdate($, options)
          },
          children:
            up.source === 'local'
              ? `Neu laden (${up.availableVersion})`
              : `Auf ${up.availableVersion} aktualisieren`,
        }),
      )
    }
    buttons.push(
      Button({
        key: 'refresh',
        onPress: () => {
          void refresh($, options, true)
        },
        children: 'Aktualisieren',
      }),
      Button({
        key: 'close',
        onPress: () => {
          void $.ui.close({ id: PANE_ID })
        },
        children: 'Schließen',
      }),
    )

    rows.push(
      Box({
        flexDirection: 'row',
        gap: 2,
        children: buttons,
      }),
    )

    return Box({
      flexDirection: 'column',
      gap: 1,
      children: rows,
    })
  })
}
