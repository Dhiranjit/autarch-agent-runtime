import type { PlanStep, SSEEnvelope, Task } from './types'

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

export function resolveTaskPlan(task: Task | null, liveEvents: SSEEnvelope[]): PlanStep[] {
  for (let i = liveEvents.length - 1; i >= 0; i -= 1) {
    const ev = liveEvents[i]
    if (ev.event_type === 'task_plan_updated' && Array.isArray(ev.payload.steps)) {
      return ev.payload.steps as PlanStep[]
    }
  }
  return task ? parseJson<PlanStep[]>(task.plan_json, []) : []
}
