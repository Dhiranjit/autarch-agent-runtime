import type { Task } from './types'

export function parseJson<T>(raw: string | undefined, fallback: T): T {
  if (!raw) return fallback
  try {
    return JSON.parse(raw) as T
  } catch {
    return fallback
  }
}

export function extractTaskPrompt(task: Task): string {
  const ctx = parseJson<Record<string, unknown>>(task.context_json, {})
  if (typeof ctx.prompt === 'string' && ctx.prompt.trim()) {
    return ctx.prompt
  }
  return task.context_json || '(empty message)'
}
