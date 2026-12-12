import type { Register } from 'claude-code'

const AGY = '__AGY_BIN__'

const COMMANDS: Record<string, { model?: string; description: string }> = {
  neon: {
    model: 'Gemini 4 Neon (High)',
    description: 'Ask Gemini 4 Neon via agy, no Claude tokens. "--new" = fresh thread, "--share" = Claude sees the answer (flags go first)',
  },
  hydrogen: {
    model: 'Gemini 4 Hydrogen (High)',
    description: 'Ask Gemini 4 Hydrogen via agy, no Claude tokens. "--new" = fresh thread, "--share" = Claude sees the answer (flags go first)',
  },
  gemini: {
    description: 'Ask any agy model: /gemini "Gemini 4 Neon (XHigh)" <prompt>. No Claude tokens; "--new" / "--share" go right after the model name',
  },
}

// Last agy conversation per model, so follow-ups keep their context.
const threads = new Map<string, string>()

export const register: Register = on => {
  on('session.start', async ($, e, next) => {
    for (const [name, c] of Object.entries(COMMANDS)) {
      await $.command.register({ name, description: c.description })
    }
    return next(e)
  })

  for (const name of Object.keys(COMMANDS)) {
    on('command.run', { command: name }, async ($, e) => {
      let rest = e.args.trim()
      let model = COMMANDS[name].model
      if (!model) {
        const m = rest.match(/^"([^"]+)"\s*([\s\S]*)$/)
        if (!m) return { text: 'Usage: /gemini "<agy model name>" <prompt>', isTextDisplayOnly: true }
        model = m[1]
        rest = m[2]
      }

      // Flags count only at the start: "/neon --new --share <prompt>". Anything after is prompt text.
      let share = false
      let reset = false
      for (;;) {
        const m = rest.match(/^(--share|--new)(\s+|$)/)
        if (!m) break
        if (m[1] === '--share') share = true
        else reset = true
        rest = rest.slice(m[0].length)
      }
      if (reset) threads.delete(model)
      if (!rest) {
        const msg = reset
          ? `${model}: started a fresh thread. Send your prompt next.`
          : `No prompt given. Put it on the same line: /${name} <your question>`
        return { text: msg, isTextDisplayOnly: true }
      }

      // auto mode: Gemini may run commands and edit files without asking, sandboxed to the current folder.
      // (agy's default mode would deny most commands here, since print mode cannot ask for approval.)
      const argv = [AGY, '-p', rest, '--model', model, '--output-format', 'json', '--mode', 'auto']
      const thread = threads.get(model)
      if (thread) argv.push('--conversation', thread)

      $.ui.status(`${model} is thinking…`)
      let text: string
      let ok = false
      try {
        const r = await $.process.run(argv, { timeoutMs: 600_000 })
        const last = r.stdout.trim().split('\n').pop() ?? ''
        try {
          const j = JSON.parse(last)
          if (!j || typeof j !== 'object' || Array.isArray(j)) throw new Error('not an object')
          ok = j.status === 'SUCCESS' && r.exitCode === 0
          // keep the thread only when the call worked, so a failed call can't replace a good one
          if (ok && typeof j.conversation_id === 'string' && /^[A-Za-z0-9][A-Za-z0-9_-]{0,127}$/.test(j.conversation_id)) {
            threads.set(model, j.conversation_id)
          }
          let reply = String(j.response ?? '').trim()
          if (j.error) reply += `${reply ? '\n\n' : ''}agy error: ${String(j.error)}`
          if (!reply) {
            reply =
              '(Gemini returned an empty reply. Usually it tried to run a command that needs approval, which ' +
              'agy cannot ask for here. Ask again and tell it not to run shell commands.)'
          }
          text = `${reply}\n\n— ${model} · thread ${j.conversation_id ?? '?'} · ${j.status ?? 'unknown'}`
        } catch {
          text = `agy exited ${r.exitCode}\n${r.stdout}\n${r.stderr}`.trim()
        }
      } catch (err) {
        text = `agy failed: ${String(err)}`
      } finally {
        $.ui.status(undefined)
      }

      if (share && ok) return { text, context: [`The user asked ${model} (via agy): ${rest}\n\nIts answer:\n${text}`] }
      return { text, isTextDisplayOnly: true }
    })
  }
}
