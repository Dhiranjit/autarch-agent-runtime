import type { Approval, TaskStatus, UserApprovalAction } from '../types'
import { parseJson } from '../utils'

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
