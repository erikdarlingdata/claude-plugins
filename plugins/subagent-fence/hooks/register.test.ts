import type { On } from 'claude-code'
import type { Engine } from 'claude-code/testing'
import { expect, test } from 'claude-code/testing'

// A small file system for the engine's side: a path ending in "/.git" is a directory in a plain checkout
// (/repo, /w/app, "/my repo") and a file in a linked worktree (/w/app/.claude/worktrees/a1). A file's name says its size:
// "big" is 90 KB, anything else 1 KB. Every other path does not exist.
const plainCheckouts = ['c:/repo', 'c:/w/app', 'c:/my repo']
const linkedWorktrees = ['c:/w/app/.claude/worktrees/a1']
const engine = (on: On) => {
  on('tool.call', async () => ({ result: 'ok', text: 'ok' }) as never)
  on('fs.stat', async (_$, e) => {
    // On macOS and Linux a drive-letter path is not absolute, so the engine hands it over resolved against the plugin
    // folder (<root>/C:/x). Dropping everything before the drive letter keeps these Windows fixtures valid there too.
    const path = String((e as { path: string }).path).replace(/\\/g, '/').toLowerCase().replace(/^.*\/(?=[a-z]:\/)/, '')
    const kind = path.endsWith('/.git')
      ? (plainCheckouts.includes(path.slice(0, -5)) ? 'dir' : linkedWorktrees.includes(path.slice(0, -5)) ? 'file' : undefined)
      : path.includes('big') || path.includes('small') || path.includes('x.cs') ? 'file' : undefined
    if (!kind) {
      throw new Error(`ENOENT ${path}`)
    }
    return { value: { kind, size: path.includes('big') ? 90000 : 1000, mtimeMs: 0, isLink: false } } as never
  })
}
const run = async ($: Engine, input: Record<string, unknown>, agentId?: string) =>
  (await $.tool.call({ tool_use_id: 'u', ...(agentId ? { agentId } : {}), ...input } as never)).deny
const bash = (command: string) => ({ tool: 'Bash', command })

test('force-pushes and pushes to protected branches are refused for everyone; feature pushes are not', async ($, on) => {
  engine(on)
  for (const c of ['git push --force', 'git push -f origin fix/1', 'git push origin +fix/1', 'git push --force-with-lease origin fix/1']) {
    expect(await run($, bash(c))).toMatch(/force-push/)
  }
  // A global option before `push` does not hide the force.
  for (const c of [
    'git --no-pager push --force',
    'git -c x=y push -f origin fix/1',
    'git -P -C C:/repo push --force origin fix/1',
    'git -C "C:/my repo" push -f origin fix/1',
    'git --namespace x push --force origin fix/1',
  ]) {
    expect(await run($, bash(c))).toMatch(/force-push/)
  }
  // A quoted option value with a space or a `;` in it does not hide the verb.
  for (const c of [
    "git -c credential.helper='!~/.local/bin/gh auth git-credential' push --force origin fix/1",
    'git -c "credential.helper=!gh auth git-credential" push -f origin fix/1',
    "git -c core.sshCommand='ssh -i k' -C C:/repo push --force origin fix/1",
    "git -c credential.helper='!f() { echo x; }; f' push --force origin fix/1",
    'git --git-dir="C:/my repo/.git" push --force origin fix/1',
  ]) {
    expect(await run($, bash(c))).toMatch(/force-push/)
  }
  expect(await run($, bash("git -c credential.helper='!gh auth git-credential' push origin main"))).toMatch(/protected branch/)
  expect(await run($, bash("git -c credential.helper='!gh auth git-credential' push -u origin fix/1"), 'a1')).toBeUndefined()
  expect(await run($, bash('git --no-pager push origin main'))).toMatch(/protected branch/)
  expect(await run($, bash('git --no-pager log --grep push -5'))).toBeUndefined()
  for (const c of ['git -C C:/repo push origin HEAD:dev', 'git push origin main', 'git status && git push origin dev', 'git push origin master']) {
    expect(await run($, bash(c))).toMatch(/protected branch/)
  }
  for (const c of ['git push -u origin feature/5299-dev-fix', 'git push origin --delete feature/old', 'git push origin feature/main-thing']) {
    expect(await run($, bash(c), 'a1')).toBeUndefined()
  }
})

test('a refused command says that none of it ran; a refused file edit does not', { options: { guard_shared_checkout: true } }, async ($, on) => {
  engine(on)
  expect(await run($, bash('python edit.py && git push --force'))).toMatch(/Nothing in this command ran/)
  const edit = await run($, { tool: 'Edit', file_path: 'C:/w/app/x.cs', old_string: 'a', new_string: 'b' }, 'a1')
  expect(edit).toMatch(/shared checkout/)
  expect(edit).not.toMatch(/Nothing in this command ran/)
})

test('protected_branches changes which branches a push may not target', { options: { protected_branches: ['release'] } }, async ($, on) => {
  engine(on)
  expect(await run($, bash('git push origin main'))).toBeUndefined()
  expect(await run($, bash('git push origin release'))).toMatch(/protected branch/)
  expect(await run($, bash('git push origin HEAD:refs/heads/release'))).toMatch(/protected branch/)
  expect(await run($, bash('git push origin dev'))).toBeUndefined()
})

test('guard_force_push off lets a force-push through; the branch guard still holds', { options: { guard_force_push: false } }, async ($, on) => {
  engine(on)
  expect(await run($, bash('git push --force origin fix/1'))).toBeUndefined()
  expect(await run($, bash('git push --force origin main'))).toMatch(/protected branch/)
})

test('guard_protected_branches off lets a push to main through; a force-push is still refused', { options: { guard_protected_branches: false } }, async ($, on) => {
  engine(on)
  expect(await run($, bash('git push origin main'))).toBeUndefined()
  expect(await run($, bash('git push -f origin main'))).toMatch(/force-push/)
})

test('--no-verify and kills by name are refused; kills by PID are not', async ($, on) => {
  engine(on)
  expect(await run($, bash('git commit --no-verify -m x'))).toMatch(/--no-verify/)
  expect(await run($, bash('git commit -m "x"'))).toBeUndefined()
  for (const c of ['taskkill //F //IM dotnet.exe', 'pkill -f node', 'killall dotnet']) {
    expect(await run($, bash(c))).toMatch(/Kill by PID only/)
  }
  expect(await run($, { tool: 'PowerShell', command: 'Stop-Process -Name dotnet -Force' })).toMatch(/Kill by PID only/)
  expect(await run($, bash('taskkill //PID 4120 //F'))).toBeUndefined()
  expect(await run($, { tool: 'PowerShell', command: 'Stop-Process -Id 4120' })).toBeUndefined()
})

test('guard_no_verify off allows --no-verify', { options: { guard_no_verify: false } }, async ($, on) => {
  engine(on)
  expect(await run($, bash('git commit --no-verify -m x'))).toBeUndefined()
})

test('guard_kill_by_name off allows a kill by name', { options: { guard_kill_by_name: false } }, async ($, on) => {
  engine(on)
  expect(await run($, bash('pkill -f node'))).toBeUndefined()
})

test('with no banned_paths, nothing is fenced off', async ($, on) => {
  engine(on)
  expect(await run($, { tool: 'Read', file_path: 'C:\\Secret\\old-repo\\README.md' })).toBeUndefined()
  expect(await run($, bash('ls /c/Secret/old-repo/'))).toBeUndefined()
})

test('banned_paths are refused for everyone; similar names are not', { options: { banned_paths: ['C:\\Secret\\old-repo', 'C:/Secret/archive'] } }, async ($, on) => {
  engine(on)
  expect(await run($, { tool: 'Read', file_path: 'C:\\Secret\\old-repo\\README.md' })).toMatch(/banned/)
  expect(await run($, { tool: 'Grep', pattern: 'x', path: '/c/Secret/Archive' })).toMatch(/banned/)
  expect(await run($, bash('ls /c/Secret/old-repo/'))).toMatch(/banned/)
  expect(await run($, bash('cat C:\\Secret\\archive\\x.sql'))).toMatch(/banned/)
  expect(await run($, bash('cd "C:/Secret/old-repo" && ls'))).toMatch(/banned/)
  expect(await run($, { tool: 'Read', file_path: 'C:\\Secret\\old-repo-notes\\README.md' })).toBeUndefined()
  expect(await run($, bash('ls /c/Secret/old-repo-tools/'))).toBeUndefined()
  expect(await run($, bash('ls /c/Elsewhere/Secret/old-repo/'))).toBeUndefined()
})

test('guard_shared_checkout is off by default', async ($, on) => {
  engine(on)
  expect(await run($, { tool: 'Edit', file_path: 'C:\\repo\\src\\x.cs', old_string: 'a', new_string: 'b' }, 'a1')).toBeUndefined()
  expect(await run($, bash('git -C C:/repo checkout dev'), 'a1')).toBeUndefined()
})

test('a subagent may not edit or change a plain git checkout; a linked worktree may be, so may the main session', { options: { guard_shared_checkout: true } }, async ($, on) => {
  engine(on)
  const main = 'C:\\w\\app\\Lite\\x.cs'
  const tree = 'C:\\w\\app\\.claude\\worktrees\\a1\\Lite\\x.cs'
  expect(await run($, { tool: 'Edit', file_path: main, old_string: 'a', new_string: 'b' }, 'a1')).toMatch(/shared checkout/)
  expect(await run($, { tool: 'Write', file_path: 'C:/repo/new/file.md', content: '' }, 'a1')).toMatch(/shared checkout/)
  expect(await run($, { tool: 'Edit', file_path: tree, old_string: 'a', new_string: 'b' }, 'a1')).toBeUndefined()
  expect(await run($, { tool: 'Write', file_path: 'C:\\notes\\h.md', content: '' }, 'a1')).toBeUndefined()
  expect(await run($, { tool: 'Edit', file_path: main, old_string: 'a', new_string: 'b' })).toBeUndefined()

  expect(await run($, bash('git -C C:/w/app checkout dev'), 'a1')).toMatch(/git checkout in/)
  expect(await run($, bash('cd /c/w/app && git stash'), 'a1')).toMatch(/git stash in/)
  expect(await run($, bash('git -C C:/w/app log -1'), 'a1')).toBeUndefined()
  expect(await run($, bash('git -C C:/w/app/.claude/worktrees/a1 commit -m x'), 'a1')).toBeUndefined()

  // A quoted folder with a space, global options around -C, a cd before an earlier git, and git inside another command.
  for (const c of [
    'git -C "C:/my repo" commit -m x',
    'cd "C:/my repo" && git commit -m x',
    'git --no-pager -C C:/w/app commit -m x',
    'git -C C:/w/app --no-pager commit -m x',
    'git -c user.name=x -C C:/w/app commit -m x',
    'cd /c/w/app && git status && git commit -m x',
    'bash -c "git -C C:/w/app commit -m x"',
    "git -c user.name='Erik Darling' -C C:/w/app commit -m x",
    "git -c core.sshCommand='ssh -i k' -C C:/w/app commit -m x",
    "git -c credential.helper='!f() { echo x; }; f' -C C:/w/app commit -m x",
    "GIT_SSH_COMMAND='ssh -i k' git -C C:/w/app commit -m x",
    "cd /c/w/app && git -c user.name='Erik Darling' commit -m x",
  ]) {
    expect(await run($, bash(c), 'a1')).toMatch(/git commit in/)
    expect(await run($, bash(c))).toBeUndefined()
  }
  expect(await run($, bash('git -C "C:/my repo" log -1'), 'a1')).toBeUndefined()
  expect(await run($, bash('git --no-pager -C C:/w/app/.claude/worktrees/a1 commit -m x'), 'a1')).toBeUndefined()
})

test('shared_checkout_root limits the shared-checkout guard to checkouts under it', { options: { guard_shared_checkout: true, shared_checkout_root: 'C:\\w' } }, async ($, on) => {
  engine(on)
  expect(await run($, { tool: 'Edit', file_path: 'C:\\w\\app\\x.cs', old_string: 'a', new_string: 'b' }, 'a1')).toMatch(/shared checkout/)
  expect(await run($, { tool: 'Edit', file_path: 'C:\\repo\\x.cs', old_string: 'a', new_string: 'b' }, 'a1')).toBeUndefined()
  expect(await run($, bash('git -C C:/repo checkout dev'), 'a1')).toBeUndefined()
  expect(await run($, bash('git -C C:/w/app checkout dev'), 'a1')).toMatch(/git checkout in/)
})

test('shared_checkout_root may name the checkout itself', { options: { guard_shared_checkout: true, shared_checkout_root: 'C:\\w\\app' } }, async ($, on) => {
  engine(on)
  expect(await run($, bash('git -C C:/w/app checkout dev'), 'a1')).toMatch(/git checkout in/)
  expect(await run($, bash('git -C C:/w/app/ stash'), 'a1')).toMatch(/git stash in/)
  expect(await run($, bash('cd /c/w/app && git reset --hard'), 'a1')).toMatch(/git reset in/)
  expect(await run($, { tool: 'Edit', file_path: 'C:\\w\\app\\x.cs', old_string: 'a', new_string: 'b' }, 'a1')).toMatch(/shared checkout/)
  expect(await run($, bash('git -C C:/w/app/.claude/worktrees/a1 commit -m x'), 'a1')).toBeUndefined()
  expect(await run($, bash('git -C C:/repo checkout dev'), 'a1')).toBeUndefined()
})

test('read_limit_bytes is off by default', async ($, on) => {
  engine(on)
  expect(await run($, { tool: 'Read', file_path: 'C:\\x\\big.cs' }, 'a1')).toBeUndefined()
})

test('a subagent may not read a large text file whole; with a limit, small, or as the main session it may', { options: { read_limit_bytes: 40000 } }, async ($, on) => {
  engine(on)
  expect(await run($, { tool: 'Read', file_path: 'C:\\x\\big.cs' }, 'a1')).toMatch(/is 90 KB\. Read it by offset and limit/)
  expect(await run($, { tool: 'Read', file_path: 'C:\\x\\big.cs', offset: 10, limit: 100 }, 'a1')).toBeUndefined()
  expect(await run($, { tool: 'Read', file_path: 'C:\\x\\small.cs' }, 'a1')).toBeUndefined()
  expect(await run($, { tool: 'Read', file_path: 'C:\\x\\big.png' }, 'a1')).toBeUndefined()
  expect(await run($, { tool: 'Read', file_path: 'C:\\x\\big.cs' })).toBeUndefined()
})

test('a bigger read_limit_bytes lets the same file through', { options: { read_limit_bytes: 100000 } }, async ($, on) => {
  engine(on)
  expect(await run($, { tool: 'Read', file_path: 'C:\\x\\big.cs' }, 'a1')).toBeUndefined()
})

test('guard_add_all and guard_stash are off by default', async ($, on) => {
  engine(on)
  expect(await run($, bash('git add -A'))).toBeUndefined()
  expect(await run($, bash('git stash'), 'a1')).toBeUndefined()
})

test('guard_add_all refuses staging the whole tree with -A or --all, in any session', { options: { guard_add_all: true } }, async ($, on) => {
  engine(on)
  for (const c of [
    'git add -A',
    'git add --all',
    'git add -Av',
    'git add -A src/',
    'git -C C:/repo add -A',
    "git -c user.name='A B' add --all",
    'git status && git add -A && git commit -m x',
    'git --git-dir=C:/repo/.git add -A',
    "cat > notes.md <<'EOF' && git add -A\ntext\nEOF",
    "cat > notes.md <<'EOF'\ntext\nEOF\ngit add -A",
  ]) {
    expect(await run($, bash(c))).toMatch(/Stage the files you changed/)
    expect(await run($, bash(c), 'a1')).toMatch(/Stage the files you changed/)
  }
  expect(await run($, { tool: 'PowerShell', command: 'git add -A; git status' })).toMatch(/Stage the files you changed/)
  for (const c of [
    'git add src/x.cs',
    'git add -u',
    'git add -p src/x.cs',
    'git add -- -A',
    'git commit -m "never run git add -A"',
    'git commit -m "one; git add -A"',
    "git commit -F - <<'EOF'\nfix\n\ngit add -A is refused now\nEOF",
    'git commit -m "$(cat <<\'EOF\'\nthe 5" case\ngit add -A is refused now\nEOF\n)"',
    'git log --all',
    'git stash',
  ]) {
    expect(await run($, bash(c))).toBeUndefined()
  }
})

test('guard_stash refuses every stash command but list and show, in any session', { options: { guard_stash: true } }, async ($, on) => {
  engine(on)
  for (const c of [
    'git stash',
    'git stash -u',
    'git stash push -m x',
    'git stash pop',
    'git stash drop',
    'git -C C:/w/app/.claude/worktrees/a1 stash',
    'git fetch && git stash && git merge origin/main',
    "# don't lose work\ngit stash",
    "git status # don't stop here\ngit stash",
    'git stash push -m "one\ntwo"',
    'cat <<EOF\nno closing line\ngit stash',
    "bash <<'EOF'\ngit stash\nEOF",
    'cat <<A <<-B\none\nA\ntwo\n\tB\ngit stash',
    'grep x <<<EOF\ngit stash\nEOF',
  ]) {
    expect(await run($, bash(c))).toMatch(/every worktree shares one stash/)
    expect(await run($, bash(c), 'a1')).toMatch(/every worktree shares one stash/)
  }
  for (const c of [
    'git stash list',
    'git -C C:/repo stash show -p stash@{0}',
    'git log --grep "git stash"',
    'git commit -m "drop; git stash is refused"',
    "cat > notes.md <<'EOF'\ngit stash\nEOF",
    'cat > notes.md <<-EOF\n\tgit stash\n\tEOF\ngit status',
    '# git stash',
    'git add -A',
  ]) {
    expect(await run($, bash(c))).toBeUndefined()
  }
})

test('guard_shared_discard is off by default', async ($, on) => {
  engine(on)
  expect(await run($, bash('git -C C:/repo reset --hard'))).toBeUndefined()
  expect(await run($, bash('git -C C:/repo checkout .'), 'a1')).toBeUndefined()
})

test('guard_shared_discard refuses whole-tree discards in a plain checkout, in any session', { options: { guard_shared_discard: true } }, async ($, on) => {
  engine(on)
  for (const c of [
    'git -C C:/repo reset --hard',
    'git -C C:/repo reset --hard origin/dev',
    'git -C C:/repo clean -fd',
    'git -C C:/repo clean --force',
    'git -C C:/repo clean -xdf',
    'git -C C:/repo checkout .',
    'git -C C:/repo checkout -- .',
    'git -C C:/repo checkout HEAD -- .',
    'git -C C:/repo restore .',
    'git -C C:/repo restore --worktree --staged .',
    'cd /c/repo && git reset --hard',
    'cd "C:\\repo" && git status && git restore .',
    'git -c core.autocrlf=false -C C:/repo reset --hard',
    'git -C C:/repo checkout -f dev',
    'git -C C:/repo checkout --force dev',
    'git -C C:/repo checkout -qf dev',
    'git -C C:/repo switch -f dev',
    'git -C C:/repo switch --force dev',
    'git -C C:/repo switch --discard-changes dev',
    'git -C C:/repo checkout -- ./',
    'git -C C:/repo restore :/',
    'git --no-pager -C C:/repo reset --hard',
    'git -C C:/repo --no-pager reset --hard',
    'git -P -C C:/repo checkout .',
    'env GIT_PAGER=cat git -C C:/repo reset --hard',
    'git -C C:/repo --namespace x reset --hard',
    'git -C C:/repo --attr-source HEAD checkout -f dev',
    'git -C "C:/my repo" checkout -f dev',
    "git -c user.name='Erik Darling' -C C:/repo reset --hard",
    "git -c core.sshCommand='ssh -i k' -C C:/repo checkout -f dev",
    "git -c credential.helper='!f() { echo x; }; f' -C C:/repo clean -fd",
    "GIT_SSH_COMMAND='ssh -i k' git -C C:/repo reset --hard",
    "env GIT_SSH_COMMAND=\"ssh -i k\" git -C C:/repo restore .",
  ]) {
    expect(await run($, bash(c))).toMatch(/throws away uncommitted work/)
    expect(await run($, bash(c), 'a1')).toMatch(/throws away uncommitted work/)
  }
  expect(await run($, bash('git -C C:/repo reset --hard'))).toMatch(/git reset --hard in C:\/repo/)
  expect(await run($, bash('git -C C:/repo clean -f'))).toMatch(/git clean -f in/)
})

test('guard_shared_discard lets through a dry run, a staged restore, a soft reset, a named file and the rest of git', { options: { guard_shared_discard: true } }, async ($, on) => {
  engine(on)
  for (const c of [
    'git -C C:/repo clean -n',
    'git -C C:/repo clean -nd',
    'git -C C:/repo clean -fn',
    'git -C C:/repo clean --force --dry-run',
    'git -C C:/repo clean',
    'git -C C:/repo restore --staged .',
    'git -C C:/repo restore -S .',
    'git -C C:/repo restore src/x.cs',
    'git -C C:/repo checkout dev',
    'git -C C:/repo checkout -- src/x.cs',
    'git -C C:/repo reset --soft HEAD~1',
    'git -C C:/repo reset',
    'git -C C:/repo status',
    'git -C C:/repo commit -m "reset --hard"',
    'git -C C:/repo checkout -b fix/x',
    'git -C C:/repo switch dev',
    'git -C C:/repo switch -c fix/x',
    'git --no-pager -C C:/repo log -5',
    'git -C C:/repo restore --staged :/',
    'git -C C:/repo checkout -- -f',
    "git -c user.name='Erik Darling' -C C:/repo commit -m 'reset --hard; clean -fd'",
    "git -c core.sshCommand='ssh -i k' -C C:/repo fetch origin",
  ]) {
    expect(await run($, bash(c))).toBeUndefined()
  }
})

test('guard_shared_discard never refuses a linked worktree or a folder with no checkout', { options: { guard_shared_discard: true } }, async ($, on) => {
  engine(on)
  expect(await run($, bash('git -C C:/w/app/.claude/worktrees/a1 reset --hard'), 'a1')).toBeUndefined()
  expect(await run($, bash('cd /c/w/app/.claude/worktrees/a1 && git checkout .'), 'a1')).toBeUndefined()
  expect(await run($, bash('git -C C:/w/app/.claude/worktrees/a1 clean -fd'))).toBeUndefined()
  expect(await run($, bash('git -C C:/w/app/.claude/worktrees/a1 checkout -f dev'), 'a1')).toBeUndefined()
  expect(await run($, bash('git -C C:/w/app/.claude/worktrees/a1 switch --discard-changes dev'), 'a1')).toBeUndefined()
  expect(await run($, bash('git -C C:/elsewhere reset --hard'))).toBeUndefined()
  expect(await run($, bash('git -C C:/w/app reset --hard'))).toMatch(/git reset --hard in/)
})

test('guard_shared_discard lets through a directory it cannot resolve, and a bare command with no directory', { options: { guard_shared_discard: true } }, async ($, on) => {
  engine(on)
  for (const c of [
    'git -C $REPO reset --hard',
    'git -C "$REPO" reset --hard',
    'git -C ~/repo reset --hard',
    'cd $REPO && git reset --hard',
    'cd ~/repo && git reset --hard',
    'cd /c/repo && cd - && git reset --hard',
    'cd /c/repo && cd sub && git reset --hard',
    'git -C sub reset --hard',
    'git --git-dir=C:/repo/.git reset --hard',
    'git --work-tree=C:/repo reset --hard',
    'git reset --hard',
    'git clean -fd',
    'git checkout .',
  ]) {
    expect(await run($, bash(c))).toBeUndefined()
  }
})

test('shared_checkout_root limits guard_shared_discard to checkouts under it', { options: { guard_shared_discard: true, shared_checkout_root: 'C:\\w' } }, async ($, on) => {
  engine(on)
  expect(await run($, bash('git -C C:/w/app reset --hard'))).toMatch(/git reset --hard in/)
  expect(await run($, bash('git -C C:/repo reset --hard'))).toBeUndefined()
})
