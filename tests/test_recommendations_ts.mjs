import { fileURLToPath } from 'node:url'
import assert from 'node:assert/strict'
import { execFileSync } from 'node:child_process'
import fs from 'node:fs'
import os from 'node:os'
import path from 'node:path'
import test from 'node:test'
import { pathToFileURL } from 'node:url'

const REPO_ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..')
const TMP_OUT = fs.mkdtempSync(path.join(os.tmpdir(), 'ux_rec_test_'))

execFileSync(
  path.join(REPO_ROOT, 'node_modules/.bin/tsc'),
  [
    path.join(REPO_ROOT, 'lib/recommendations.ts'),
    '--outDir',
    TMP_OUT,
    '--module',
    'esnext',
    '--target',
    'es2022',
    '--moduleResolution',
    'bundler',
    '--skipLibCheck',
  ],
  { stdio: 'pipe' },
)

const mod = await import(pathToFileURL(path.join(TMP_OUT, 'recommendations.js')).href)
const {
  normalizePriority,
  inferRecommendationCategory,
  splitExplanationAndImprovement,
  normalizeRecommendation,
  summarizeRecommendations,
} = mod

test('normalizes complete populated recommendations with categories, explanations, improvements, and source attribution', () => {
  const input = [
    {
      title: 'Label all form inputs',
      description:
        "3 form control(s) lack associated labels. Use <label for='...'>, wrapped <label>, or aria-label so assistive technology can identify each field.",
      priority: 'High',
    },
    {
      title: 'Add structured data (Schema.org)',
      description:
        'No JSON-LD structured data found. Schema markup helps search engines understand your content.',
      priority: 'Low',
    },
    {
      title: 'Reduce Total Blocking Time',
      description:
        'Total Blocking Time is 420 ms (target: <= 200 ms). Break up long JavaScript tasks and defer third-party scripts.',
      priority: 'Medium',
    },
    {
      title: 'Custom explicit item',
      priority: 'High',
      category: 'UX',
      explanation: 'Primary hero CTA is visually competing with four secondary links.',
      suggested_improvement: 'Retain one primary CTA button above the fold.',
    },
  ]

  const summary = summarizeRecommendations(input, 'claude_ai')
  assert.equal(summary.total, 4)
  assert.deepEqual(summary.byPriority, { High: 2, Medium: 1, Low: 1 })
  assert.deepEqual(summary.byCategory, { Accessibility: 1, SEO: 1, Performance: 1, UX: 1 })

  assert.equal(summary.items[0].category, 'Accessibility')
  assert.match(summary.items[0].explanation, /3 form control/)
  assert.match(summary.items[0].suggestedImprovement, /Use <label/)
  assert.equal(summary.items[0].sourceLabel, 'Claude AI')

  assert.equal(summary.items[3].category, 'UX')
  assert.equal(
    summary.items[3].explanation,
    'Primary hero CTA is visually competing with four secondary links.',
  )
  assert.equal(
    summary.items[3].suggestedImprovement,
    'Retain one primary CTA button above the fold.',
  )
})

test('handles empty, null, and undefined recommendation lists without inventing counts', () => {
  for (const raw of [[], null, undefined]) {
    const summary = summarizeRecommendations(raw, 'rule_based_unconfigured')
    assert.equal(summary.total, 0)
    assert.deepEqual(summary.items, [])
    assert.deepEqual(summary.byPriority, { High: 0, Medium: 0, Low: 0 })
    assert.deepEqual(summary.byCategory, { UX: 0, Accessibility: 0, SEO: 0, Performance: 0 })
  }
})

test('handles missing optional recommendation fields gracefully without crashing or undefined output', () => {
  const sparse = [
    { title: 'Check navigation aria landmarks' },
    { title: 'Compress hero imagery', description: '', priority: 'invalid-level' },
    {},
    null,
  ]

  const summary = summarizeRecommendations(sparse, 'rule_based_fallback')
  assert.equal(summary.total, 3)

  assert.equal(summary.items[0].title, 'Check navigation aria landmarks')
  assert.equal(summary.items[0].priority, 'Medium')
  assert.equal(summary.items[0].category, 'Accessibility')
  assert.ok(summary.items[0].explanation.length > 0 && !summary.items[0].explanation.includes('undefined'))
  assert.ok(
    summary.items[0].suggestedImprovement.length > 0 &&
      !summary.items[0].suggestedImprovement.includes('undefined'),
  )
  assert.equal(summary.items[0].sourceLabel, 'Rule-Based Fallback (AI Unavailable)')

  assert.equal(normalizePriority(undefined), 'Medium')
  assert.equal(normalizePriority('HIGH'), 'High')
  assert.equal(inferRecommendationCategory('Add canonical URL tag', ''), 'SEO')

  const single = splitExplanationAndImprovement('Add canonical link', 'Canonical link is absent')
  assert.equal(single.explanation, 'Canonical link is absent')
  assert.equal(single.suggestedImprovement, 'Add canonical link.')

  // Verify real example.com CTA & H1 classification/splitting behavior
  const ctaRec = normalizeRecommendation(
    {
      title: 'Add clear call-to-action buttons',
      description:
        "No CTA elements detected (e.g., 'Get Started', 'Buy Now', 'Sign Up'). CTAs guide users toward conversion goals and anchor primary actions.",
      priority: 'High',
    },
    'rule_based_fallback',
  )
  assert.equal(ctaRec.category, 'UX')
  assert.match(ctaRec.explanation, /No CTA elements detected.*CTAs guide users/)
  assert.equal(ctaRec.suggestedImprovement, 'Add clear call-to-action buttons.')

  const h1Rec = normalizeRecommendation(
    {
      title: 'Add a single H1 heading',
      description:
        'No H1 tag found. The H1 is the primary signal for both users and search engines about the page topic. Every page needs exactly one.',
      priority: 'High',
    },
    'rule_based_fallback',
  )
  assert.equal(h1Rec.category, 'SEO')
  assert.match(h1Rec.explanation, /No H1 tag found.*Every page needs exactly one\./)
  assert.equal(h1Rec.suggestedImprovement, 'Add a single H1 heading.')

  const direct = normalizeRecommendation({ title: 'Only title' }, 'rule_based_unconfigured')
  assert.equal(direct.sourceLabel, 'Rule-Based (AI Not Configured)')
})

test.after(() => {
  fs.rmSync(TMP_OUT, { recursive: true, force: true })
})
