import type { EngineInterface, PluginOptions, Register } from 'claude-code'

// Paths compare in one form: forward slashes, no doubled slashes, lower case, /c/... as c:/...
const slashes = (p: unknown) => String(p ?? '').trim().replace(/\\/g, '/').replace(/\/{2,}/g, '/')
const norm = (p: unknown) => slashes(p).replace(/^\/([a-z])\//i, '$1:/').replace(/(.)\/$/, '$1').toLowerCase()
// A whole command line in the same form, so a banned root is found wherever it is written in it.
const normCommand = (c: string) => slashes(c).replace(/(^|[^a-z0-9])\/([a-z])\//gi, '$1$2:/').toLowerCase()
const escapeRegex = (s: string) => s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')

// A list option arrives as an array; a hand-edited settings.json may hold one comma-separated string.
const list = (v: unknown): string[] => (Array.isArray(v) ? v : typeof v === 'string' ? v.split(/[,\n]/) : [])
  .map(s => String(s).trim()).filter(Boolean)
const flag = (v: unknown, fallback: boolean) => (typeof v === 'boolean' ? v : fallback)

const MUTATING_GIT = new Set(['add', 'am', 'apply', 'checkout', 'cherry-pick', 'clean', 'commit', 'merge', 'mv', 'pull',
  'rebase', 'reset', 'restore', 'revert', 'rm', 'stash', 'switch'])
const NOT_TEXT = /\.(png|jpe?g|gif|webp|bmp|ico|pdf|ipynb)$/i

const KILL_BY_NAME = /\bpkill\b|\bkillall\b|\btaskkill\b[^;&|\n]*\/+im\b|\bstop-process\b[^;&|\n]*-name\b/i
const NO_VERIFY = /\bgit\b[^;&|\n]*\s--no-verify\b/

type Config = {
  forcePush: boolean
  protectedPush: boolean
  protectedBranch: RegExp | undefined
  noVerify: boolean
  killByName: boolean
  bannedRoots: string[]
  bannedInCommand: RegExp[]
  sharedCheckout: boolean
  sharedDiscard: boolean
  addAll: boolean
  stash: boolean
  sharedRoot: string
  readLimitBytes: number
}

function readConfig(options: PluginOptions): Config {
  const bannedRoots = list(options.banned_paths).map(norm).filter(Boolean)
  const branches = list(options.protected_branches).map(escapeRegex)
  const limit = Number(options.read_limit_bytes)

  return {
    forcePush: flag(options.guard_force_push, true),
    protectedPush: flag(options.guard_protected_branches, true),
    protectedBranch: branches.length ? new RegExp(`(^|:)(refs/heads/)?(${branches.join('|')})$`) : undefined,
    noVerify: flag(options.guard_no_verify, true),
    killByName: flag(options.guard_kill_by_name, true),
    bannedRoots,
    bannedInCommand: bannedRoots.map(root => new RegExp(`(^|[^a-z0-9_.-])${escapeRegex(root)}(?=[/'"\\s;&|)]|$)`)),
    sharedCheckout: flag(options.guard_shared_checkout, false),
    sharedDiscard: flag(options.guard_shared_discard, false),
    addAll: flag(options.guard_add_all, false),
    stash: flag(options.guard_stash, false),
    sharedRoot: norm(options.shared_checkout_root),
    readLimitBytes: Number.isFinite(limit) && limit > 0 ? limit : 0,
  }
}

// An option's value: one shell word, where a quoted part may hold spaces (`user.name='A B'`,
// `credential.helper='!gh auth git-credential'`, `"C:/my repo"`). `\S+` is the fallback for an unclosed quote.
const VALUE = String.raw`(?:(?:[^\s'"]|'[^']*'|"[^"]*")+|\S+)`

// Global options between `git` and the verb: `-C <dir>` and `-c <key=value>`, the long options that take a separate
// value (`--namespace x`, `--git-dir x`), and any other short or long option (`-P`, `--no-pager`, `--git-dir=<dir>`).
// Every value is a VALUE, so a quoted value with a space does not end the options early. No capture groups, so it can
// sit inside other patterns.
const GIT_OPTIONS =
  String.raw`(?:\s+(?:-[Cc]\s+${VALUE}|--(?:namespace|attr-source|config-env|git-dir|work-tree)\s+${VALUE}|-[A-Za-z]|--[a-z][\w-]*(?:=${VALUE})?))*`

// Each `git push` in a command: refused when it forces, or names a protected branch as a target.
function pushProblem(command: string, cfg: Config): string | undefined {
  for (const m of command.matchAll(new RegExp(String.raw`\bgit\b${GIT_OPTIONS}\s+push\b([^;&|\n]*)`, 'g'))) {
    const words = (m[1] ?? '').trim().split(/\s+/).filter(Boolean)
    if (cfg.forcePush && words.some(w => /^(--force|--force-with-lease(=.*)?|--force-if-includes|-[a-zA-Z]*f[a-zA-Z]*)$/.test(w))) {
      return 'a force-push'
    }
    const refspecs = words.filter(w => !w.startsWith('-')).slice(1)
    if (cfg.forcePush && refspecs.some(r => r.startsWith('+'))) {
      return 'a force-push (+refspec)'
    }
    if (cfg.protectedPush && cfg.protectedBranch && refspecs.some(r => cfg.protectedBranch!.test(r))) {
      return 'a push to a protected branch'
    }
  }
  return undefined
}

// A plain git checkout is shared; a linked worktree is not. Walks up from the path to the nearest `.git`:
// a directory means a plain checkout, a file means a linked worktree. With a root set, only the root and paths under it count.
async function isSharedCheckout($: EngineInterface, path: unknown, cfg: Config): Promise<boolean> {
  const n = norm(path)
  if (!/^([a-z]:)?\//.test(n)) {
    return false // relative: the working directory is unknown here
  }
  if (cfg.sharedRoot && n !== cfg.sharedRoot && !n.startsWith(`${cfg.sharedRoot}/`)) {
    return false
  }
  let dir = slashes(path).replace(/^\/([a-z])\//i, '$1:/').replace(/(.)\/$/, '$1')
  for (let i = 0; i < 40 && dir; i++) {
    const git = await $.fs.stat(`${dir}/.git`).catch(() => undefined)
    if (git) {
      return git.kind === 'dir'
    }
    const up = dir.replace(/\/[^/]*$/, '')
    if (up === dir || !up || /^[a-z]:$/i.test(up)) {
      break
    }
    dir = up
  }

  return false
}

// `git -C <shared checkout> <mutating command>` or `cd <shared checkout> && git <mutating command>`. gitCommands reads
// global options around `-C`, a quoted folder and an earlier `cd`. The two patterns after it stay for a git command
// inside another command's text, such as `bash -c "git -C <dir> commit"`, which gitCommands does not see.
async function sharedGitMutation($: EngineInterface, command: string, cfg: Config): Promise<string | undefined> {
  const found = [
    ...gitCommands(command).map(c => [c.dir, c.verb] as const),
    ...[...command.matchAll(/\bgit\s+-C\s+["']?([^\s"']+)["']?\s+([a-z-]+)/g)].map(m => [m[1] ?? '', m[2] ?? ''] as const),
    ...[...command.matchAll(/\bcd\s+["']?([^\s"';&|]+)["']?\s*(?:&&|;)\s*git\s+([a-z-]+)/g)].map(m => [m[1] ?? '', m[2] ?? ''] as const),
  ]
  for (const [dir, verb] of found) {
    if (MUTATING_GIT.has(verb) && await isSharedCheckout($, `${dir}/`, cfg)) {
      return `git ${verb} in ${dir}`
    }
  }
  return undefined
}

// `git clean` forced without a dry run: -f in any short group or --force, and no -n or --dry-run.
function cleanIsForced(args: string[]): boolean {
  let force = false
  let dry = false
  for (const t of args) {
    if (t === '--force') {
      force = true
    } else if (t === '--dry-run') {
      dry = true
    } else if (/^-[A-Za-z]+$/.test(t)) {
      force ||= t.slice(1).includes('f')
      dry ||= t.slice(1).includes('n')
    }
  }
  return force && !dry
}

// A pathspec that names the whole tree: `.`, `./`, `:/` or `:/.`.
const wholeTree = (args: string[]) => args.some(a => a === '.' || a === './' || a === ':/' || a === ':/.')
// The options of a git verb: the arguments before `--`. A path after `--` may start with `-`.
const optionsOf = (args: string[]) => (args.includes('--') ? args.slice(0, args.indexOf('--')) : args)
// A short-option group with this letter (`-f`, `-qf`), never a long option, a value or a path after `--`.
const shortFlag = (args: string[], letter: string) =>
  optionsOf(args).some(a => /^-[A-Za-z]+$/.test(a) && a.slice(1).includes(letter))
// A long option before `--`.
const longFlag = (args: string[], ...names: string[]) => optionsOf(args).some(a => names.includes(a))

// What a git verb with these arguments throws away, or undefined: reset --hard, a forced clean, checkout or restore of
// the whole tree (`.`, `-- .`, `<tree> -- .`, `./`, `:/`; restore not `--staged` alone), and a forced branch switch
// (`checkout -f`, `switch -f`, `switch --discard-changes`), which drops every uncommitted change in the tree.
function discardOf(verb: string, args: string[]): string | undefined {
  if (verb === 'reset') {
    return args.includes('--hard') ? 'git reset --hard' : undefined
  }
  if (verb === 'clean') {
    return cleanIsForced(args) ? 'git clean -f' : undefined
  }
  if (verb === 'checkout') {
    if (longFlag(args, '--force') || shortFlag(args, 'f')) {
      return 'git checkout -f'
    }
    return wholeTree(args) ? 'git checkout .' : undefined
  }
  if (verb === 'switch') {
    return longFlag(args, '--force', '--discard-changes') || shortFlag(args, 'f') ? 'git switch -f' : undefined
  }
  if (verb === 'restore' && wholeTree(args)) {
    const staged = args.includes('--staged') || args.some(a => /^-[A-Za-z]*S[A-Za-z]*$/.test(a))
    const worktree = args.includes('--worktree') || args.some(a => /^-[A-Za-z]*W[A-Za-z]*$/.test(a))
    return !staged || worktree ? 'git restore .' : undefined
  }
  return undefined
}

// One git command: the global options (see GIT_OPTIONS), the verb and its arguments. An `env` prefix and variable
// assignments (`GIT_SSH_COMMAND='ssh -i k'`) are skipped. The verb starts with a letter, so an option is never read as
// the verb.
const GIT_SEGMENT = new RegExp(
  String.raw`^\s*(?:env\s+)?(?:[A-Za-z_]\w*=(?:${VALUE})?\s+)*(?:timeout\s+\d+\s+)?(?:\S*\/)?git(?:\.exe)?(${GIT_OPTIONS})\s+([a-z][a-z-]*)\b([\s\S]*)$`,
)

// The start of a heredoc (`<<EOF`, `<<-'EOF'`), not a here-string (`<<<`), and a command that runs its input.
const HEREDOC = /^<<-?[ \t]*(['"]?)([A-Za-z_]\w*)\1/
const SHELL = /^\s*(?:\S*\/)?(?:bash|sh|zsh|ssh)\b/

// A command line cut at `&&`, `||`, `;`, `|` and newlines outside quotes, so a separator inside a quoted value
// (`-c credential.helper='!f() { echo x; }; f'`) does not cut its git command in two. Comments are dropped, and so is
// heredoc text, unless a shell reads it (`bash <<EOF`).
function quotedSegments(command: string): string[] {
  const segments: string[] = []
  let seg = ''
  let quote = ''
  let ends: RegExp[] = [] // the closing lines of the heredocs opened on this line
  for (let i = 0; i < command.length; i++) {
    const ch = command[i] ?? ''
    // A heredoc in double quotes counts too: `-m "$(cat <<'EOF'`.
    const heredoc = ch === '<' && quote !== "'" && command[i - 1] !== '<' ? HEREDOC.exec(command.slice(i, i + 80)) : null
    if (heredoc) {
      if (!SHELL.test(seg)) {
        ends.push(new RegExp(String.raw`\n\t*${heredoc[2]}(?=\r?\n|$)`, 'g'))
      }
      seg += heredoc[0]
      i += heredoc[0].length - 1
      continue
    }
    if (ch === '\n' && ends.length) {
      for (const end of ends) {
        end.lastIndex = i
        const m = end.exec(command)
        i = m ? m.index + m[0].length : i // no closing line: read on as usual
      }
      ends = []
      i-- // the loop goes on at the newline after the last closing line
      continue
    }
    if (!quote && ch === '#' && /^$|[\s;&|(]/.test(command[i - 1] ?? '')) {
      const eol = command.indexOf('\n', i)
      i = (eol < 0 ? command.length : eol) - 1
      continue
    }
    if (quote) {
      quote = ch === quote ? '' : quote
    } else if (ch === '"' || ch === "'") {
      quote = ch
    } else if (command.startsWith('&&', i) || command.startsWith('||', i)) {
      segments.push(seg)
      seg = ''
      i++
      continue
    } else if (ch === ';' || ch === '|' || ch === '\n') {
      segments.push(seg)
      seg = ''
      continue
    }
    seg += ch
  }
  segments.push(seg)
  return segments
}

// Each git command in a command line with the folder it runs in: the `git -C` path, else the folder of an earlier `cd`
// in the same line. The event carries no working directory, so a bare git command with neither is skipped. So is one
// with --git-dir or --work-tree. The line is read twice: cut at every separator, and cut only outside quotes. The
// first misses a git command whose quoted value holds a `;`. The second misses every command after an unclosed quote,
// such as an apostrophe in heredoc text, so neither replaces the other.
function gitCommands(command: string): { dir: string; verb: string; args: string[] }[] {
  const found: { dir: string; verb: string; args: string[] }[] = []
  for (const segments of [command.split(/&&|\|\||[;|\n]/), quotedSegments(command)]) {
    let cd: string | undefined
    for (const seg of segments.filter(s => s.trim())) {
      const change = /^\s*cd\s+(?:--\s+)?(?:"([^"]*)"|'([^']*)'|(\S+))\s*$/.exec(seg)
      if (change) {
        cd = change[1] ?? change[2] ?? change[3]
        continue
      }
      const m = GIT_SEGMENT.exec(seg)
      if (!m) {
        continue
      }
      const [, options = '', verb = '', rest = ''] = m
      if (/--(git-dir|work-tree)\b/.test(options + rest)) {
        continue
      }
      const named = /-C\s+(?:"([^"]*)"|'([^']*)'|(\S+))/.exec(options)
      const dir = named ? (named[1] ?? named[2] ?? named[3]) : cd
      if (dir) {
        found.push({ dir, verb, args: rest.trim().split(/\s+/).filter(Boolean) })
      }
    }
  }
  return found
}

// A git command that throws away uncommitted work in a shared checkout, or undefined. A directory this cannot resolve
// ($VAR, ~, `cd -`, a relative path) is let through, never guessed.
async function sharedDiscard($: EngineInterface, command: string, cfg: Config): Promise<string | undefined> {
  for (const { dir, verb, args } of gitCommands(command)) {
    const what = discardOf(verb, args)
    if (what && await isSharedCheckout($, `${dir}/`, cfg)) {
      return `${what} in ${dir}`
    }
  }
  return undefined
}

// `git add -A` or a stash, in any folder. These two read the line cut only outside quotes: a commit message that names
// either command is not refused. One inside another command's text (`bash -c "git stash"`), or right after `(`,
// `then`, `do` or a single `&`, is not caught.
function sweepProblem(command: string, cfg: Config): string | undefined {
  for (const seg of quotedSegments(command)) {
    const m = GIT_SEGMENT.exec(seg)
    if (!m) {
      continue
    }
    const verb = m[2] ?? ''
    const args = (m[3] ?? '').trim().split(/\s+/).filter(Boolean)
    if (cfg.addAll && verb === 'add' && (longFlag(args, '--all') || shortFlag(args, 'A'))) {
      return 'git add -A stages every change in the tree, other sessions\' files included. Stage the files you changed, by name.'
    }
    if (cfg.stash && verb === 'stash' && args[0] !== 'list' && args[0] !== 'show') {
      return 'git stash can move or restore another session\'s uncommitted work, because every worktree shares one stash. ' +
        'Commit to your own branch instead.'
    }
  }
  return undefined
}

export const register: Register = (on, options) => {
  const cfg = readConfig(options)

  on('tool.call', async ($, e, next) => {
    const input = e as unknown as Record<string, unknown>
    const isSubagent = Boolean(e.agentId)
    const command = e.tool === 'Bash' || e.tool === 'PowerShell' ? String(input.command ?? '') : ''
    const path = input.file_path ?? input.notebook_path ?? input.path
    // A refused command runs none of its parts. An agent that is not told so re-runs only the refused part and
    // commits without the edits that stood before it in the same command.
    const deny = (why: string) => ({
      deny: `subagent-fence: ${why}${command ? ' Nothing in this command ran: if it also edited files, run those edits again.' : ''}`,
    })

    // Everywhere, the main session included.
    if (cfg.bannedRoots.length) {
      const n = norm(path)
      const hit = cfg.bannedRoots.some(root => n === root || n.startsWith(`${root}/`))
        || (command && cfg.bannedInCommand.some(re => re.test(normCommand(command))))
      if (hit) {
        return deny('that path is on the banned list (the banned_paths option). Never read, write or enter it.')
      }
    }
    if (command) {
      const push = pushProblem(command, cfg)
      if (push) {
        return deny(`${push} is never allowed here. Push a feature branch and open a PR; never force-push.`)
      }
      if (cfg.noVerify && NO_VERIFY.test(command)) {
        return deny('--no-verify bypasses the hooks, which is never allowed. Fix what the hook reports instead.')
      }
      if (cfg.killByName && KILL_BY_NAME.test(command)) {
        return deny('killing processes by name can kill other sessions\' processes. Kill by PID only.')
      }
      const sweep = cfg.addAll || cfg.stash ? sweepProblem(command, cfg) : undefined
      if (sweep) {
        return deny(sweep)
      }
      const discard = cfg.sharedDiscard ? await sharedDiscard($, command, cfg) : undefined
      if (discard) {
        return deny(`${discard} throws away uncommitted work, and other sessions keep theirs in a shared checkout. Work in your own worktree.`)
      }
    }

    if (isSubagent) {
      if (cfg.sharedCheckout) {
        if ((e.tool === 'Edit' || e.tool === 'Write' || e.tool === 'NotebookEdit') && await isSharedCheckout($, path, cfg)) {
          return deny(`${String(path)} is in a shared checkout. Edit only inside your own worktree; never the main checkout.`)
        }
        const mutation = command ? await sharedGitMutation($, command, cfg) : undefined
        if (mutation) {
          return deny(`${mutation} changes a shared checkout. Run git only inside your own worktree.`)
        }
      }
      if (cfg.readLimitBytes && e.tool === 'Read' && input.limit === undefined && !NOT_TEXT.test(String(path ?? ''))) {
        const size = await $.fs.stat(String(path)).then(s => (s.kind === 'file' ? s.size : 0)).catch(() => 0)
        if (size > cfg.readLimitBytes) {
          return deny(
            `${String(path)} is ${Math.round(size / 1000)} KB. Read it by offset and limit (150 lines or fewer): ` +
            'find the line with grep -n first, then read that window.')
        }
      }
    }

    return next(e)
  }).catch(($, e, next) => next(e)) // if the fence itself fails, the call goes ahead
}
