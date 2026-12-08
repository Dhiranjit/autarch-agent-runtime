import type { Approval, Routine, Todo, UserApprovalAction } from '../types'
import { ApprovalCard } from './shared'

const timeFormatter = new Intl.DateTimeFormat(undefined, {
  month: 'short',
  day: 'numeric',
  hour: '2-digit',
  minute: '2-digit',
})

function formatTimestamp(iso: string | null): string | null {
  if (!iso) return null
  const date = new Date(iso)
  return Number.isNaN(date.getTime()) ? iso : timeFormatter.format(date)
}

interface TodoListPanelProps {
  todos: Todo[]
  onToggle: (todo: Todo) => void
  onDelete: (todoId: string) => void
}

export function TodoListPanel({ todos, onToggle, onDelete }: TodoListPanelProps) {
  const openCount = todos.filter((t) => !t.completed).length

  return (
    <div className="space-y-3">
      <div className="flex items-center justify-between gap-2">
        <h2 className="text-sm font-semibold text-zinc-100 m-0">Todo List</h2>
        <span className="text-xs font-mono text-zinc-400">{openCount} open</span>
      </div>
      {todos.length === 0 ? (
        <p className="text-xs text-zinc-500 m-0">No saved to-dos yet.</p>
      ) : (
        <ul role="list" className="space-y-2 list-none p-0 m-0">
          {todos.map((todo) => {
            const remindLabel = formatTimestamp(todo.remind_at)
            return (
              <li
                key={todo.id}
                className="rounded-lg bg-zinc-950/70 border border-zinc-800 p-3 flex items-start gap-2.5"
              >
                <input
                  type="checkbox"
                  checked={todo.completed}
                  aria-label={`Mark "${todo.title}" as ${todo.completed ? 'incomplete' : 'complete'}`}
                  onChange={() => onToggle(todo)}
                  className="mt-0.5 accent-indigo-500 cursor-pointer shrink-0"
                />
                <div className="min-w-0 flex-1 space-y-1">
                  <p
                    className={`text-xs font-medium m-0 break-words ${
                      todo.completed ? 'line-through text-zinc-500' : 'text-zinc-200'
                    }`}
                  >
                    {todo.title}
                  </p>
                  {todo.description && (
                    <p className="text-[11px] text-zinc-400 m-0 break-words">{todo.description}</p>
                  )}
                  {remindLabel && (
                    <div className="flex items-center gap-1.5 text-[11px] font-mono">
                      <span
                        className={`px-1.5 py-0.5 rounded border ${
                          todo.reminded_at && !todo.completed
                            ? 'bg-amber-950/60 text-amber-300 border-amber-700/60'
                            : 'bg-zinc-900 text-zinc-400 border-zinc-800'
                        }`}
                      >
                        {todo.reminded_at ? `Reminded · ${remindLabel}` : `Remind · ${remindLabel}`}
                      </span>
                    </div>
                  )}
                </div>
                <button
                  type="button"
                  aria-label={`Delete "${todo.title}"`}
                  onClick={() => onDelete(todo.id)}
                  className="text-xs text-zinc-500 hover:text-rose-400 px-1 cursor-pointer shrink-0"
                >
                  ✕
                </button>
              </li>
            )
          })}
        </ul>
      )}
    </div>
  )
}

interface RoutinesPanelProps {
  routines: Routine[]
  onToggle: (routine: Routine) => void
  onDelete: (routineId: string) => void
}

export function RoutinesPanel({ routines, onToggle, onDelete }: RoutinesPanelProps) {
  const activeCount = routines.filter((r) => r.enabled).length

  return (
    <div className="space-y-3">
      <div className="flex items-center justify-between gap-2">
        <h2 className="text-sm font-semibold text-zinc-100 m-0">Routines</h2>
        <span className="text-xs font-mono text-zinc-400">{activeCount} active</span>
      </div>
      {routines.length === 0 ? (
        <p className="text-xs text-zinc-500 m-0">No scheduled routines yet.</p>
      ) : (
        <ul role="list" className="space-y-2 list-none p-0 m-0">
          {routines.map((routine) => {
            const nextRunLabel = formatTimestamp(routine.next_run_at)
            const scheduleLabel =
              routine.schedule_type === 'cron'
                ? `${routine.cron_expr ?? ''} (${routine.timezone})`
                : 'one-shot'
            return (
              <li
                key={routine.id}
                className="rounded-lg bg-zinc-950/70 border border-zinc-800 p-3 flex items-start gap-2.5"
              >
                <input
                  type="checkbox"
                  checked={routine.enabled}
                  aria-label={`${routine.enabled ? 'Disable' : 'Enable'} routine "${routine.name}"`}
                  onChange={() => onToggle(routine)}
                  className="mt-0.5 accent-indigo-500 cursor-pointer shrink-0"
                />
                <div className="min-w-0 flex-1 space-y-1">
                  <div className="flex items-center gap-2 flex-wrap">
                    <p
                      className={`text-xs font-medium m-0 break-words ${
                        routine.enabled ? 'text-zinc-200' : 'text-zinc-500'
                      }`}
                    >
                      {routine.name}
                    </p>
                    <span className="text-[10px] font-mono px-1.5 py-0.5 rounded bg-zinc-900 text-zinc-400 border border-zinc-800">
                      {scheduleLabel}
                    </span>
                  </div>
                  <p className="text-[11px] text-zinc-400 m-0 break-words">{routine.prompt}</p>
                  {nextRunLabel && (
                    <p className="text-[11px] font-mono text-indigo-300/90 m-0">
                      Next run: {nextRunLabel}
                    </p>
                  )}
                </div>
                <button
                  type="button"
                  aria-label={`Delete routine "${routine.name}"`}
                  onClick={() => onDelete(routine.id)}
                  className="text-xs text-zinc-500 hover:text-rose-400 px-1 cursor-pointer shrink-0"
                >
                  ✕
                </button>
              </li>
            )
          })}
        </ul>
      )}
    </div>
  )
}

interface ApprovalsPanelProps {
  approvals: Approval[]
  resolvingId: string | null
  onResolve: (approvalId: string, action: UserApprovalAction) => void
  onInspectTask: (taskId: string) => void
}

export function ApprovalsPanel({
  approvals,
  resolvingId,
  onResolve,
  onInspectTask,
}: ApprovalsPanelProps) {
  return (
    <div className="space-y-3">
      <div className="flex items-center justify-between gap-2">
        <h2 className="text-sm font-semibold text-zinc-100 m-0">Pending Approvals</h2>
        <span
          className={`text-xs font-mono ${
            approvals.length > 0 ? 'text-amber-300' : 'text-zinc-500'
          }`}
        >
          {approvals.length} pending
        </span>
      </div>
      {approvals.length === 0 ? (
        <p className="text-xs text-zinc-500 m-0">No approvals waiting.</p>
      ) : (
        <ul role="list" className="space-y-2.5 list-none p-0 m-0">
          {approvals.map((approval) => (
            <li key={approval.id}>
              <ApprovalCard
                approval={approval}
                isBusy={resolvingId === approval.id}
                onResolve={onResolve}
                onInspectTask={onInspectTask}
              />
            </li>
          ))}
        </ul>
      )}
    </div>
  )
}
