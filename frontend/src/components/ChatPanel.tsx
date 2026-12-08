import { useEffect, useId, useRef } from 'react'
import type {
  Approval,
  SSEEnvelope,
  Task,
  TaskResultPayload,
  TaskStatus,
  UserApprovalAction,
} from '../types'
import { ApprovalCard, MarkdownMessage, StatusBadge, TaskPlanCard } from './shared'
import { extractTaskPrompt, parseJson, resolveTaskPlan } from '../utils'

function describeLiveActivity(events: SSEEnvelope[], status: TaskStatus): string {
  for (let i = events.length - 1; i >= 0; i -= 1) {
    const ev = events[i]
    if (ev.event_type === 'tool_called' && ev.payload.tool_name) {
      return `Running ${String(ev.payload.tool_name)}…`
    }
    if (ev.event_type === 'workflow_step' && ev.payload.workflow) {
      return `Workflow ${String(ev.payload.workflow)} · ${String(ev.payload.node ?? '')}…`
    }
    if (ev.event_type === 'subagent_step' && ev.payload.subagent) {
      return `Subagent ${String(ev.payload.subagent)}…`
    }
    if (ev.event_type === 'agent_step') {
      return ev.payload.phase === 'thinking' ? 'Thinking…' : 'Processing step…'
    }
  }
  return status === 'QUEUED' ? 'Queued…' : 'Working…'
}

interface ChatPanelProps {
  tasks: Task[]
  selectedTaskId: string | null
  eventsByTask: Record<string, SSEEnvelope[]>
  approvals: Approval[]
  resolvingId: string | null
  prompt: string
  formError: string | null
  isSubmitting: boolean
  onPromptChange: (value: string) => void
  onSubmit: () => void
  onInspectTask: (taskId: string) => void
  onResolveApproval: (approvalId: string, action: UserApprovalAction) => void
}

export function ChatPanel({
  tasks,
  selectedTaskId,
  eventsByTask,
  approvals,
  resolvingId,
  prompt,
  formError,
  isSubmitting,
  onPromptChange,
  onSubmit,
  onInspectTask,
  onResolveApproval,
}: ChatPanelProps) {
  const promptInputRef = useRef<HTMLTextAreaElement>(null)
  const chatEndRef = useRef<HTMLDivElement>(null)
  const hasInitialScrollRef = useRef(false)
  const prevScrollKeyRef = useRef('')

  const promptId = useId()
  const errorId = useId()

  const latestTask = tasks[tasks.length - 1] ?? null
  const latestScrollKey = latestTask
    ? `${tasks.length}:${latestTask.id}:${latestTask.status}:${latestTask.updated_at}`
    : ''

  useEffect(() => {
    if (tasks.length === 0) return

    if (!hasInitialScrollRef.current) {
      hasInitialScrollRef.current = true
      prevScrollKeyRef.current = latestScrollKey
      if (!CSS.supports('scroll-initial-target', 'nearest')) {
        chatEndRef.current?.scrollIntoView({ behavior: 'instant', block: 'end' })
      }
      return
    }

    if (latestScrollKey !== prevScrollKeyRef.current) {
      prevScrollKeyRef.current = latestScrollKey
      chatEndRef.current?.scrollIntoView({ behavior: 'smooth', block: 'end' })
    }
  }, [tasks.length, latestScrollKey])

  const handleSubmit = (e: React.FormEvent<HTMLFormElement>) => {
    e.preventDefault()
    if (!prompt.trim()) {
      promptInputRef.current?.focus()
    }
    onSubmit()
  }

  const handleKeyDown = (e: React.KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault()
      if (e.nativeEvent.isComposing || e.nativeEvent.keyCode === 229) {
        return
      }
      e.currentTarget.form?.requestSubmit()
    }
  }

  return (
    <section
      aria-label="Assistant chat"
      className="lg:col-span-7 flex flex-col min-h-0 bg-zinc-900/60 border border-zinc-800 rounded-xl overflow-hidden"
    >
      <div className="px-5 py-3 border-b border-zinc-800 flex items-center justify-between gap-2 shrink-0">
        <div>
          <h2 className="text-sm font-semibold text-zinc-100 m-0">Chat</h2>
          <p className="text-[11px] text-zinc-400 m-0">
            Runtime history · Each message runs through the orchestrator with live memory &amp;
            state
          </p>
        </div>
        <span className="text-xs font-mono text-zinc-500 shrink-0">
          {tasks.length} {tasks.length === 1 ? 'turn' : 'turns'}
        </span>
      </div>

      <div className="flex-1 min-h-0 overflow-y-auto px-5 py-4 space-y-5">
        {tasks.length === 0 ? (
          <div className="h-full flex flex-col items-center justify-center text-center px-6 py-12 space-y-2">
            <p className="text-sm font-medium text-zinc-300 m-0">Start talking to Autarch</p>
            <p className="text-xs text-zinc-500 max-w-md m-0">
              Ask for an email briefing, add a to-do, save a preference to memory, or send an email.
              Internal steps stream separately in Live Execution.
            </p>
          </div>
        ) : (
          tasks.map((task) => {
            const taskResult = parseJson<TaskResultPayload>(task.result_json, {})
            const taskLiveEvents = eventsByTask[task.id] ?? []
            const planSteps = resolveTaskPlan(task, taskLiveEvents)
            const pendingForTask = approvals.filter(
              (a) => a.task_id === task.id && a.status === 'PENDING'
            )
            const isSelected = selectedTaskId === task.id
            const stepCount =
              taskLiveEvents.length > 0 ? taskLiveEvents.length : (taskResult.steps?.length ?? 0)

            return (
              <div key={task.id} className="space-y-2.5">
                <div className="flex justify-end">
                  <div className="max-w-[85%] rounded-2xl rounded-br-sm bg-indigo-600/90 text-white px-4 py-2.5 shadow-sm">
                    <p className="text-sm m-0 whitespace-pre-wrap break-words leading-relaxed">
                      {extractTaskPrompt(task)}
                    </p>
                    <div className="mt-1 text-[10px] text-indigo-200/80 font-mono text-right">
                      {new Date(task.created_at).toLocaleTimeString()}
                    </div>
                  </div>
                </div>

                <div className="flex justify-start">
                  <div
                    className={`max-w-[90%] w-full sm:w-auto sm:min-w-[260px] rounded-2xl rounded-bl-sm bg-zinc-950/90 border px-4 py-3 space-y-2.5 transition-colors ${
                      isSelected
                        ? 'border-indigo-500/70'
                        : 'border-zinc-800 hover:border-zinc-700'
                    }`}
                  >
                    <div className="flex items-center justify-between gap-3">
                      <div className="flex items-center gap-2">
                        <span className="text-xs font-semibold text-zinc-300">Autarch</span>
                        {task.status !== 'COMPLETED' && <StatusBadge status={task.status} />}
                      </div>
                      <button
                        type="button"
                        onClick={() => onInspectTask(task.id)}
                        className={`text-[11px] font-mono cursor-pointer transition-colors ${
                          isSelected ? 'text-indigo-300' : 'text-zinc-500 hover:text-zinc-300'
                        }`}
                      >
                        {isSelected
                          ? 'Inspecting'
                          : stepCount > 0
                          ? `Inspect (${stepCount})`
                          : 'Inspect'}
                      </button>
                    </div>

                    <TaskPlanCard steps={planSteps} compact />

                    {(task.status === 'QUEUED' || task.status === 'EXECUTING') && (
                      <p className="text-sm text-zinc-400 m-0 font-mono animate-pulse">
                        {describeLiveActivity(taskLiveEvents, task.status)}
                      </p>
                    )}

                    {task.status === 'COMPLETED' && (
                      <MarkdownMessage
                        content={taskResult.message || '(Completed with no response text.)'}
                      />
                    )}

                    {task.status === 'FAILED' && (
                      <div
                        role="alert"
                        className="rounded-lg bg-rose-950/40 border border-rose-800/60 p-2.5 text-xs text-rose-200"
                      >
                        <p className="m-0 whitespace-pre-wrap break-words">
                          {taskResult.error || 'Task failed without an error message.'}
                        </p>
                      </div>
                    )}

                    {pendingForTask.length > 0 && (
                      <div
                        role="region"
                        aria-label="Pending approval"
                        className="rounded-lg bg-amber-950/30 border border-amber-700/70 p-3 space-y-2.5"
                      >
                        <p className="text-[11px] font-mono font-semibold uppercase tracking-wider text-amber-300 m-0">
                          Approval needed before continuing
                        </p>
                        {pendingForTask.map((approval) => (
                          <ApprovalCard
                            key={approval.id}
                            approval={approval}
                            isBusy={resolvingId === approval.id}
                            onResolve={onResolveApproval}
                            compact
                          />
                        ))}
                      </div>
                    )}
                  </div>
                </div>
              </div>
            )
          })
        )}
        <div ref={chatEndRef} className="chat-scroll-target" />
      </div>

      <form
        onSubmit={handleSubmit}
        noValidate
        className="p-3.5 border-t border-zinc-800 bg-zinc-950/70 shrink-0 space-y-2"
      >
        {formError && (
          <p id={errorId} role="alert" className="text-xs text-rose-400 m-0">
            {formError}
          </p>
        )}
        <div className="flex items-end gap-2.5">
          <label htmlFor={promptId} className="sr-only">
            Message Autarch
          </label>
          <textarea
            ref={promptInputRef}
            id={promptId}
            name="prompt"
            required
            value={prompt}
            onChange={(e) => onPromptChange(e.target.value)}
            onKeyDown={handleKeyDown}
            aria-invalid={formError ? 'true' : undefined}
            aria-describedby={formError ? errorId : undefined}
            placeholder="Message Autarch… (Enter to send, Shift+Enter for new line)"
            className="chat-textarea flex-1 rounded-lg bg-zinc-900 border border-zinc-700 px-3.5 py-2 text-sm text-zinc-100 placeholder:text-zinc-500 resize-none focus-visible:outline-2 focus-visible:outline-indigo-500 focus-visible:outline-offset-2"
          />
          <button
            type="submit"
            disabled={isSubmitting}
            className="px-4 py-2 rounded-lg bg-indigo-600 hover:bg-indigo-500 disabled:opacity-60 text-sm font-medium text-white transition-colors cursor-pointer min-h-10 shrink-0 focus-visible:outline-2 focus-visible:outline-indigo-400 focus-visible:outline-offset-2"
          >
            {isSubmitting ? 'Sending…' : 'Send'}
          </button>
        </div>
      </form>
    </section>
  )
}
