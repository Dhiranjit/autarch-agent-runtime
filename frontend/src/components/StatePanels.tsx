import type { Approval, Todo, UserApprovalAction } from '../types'
import { ApprovalCard } from './shared'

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
          {todos.map((todo) => (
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
              <div className="min-w-0 flex-1 space-y-0.5">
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
          ))}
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
