#!/usr/bin/env node
// PreToolUse (Bash): ask before a recursive rm, unless every target is a folder that rebuilds itself.
// A plain permissions.ask rule on `rm -rf` would also stop headless builds, which clear .next with nobody there to answer.
// ponytail: regex, not a shell parser; `find -delete`, `git clean` and force-pushes are permissions.ask rules in settings.json.
// Self-check: node .claude/hooks/ask-before-bulk-delete.mjs --test
import { readFileSync } from 'node:fs';

const RM = /(?:^|[;&|\n(`"'{]|\b(?:sudo|then|do|else|xargs(?:\s+-\S+)*)\s)\s*(?:\\|\/bin\/)?rm\s+([^;&|\n)`]*)/g;
const REBUILDS = /(?:^|\/)(?:\.next(?:\/(?:dev|cache))?|node_modules|dist|\.turbo|coverage|__pycache__)\/?$/;
const SCRATCH = /^\/(?:private\/)?tmp\/claude-\d+\/[^/]+\/.+/;

export function needsAsk(command) {
  for (const [, rest] of command.matchAll(RM)) {
    const words = rest.replace(/\d?>+\s*\S+/g, '').trim().split(/\s+/).map((w) => w.replace(/["']/g, '')).filter(Boolean);
    const recursive = words.some((w) => /^-[a-zA-Z]*[rR]/.test(w) || w === '--recursive');
    if (!recursive) continue;
    const targets = words.filter((w) => !w.startsWith('-'));
    const safe = (t) => !/[*?[\]$~{}]|\.\./.test(t) && (REBUILDS.test(t) || SCRATCH.test(t));
    if (!targets.length || !targets.every(safe)) return targets.join(' ') || 'targets piped in';
  }
  return null;
}

if (process.argv[2] === '--test') {
  const ask = ['rm -rf src', 'rm -fr ~/project', 'rm -r /Users/x/app', 'rm -rf *', 'rm -rf "$DIR"', 'cd app && rm -rf .next src',
    'sudo rm -rf /opt/x', 'bash -c "rm -rf data"', 'ls | xargs rm -rf', 'rm --recursive docs', 'rm -rf ../dist', 'rm -rf .',
    'rm -rf /private/tmp/claude-501/../../x', 'rm -f a; rm -Rf b'];
  const pass = ['rm -rf .next', 'rm -rf .next/dev', 'rm -rf .next && npm run build', 'rm -rf ./node_modules dist', 'rm notes.txt', 'rm -f a.log',
    'rm -rf /Users/x/app/.next 2>/dev/null', 'rm -rf /private/tmp/claude-501/s/1/scratchpad/x', 'npm run build', 'git rm -r --cached x', 'echo farm -rf x'];
  const bad = [...ask.filter((c) => !needsAsk(c)).map((c) => `should ask: ${c}`), ...pass.filter((c) => needsAsk(c)).map((c) => `should pass: ${c}`)];
  console.log(bad.length ? bad.join('\n') : `ok: ${ask.length} ask, ${pass.length} pass`);
  process.exit(bad.length ? 1 : 0);
}

const input = JSON.parse(readFileSync(0, 'utf8') || '{}');
const hit = needsAsk(String(input.tool_input?.command ?? ''));
if (hit) console.log(JSON.stringify({ hookSpecificOutput: { hookEventName: 'PreToolUse', permissionDecision: 'ask', permissionDecisionReason: `Bulk delete: ${hit}` } }));
