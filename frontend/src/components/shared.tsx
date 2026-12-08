import Markdown from 'react-markdown'
import remarkGfm from 'remark-gfm'
import type { Approval, PlanStep, PlanStepStatus, TaskStatus, UserApprovalAction } from '../types'
import { parseJson } from '../utils'

export function MarkdownMessage({ content }: { content: string }) {
  return (
    <div className="markdown-body text-sm text-zinc-100 break-words leading-relaxed">
      <Markdown
        remarkPlugins={[remarkGfm]}
        components={{
          a: ({ ...props }) => <a {...props} target="_blank" rel="noopener noreferrer" />,
        }}
      >
        {content}
      </Markdown>
    </div>
  )
}

const PLAN_STATUS_STYLE: Record<
  PlanStepStatus,
  { icon: string; iconClass: string; textClass: string; label: string }
> = {
  pending: {
    icon: '○',
    iconClass: 'text-zinc-500',
    textClass: 'text-zinc-400',
    label: 'pending',
  },
  in_progress: {
    icon: '●',
    iconClass: 'text-indigo-400 animate-pulse',
    textClass: 'text-zinc-100 font-medium',
    label: 'in progress',
  },
  done: {
    icon: '✓',
    iconClass: 'text-emerald-400',
    textClass: 'text-zinc-400 line-through',
    label: 'done',
  },
  failed: {
    icon: '✕',
    iconClass: 'text-rose-400',
    textClass: 'text-rose-300',
    label: 'failed',
  },
}

export function TaskPlanCard({
  steps,
  compact = false,
}: {
  steps: PlanStep[]
  compact?: boolean
}) {
  if (steps.length === 0) return null
  const doneCount = steps.filter((s) => s.status === 'done').length

  return (
    <div
      role="region"
      aria-label="In-task plan"
      className={
        compact
          ? 'rounded-lg bg-zinc-900/70 border border-zinc-800/90 px-3 py-2 space-y-1.5'
          : 'rounded-lg bg-zinc-950/80 border border-zinc-800 p-3 space-y-2'
      }
    >
      <div className="flex items-center justify-between gap-2 text-[11px] font-mono">
        <span className="uppercase tracking-wider text-zinc-400">Task Plan</span>
        <span className="text-zinc-500">
          {doneCount}/{steps.length} done
        </span>
      </div>
      <ol role="list" className="space-y-1 list-none p-0 m-0">
        {steps.map((step, idx) => {
          const style = PLAN_STATUS_STYLE[step.status] ?? PLAN_STATUS_STYLE.pending
          return (
            <li key={`${idx}-${step.title}`} className="flex items-start gap-2 text-xs">
              <span
                aria-hidden="true"
                className={`font-mono text-[11px] leading-4 shrink-0 ${style.iconClass}`}
              >
                {style.icon}
              </span>
              <span className={`min-w-0 break-words leading-4 ${style.textClass}`}>
                {step.title}
                <span className="sr-only"> ({style.label})</span>
              </span>
            </li>
          )
        })}
      </ol>
    </div>
  )
}

export function StatusBadge({ status }: { status: TaskStatus }) {
  const styles: Record<TaskStatus, string> = {
    QUEUED: 'bg-zinc-800 text-zinc-300 border-zinc-700',
    EXECUTING: 'bg-indigo-950/70 text-indigo-300 border-indigo-700/70',
    WAITING_APPROVAL: 'bg-amber-950/70 text-amber-300 border-amber-700/70',
    COMPLETED: 'bg-emerald-950/70 text-emerald-300 border-emerald-700/70',
    FAILED: 'bg-rose-950/70 text-rose-300 border-rose-700/70',
  }
  const icons: Record<TaskStatus, string> = {
    QUEUED: '○',
    EXECUTING: '◌',
    WAITING_APPROVAL: '!',
    COMPLETED: '✓',
    FAILED: '✕',
  }
  return (
    <span
      className={`inline-flex items-center gap-1.5 px-2 py-0.5 rounded-full text-[11px] font-mono border shrink-0 ${styles[status] ?? styles.QUEUED}`}
    >
      <span aria-hidden="true">{icons[status] ?? '○'}</span>
      <span>{status}</span>
    </span>
  )
}

interface ApprovalCardProps {
  approval: Approval
  isBusy: boolean
  onResolve: (approvalId: string, action: UserApprovalAction) => void
  onInspectTask?: (taskId: string) => void
  compact?: boolean
}

export function ApprovalCard({
  approval,
  isBusy,
  onResolve,
  onInspectTask,
  compact = false,
}: ApprovalCardProps) {
  const args = parseJson<Record<string, unknown>>(approval.proposed_args_json, {})

  return (
    <div
      className={
        compact
          ? 'rounded-md bg-zinc-950/90 border border-amber-800/50 p-2.5 space-y-2 text-xs'
          : 'rounded-lg bg-amber-950/20 border border-amber-800/60 p-3 space-y-2 text-xs'
      }
    >
      <div className="flex items-center justify-between gap-2">
        <span className="font-mono font-semibold text-amber-200 truncate">
          {approval.tool_name}
        </span>
        {onInspectTask ? (
          <button
            type="button"
            onClick={() => onInspectTask(approval.task_id)}
            className="text-[11px] font-mono text-indigo-300 hover:text-indigo-200 cursor-pointer shrink-0"
          >
            Inspect turn
          </button>
        ) : (
          <div className="flex items-center gap-1.5">
            <button
              type="button"
              disabled={isBusy}
              aria-label={`Approve ${approval.tool_name}`}
              onClick={() => onResolve(approval.id, 'APPROVE')}
              className="px-2.5 py-1 rounded bg-emerald-600 hover:bg-emerald-500 disabled:opacity-60 text-white font-medium cursor-pointer"
            >
              Approve
            </button>
            <button
              type="button"
              disabled={isBusy}
              aria-label={`Reject ${approval.tool_name}`}
              onClick={() => onResolve(approval.id, 'REJECT')}
              className="px-2.5 py-1 rounded bg-rose-700 hover:bg-rose-600 disabled:opacity-60 text-white font-medium cursor-pointer"
            >
              Reject
            </button>
          </div>
        )}
      </div>

      <pre
        className={`m-0 p-2 rounded text-zinc-300 overflow-x-auto max-w-full font-mono text-[11px] ${
          compact ? 'bg-zinc-900' : 'bg-zinc-950/80'
        }`}
      >
        {JSON.stringify(args, null, 2)}
      </pre>

      {onInspectTask && (
        <div className="flex items-center gap-2">
          <button
            type="button"
            disabled={isBusy}
            aria-label={`Approve ${approval.tool_name}`}
            onClick={() => onResolve(approval.id, 'APPROVE')}
            className="px-2.5 py-1 rounded bg-emerald-600 hover:bg-emerald-500 disabled:opacity-60 text-white font-medium cursor-pointer"
          >
            Approve
          </button>
          <button
            type="button"
            disabled={isBusy}
            aria-label={`Reject ${approval.tool_name}`}
            onClick={() => onResolve(approval.id, 'REJECT')}
            className="px-2.5 py-1 rounded bg-rose-700 hover:bg-rose-600 disabled:opacity-60 text-white font-medium cursor-pointer"
          >
            Reject
          </button>
        </div>
      )}
    </div>
  )
}
