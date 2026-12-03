import type { EngineInterface, PluginOptions, Register, RenderElement } from 'claude-code'

// Shows whether this folder reaches its Buzz project channel. The line reads
// the channel through the helper's `open`, the same read an agent makes before
// it starts work, so a green line means that read works from here and now.
// After each publish it adds whether the relay accepted that post. Its hooks
// never block anything: a failing hook passes the event on unchanged.
//
// The line is drawn into the terminal's status line under the prompt, below
// the person's own `statusLine` output. `$.ui.status` is not used: Claude Code
// draws it as a yellow `⚠ <plugin>:` notice, whatever the text says.

const DEFAULT_HELPER = '.config/buzz-agent/bin/project-buzz'
const REFRESH_MS = 15 * 60 * 1000
const READ_TIMEOUT_MS = 30 * 1000
// `correct` is the public helper's name, `correction` the owner pilot's.
const POST = /(?:^|[\s;&|(])(?:\S*\/)?project-buzz\s+(start|progress|blocked|result|correction|correct)\b/

// Only a real call counts, not a mention inside a heredoc or a quoted string.
const unquoted = (command: string) =>
  command
    .replace(/<<-?\s*(['"]?)(\w+)\1[^\n]*\n[\s\S]*?\n\s*\2(?=\s|$)/g, '')
    .replace(/'[^']*'|"(?:[^"\\]|\\.)*"/g, '""')

// Module state starts over on a reload, which runs session.start again.
let link = 'Buzz: prüft …'
let post: string | undefined
let reading = false

export function describe(exitCode: number, stdout: string, stderr: string): string {
  if (exitCode === 0) {
    try {
      const out = JSON.parse(stdout) as { repo_id?: string; open?: unknown[] }
      const open = Array.isArray(out.open) ? out.open.length : 0
      const threads = open === 0 ? 'nichts offen' : open === 1 ? '1 Thread offen' : `${open} Threads offen`
      return `Buzz ✓ ${out.repo_id ?? 'Kanal'} · ${threads}`
    } catch {
      return 'Buzz ✗ Antwort des Helpers nicht lesbar'
    }
  }
  const message = `${stderr}\n${stdout}`.trim()
  if (/No Buzz project channel registered/.test(message)) return 'Buzz: kein Projektkanal für diesen Ordner'
  if (/No Buzz agent config/.test(message)) return 'Buzz ✗ nicht eingerichtet, /buzz-comms:buzz-setup'
  if (/relay_membership_required/.test(message)) return 'Buzz ✗ Relay: keine Mitgliedschaft'
  const first = message.split('\n')[0] ?? ''
  return `Buzz ✗ ${first.length > 70 ? `${first.slice(0, 69)}…` : first || `Exit ${exitCode}`}`
}

// The helper prints its receipt as JSON. A reused update ID exits 0 with
// `"duplicate": true` and posts nothing new, so the exit code alone would
// report a post that never happened.
export function posted(phase: string, failed: boolean, output: string): string {
  if (failed) return `${phase} ✗ nicht gepostet`
  if (/"duplicate"\s*:\s*true/.test(output)) return `${phase} ✗ Update-ID schon benutzt, nichts gepostet`
  if (/"accepted"\s*:\s*true/.test(output)) return `${phase} ✓ gepostet`
  return `${phase} ? ohne Bestätigung des Relays`
}

export type Level = 'ok' | 'warning' | 'error' | 'info'

// Green for a read channel or an accepted post, red for a failure, yellow for
// a post the relay did not confirm, dim while reading or without a channel.
export function levelOf(part: string): Level {
  if (part.includes('✗')) return 'error'
  if (part.includes('✓')) return 'ok'
  if (part.includes('?')) return 'warning'
  return 'info'
}

const COLOR = { ok: 'success', warning: 'warning', error: 'error' } as const

function show($: EngineInterface) {
  $.ui.invalidate('ui.render')
}

// The helper installs under Python's `Path.home()`: USERPROFILE on Windows,
// where HOME is usually unset, and HOME everywhere else. `$.process.run`
// starts argv without a shell, and Windows executes neither a shebang nor an
// extensionless file, so the helper runs through `python` there.
async function helper($: EngineInterface, options: PluginOptions): Promise<{ path: string; argv: string[] }> {
  let isWindows = false
  try {
    isWindows = (await $.session.info()).platform === 'windows'
  } catch {
    // Unknown platform: keep the POSIX call.
  }
  const home = isWindows
    ? (await $.env.get('USERPROFILE')) || (await $.env.get('HOME')) || ''
    : (await $.env.get('HOME')) ?? ''
  const configured = typeof options.helper === 'string' ? options.helper.trim() : ''
  const path = configured
    ? configured.startsWith('~/') ? `${home}/${configured.slice(2)}` : configured
    : `${home}/${DEFAULT_HELPER}`
  return { path, argv: isWindows ? ['python', path] : [path] }
}

async function refresh($: EngineInterface, options: PluginOptions) {
  if (reading) return
  reading = true
  try {
    const { path, argv } = await helper($, options)
    try {
      const ran = await $.process.run([...argv, 'open'], { timeoutMs: READ_TIMEOUT_MS })
      link = describe(ran.exitCode, ran.stdout, ran.stderr)
    } catch {
      link = `Buzz ✗ Helper nicht startbar oder zu langsam: ${path}`
    }
    show($)
  } finally {
    reading = false
  }
}

function outputOf(ran: { result?: unknown; text?: string }): string {
  const result = ran.result as { stdout?: unknown } | undefined
  return typeof result?.stdout === 'string' ? result.stdout : ran.text ?? ''
}

export const register: Register = (on, options) => {
  on('session.start', async ($, e, next) => {
    const started = await next(e)
    // Up to 0.1.1 the line was a pinned status notice; a plugin reload would
    // otherwise leave that last notice standing beside the new line.
    $.ui.status(undefined)
    show($)
    void refresh($, options)
    $.clock.every(REFRESH_MS, () => void refresh($, options))
    return started
  })

  on('classic.CwdChanged', async ($, e, next) => {
    const ran = await next(e)
    post = undefined
    void refresh($, options)
    return ran
  }).catch(($, e, next) => next(e))

  on('tool.call', { tool: 'Bash' }, async ($, e, next) => {
    const phase = unquoted(e.command).match(POST)?.[1]
    if (!phase) return next(e)
    const ran = await next(e)
    const failed = ran.deny !== undefined || Boolean(ran.isError)
    post = posted(phase, failed, failed ? '' : outputOf(ran))
    show($)
    return ran
  }).catch(($, e, next) => next(e))

  on('ui.render', { component: 'StatusLine' }, async ($, e, next) => {
    const own = await next(e)
    const { Box, Text } = $.ui.resolve(e)
    const children: RenderElement[] = []
    ;(post ? [link, post] : [link]).forEach((part, index) => {
      if (index > 0) children.push(Text({ dimColor: true, children: ' · ' }))
      const level = levelOf(part)
      children.push(
        level === 'info' ? Text({ dimColor: true, children: part }) : Text({ color: COLOR[level], children: part }),
      )
    })
    return Box({ flexDirection: 'column', children: [own, Text({ wrap: 'truncate-end', children })] })
  }).catch(($, e, next) => next(e))
}
