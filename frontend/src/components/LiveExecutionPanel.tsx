import type {
  AgentStepRecord,
  SSEEnvelope,
  SSEEventType,
  Task,
  TaskResultPayload,
  ToolInfo,
} from '../types'
import { StatusBadge, TaskPlanCard } from './shared'
import { extractTaskPrompt, parseJson, resolveTaskPlan } from '../utils'

interface TimelineEvent {
  event_type: SSEEventType
  payload: Record<string, unknown>
  timestamp?: string
}

function stepsToTimelineEvents(steps: AgentStepRecord[]): TimelineEvent[] {
  const events: TimelineEvent[] = []
  for (const step of steps) {
    events.push({
      event_type: 'agent_step',
      payload: {
        step: step.step,
        phase: 'thought',
        message: step.thought,
        tool_count: step.tool_results.length,
      },
    })
    for (const tr of step.tool_results) {
      events.push({
        event_type: 'tool_called',
        payload: {
          step: step.step,
          tool_name: tr.tool_name,
          args: tr.args,
        },
      })
      events.push({
        event_type: 'tool_result',
        payload: {
          step: step.step,
          tool_name: tr.tool_name,
          success: tr.success,
          output: tr.output,
        },
      })
    }
  }
  return events
}

interface LiveExecutionPanelProps {
  task: Task | null
  liveEvents: SSEEnvelope[]
  tools: ToolInfo[]
}

export function LiveExecutionPanel({ task, liveEvents, tools }: LiveExecutionPanelProps) {
  const persistedResult = task ? parseJson<TaskResultPayload>(task.result_json, {}) : {}
  const planSteps = resolveTaskPlan(task, liveEvents)
  const timelineEvents: TimelineEvent[] =
    liveEvents.length > 0 ? liveEvents : stepsToTimelineEvents(persistedResult.steps ?? [])

  return (
    <>
      <div className="flex items-start justify-between gap-3 border-b border-zinc-800 pb-3">
        <div className="space-y-1 min-w-0">
          <h2 className="text-xs font-mono uppercase tracking-wider text-zinc-400 m-0">
            Selected Turn Internals
          </h2>
          {task ? (
            <p className="text-xs text-zinc-200 m-0 line-clamp-2 break-words">
              {extractTaskPrompt(task)}
            </p>
          ) : (
            <p className="text-xs text-zinc-500 m-0">
              Send a chat message to inspect internal agent steps, tool calls, and workflows.
            </p>
          )}
        </div>
        {task && <StatusBadge status={task.status} />}
      </div>

      <TaskPlanCard steps={planSteps} />

      {tools.length > 0 && (
        <div className="space-y-1.5">
          <div className="text-[11px] font-mono text-zinc-500">Registered tools</div>
          <ul
            role="list"
            className="flex flex-wrap gap-1.5 list-none p-0 m-0"
            aria-label="Registered tools"
          >
            {tools.map((tool) => (
              <li
                key={tool.name}
                className="text-[11px] font-mono px-2 py-0.5 rounded bg-zinc-950 border border-zinc-800 text-zinc-300"
              >
                {tool.name}
                {typeof tool.risk_level === 'number' ? ` (L${tool.risk_level})` : ''}
              </li>
            ))}
          </ul>
        </div>
      )}

      {task && (
        <div className="space-y-3 min-w-0">
          {timelineEvents.length > 0 ? (
            <ol role="list" className="space-y-2.5 list-none p-0 m-0 min-w-0">
              {timelineEvents.map((ev, idx) => (
                <li
                  key={`${ev.timestamp ?? 'persisted'}-${idx}`}
                  className="rounded-lg bg-zinc-950/90 border border-zinc-800/90 p-3 text-xs space-y-1.5 min-w-0"
                >
                  <div className="flex items-center justify-between text-zinc-400 font-mono">
                    <span className="text-indigo-300 font-semibold">
                      {ev.event_type}
                      {typeof ev.payload.step === 'number' ? ` • Step ${ev.payload.step}` : ''}
                    </span>
                    {ev.timestamp && <span>{new Date(ev.timestamp).toLocaleTimeString()}</span>}
                  </div>

                  {ev.event_type === 'agent_step' && (
                    <div className="text-zinc-200">
                      {ev.payload.phase === 'thinking' ? (
                        <span className="text-zinc-400">Calling LLM…</span>
                      ) : (
                        <div className="space-y-1">
                          <p className="m-0 break-words">
                            {String(ev.payload.message || '(no message)')}
                          </p>
                          <p className="m-0 text-zinc-400 font-mono">
                            Proposed tool calls: {String(ev.payload.tool_count ?? 0)}
                          </p>
                        </div>
                      )}
                    </div>
                  )}

                  {ev.event_type === 'workflow_step' && (
                    <div className="text-cyan-300 font-mono">
                      Workflow [{String(ev.payload.workflow)}] node{' '}
                      <span className="font-semibold">{String(ev.payload.node)}</span> →{' '}
                      {String(ev.payload.status)}
                    </div>
                  )}

                  {ev.event_type === 'subagent_step' && (
                    <div className="text-purple-300 font-mono">
                      Subagent [{String(ev.payload.subagent)}] step {String(ev.payload.step)} (
                      {String(ev.payload.phase)})
                    </div>
                  )}

                  {ev.event_type === 'tool_called' && (
                    <div className="space-y-1 min-w-0">
                      <div className="font-mono text-amber-300">
                        ▶ {String(ev.payload.tool_name)}
                      </div>
                      <pre className="m-0 p-2 rounded bg-zinc-900 text-zinc-300 overflow-x-auto max-w-full font-mono text-[11px]">
                        {JSON.stringify(ev.payload.args, null, 2)}
                      </pre>
                    </div>
                  )}

                  {ev.event_type === 'tool_result' && (
                    <div className="space-y-1 min-w-0">
                      <div
                        className={`font-mono ${
                          ev.payload.success ? 'text-emerald-400' : 'text-rose-400'
                        }`}
                      >
                        {ev.payload.success ? '✓' : '✕'} {String(ev.payload.tool_name)} result
                      </div>
                      <pre className="m-0 p-2 rounded bg-zinc-900 text-zinc-300 overflow-x-auto max-w-full font-mono text-[11px]">
                        {JSON.stringify(ev.payload.output, null, 2)}
                      </pre>
                    </div>
                  )}

                  {ev.event_type === 'approval_requested' && (
                    <div className="text-amber-300 font-mono">
                      ⏸ Approval requested for tool{' '}
                      <span className="font-semibold">{String(ev.payload.tool_name)}</span>
                    </div>
                  )}

                  {ev.event_type === 'approval_resolved' && (
                    <div className="text-indigo-300 font-mono">
                      ▶ Approval resolved: {String(ev.payload.status)}
                    </div>
                  )}

                  {ev.event_type === 'task_updated' && (
                    <div className="text-zinc-300 font-mono">
                      Task status → {String(ev.payload.status)}
                    </div>
                  )}

                  {ev.event_type === 'task_plan_updated' && (
                    <div className="text-indigo-300 font-mono">
                      Plan updated ({Array.isArray(ev.payload.steps) ? ev.payload.steps.length : 0}{' '}
                      steps)
                    </div>
                  )}
                </li>
              ))}
            </ol>
          ) : (
            <p className="text-xs text-zinc-500 m-0">
              {task.status === 'EXECUTING' || task.status === 'QUEUED'
                ? 'Waiting for agent steps…'
                : 'No tool steps recorded for this turn.'}
            </p>
          )}
        </div>
      )}
    </>
  )
}
