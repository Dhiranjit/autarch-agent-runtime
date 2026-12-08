import { useCallback, useEffect, useMemo, useState } from 'react'
import {
  createTask,
  deleteRoutine,
  deleteTodo,
  getApprovals,
  getRoutines,
  getTasks,
  getTodos,
  getTools,
  resolveApproval,
  subscribeSSE,
  updateRoutine,
  updateTodo,
} from './api'
import { ChatPanel } from './components/ChatPanel'
import { LiveExecutionPanel } from './components/LiveExecutionPanel'
import { ApprovalsPanel, RoutinesPanel, TodoListPanel } from './components/StatePanels'
import type {
  Approval,
  ReminderNotification,
  Routine,
  SSEEnvelope,
  Task,
  Todo,
  ToolInfo,
  UserApprovalAction,
} from './types'

type InspectorTab = 'execution' | 'todos' | 'routines' | 'approvals'

const STATE_MUTATING_TOOLS = new Set([
  'todo_create',
  'todo_update',
  'routine_create',
  'routine_update',
  'routine_delete',
])

export function App() {
  const [tasks, setTasks] = useState<Task[]>([])
  const [todos, setTodos] = useState<Todo[]>([])
  const [routines, setRoutines] = useState<Routine[]>([])
  const [reminders, setReminders] = useState<ReminderNotification[]>([])
  const [approvals, setApprovals] = useState<Approval[]>([])
  const [resolvingId, setResolvingId] = useState<string | null>(null)
  const [tools, setTools] = useState<ToolInfo[]>([])
  const [selectedTaskId, setSelectedTaskId] = useState<string | null>(null)
  const [activeTab, setActiveTab] = useState<InspectorTab>('execution')
  const [eventsByTask, setEventsByTask] = useState<Record<string, SSEEnvelope[]>>({})
  const [prompt, setPrompt] = useState('')
  const [formError, setFormError] = useState<string | null>(null)
  const [isSubmitting, setIsSubmitting] = useState(false)
  const [connectionStatus, setConnectionStatus] = useState<
    'connected' | 'connecting' | 'disconnected'
  >('connecting')

  const refreshState = useCallback(async () => {
    try {
      const [taskList, pendingApprovals, todoList, routineList] = await Promise.all([
        getTasks(50),
        getApprovals('PENDING', 30).catch(() => [] as Approval[]),
        getTodos(50).catch(() => [] as Todo[]),
        getRoutines(50).catch(() => [] as Routine[]),
      ])
      setTasks(taskList)
      setApprovals(pendingApprovals)
      setTodos(todoList)
      setRoutines(routineList)
      setSelectedTaskId((current) => current ?? taskList[0]?.id ?? null)
    } catch (err) {
      console.error('Failed to refresh state', err)
    }
  }, [])

  useEffect(() => {
    let mounted = true
    const init = async () => {
      try {
        const [taskList, pendingApprovals, toolList, todoList, routineList] = await Promise.all([
          getTasks(50),
          getApprovals('PENDING', 30).catch(() => [] as Approval[]),
          getTools().catch(() => [] as ToolInfo[]),
          getTodos(50).catch(() => [] as Todo[]),
          getRoutines(50).catch(() => [] as Routine[]),
        ])
        if (!mounted) return
        setTasks(taskList)
        setApprovals(pendingApprovals)
        setSelectedTaskId((current) => current ?? taskList[0]?.id ?? null)
        setTools(toolList)
        setTodos(todoList)
        setRoutines(routineList)
      } catch (err) {
        console.error('Failed to load initial state', err)
      }
    }
    void init()

    const unsubscribe = subscribeSSE(
      (event) => {
        const taskId = typeof event.payload.task_id === 'string' ? event.payload.task_id : null
        if (taskId) {
          setEventsByTask((prev) => ({
            ...prev,
            [taskId]: [...(prev[taskId] ?? []), event],
          }))
        }
        if (event.event_type === 'reminder_due') {
          const todoId = String(event.payload.todo_id ?? '')
          const title = String(event.payload.title ?? 'Reminder')
          const description = String(event.payload.description ?? '')
          const remindAt =
            typeof event.payload.remind_at === 'string' ? event.payload.remind_at : null
          const remindedAt =
            typeof event.payload.reminded_at === 'string' ? event.payload.reminded_at : null
          setReminders((prev) =>
            prev.some((r) => r.todo_id === todoId)
              ? prev
              : [
                  {
                    todo_id: todoId,
                    title,
                    description,
                    remind_at: remindAt,
                    reminded_at: remindedAt,
                  },
                  ...prev,
                ]
          )
          void refreshState()
          return
        }
        if (
          event.event_type === 'task_updated' ||
          event.event_type === 'approval_requested' ||
          event.event_type === 'approval_resolved' ||
          event.event_type === 'routine_triggered' ||
          (event.event_type === 'tool_result' &&
            typeof event.payload.tool_name === 'string' &&
            STATE_MUTATING_TOOLS.has(event.payload.tool_name))
        ) {
          void refreshState()
        }
      },
      (status) => setConnectionStatus(status)
    )

    return () => {
      mounted = false
      unsubscribe()
    }
  }, [refreshState])

  const submitMessage = async () => {
    const trimmed = prompt.trim()
    if (!trimmed) {
      setFormError('Type a message to send to Autarch.')
      return
    }

    setIsSubmitting(true)
    setFormError(null)
    try {
      const res = await createTask(trimmed)
      setPrompt('')
      setSelectedTaskId(res.task_id)
      await refreshState()
    } catch (err) {
      setFormError(err instanceof Error ? err.message : 'Failed to send message.')
    } finally {
      setIsSubmitting(false)
    }
  }

  const handleResolveApproval = async (
    approvalId: string,
    action: UserApprovalAction
  ) => {
    setResolvingId(approvalId)
    try {
      await resolveApproval(approvalId, action)
      await refreshState()
    } catch (err) {
      console.error('Failed to resolve approval', err)
    } finally {
      setResolvingId(null)
    }
  }

  const handleToggleTodo = async (todo: Todo) => {
    try {
      const updated = await updateTodo(todo.id, !todo.completed)
      setTodos((prev) => prev.map((t) => (t.id === updated.id ? updated : t)))
    } catch (err) {
      console.error('Failed to toggle todo', err)
    }
  }

  const handleDeleteTodo = async (todoId: string) => {
    try {
      await deleteTodo(todoId)
      setTodos((prev) => prev.filter((t) => t.id !== todoId))
      setReminders((prev) => prev.filter((r) => r.todo_id !== todoId))
    } catch (err) {
      console.error('Failed to delete todo', err)
    }
  }

  const handleToggleRoutine = async (routine: Routine) => {
    try {
      const updated = await updateRoutine(routine.id, { enabled: !routine.enabled })
      setRoutines((prev) => prev.map((r) => (r.id === updated.id ? updated : r)))
    } catch (err) {
      console.error('Failed to toggle routine', err)
    }
  }

  const handleDeleteRoutine = async (routineId: string) => {
    try {
      await deleteRoutine(routineId)
      setRoutines((prev) => prev.filter((r) => r.id !== routineId))
    } catch (err) {
      console.error('Failed to delete routine', err)
    }
  }

  const inspectTask = (taskId: string) => {
    setSelectedTaskId(taskId)
    setActiveTab('execution')
  }

  const chronologicalTasks = useMemo(() => [...tasks].reverse(), [tasks])
  const selectedTask = tasks.find((t) => t.id === selectedTaskId) ?? tasks[0] ?? null
  const openTodoCount = todos.filter((t) => !t.completed).length
  const activeRoutineCount = routines.filter((r) => r.enabled).length

  return (
    <div className="h-screen bg-[#090a0f] text-zinc-100 flex flex-col overflow-hidden font-sans">
      <header className="border-b border-zinc-800/80 bg-zinc-950/90 backdrop-blur-md shrink-0 px-5 py-3 flex items-center justify-between gap-4">
        <div className="flex items-center gap-3 min-w-0">
          <div
            aria-hidden="true"
            className="w-8 h-8 rounded-lg bg-indigo-600 flex items-center justify-center font-bold text-white text-sm shrink-0"
          >
            A
          </div>
          <div className="min-w-0">
            <h1 className="text-sm font-bold text-zinc-100 leading-tight m-0 truncate">
              Autarch
            </h1>
            <p className="text-xs text-zinc-400 m-0 truncate">
              Personal AI Assistant · Chat &amp; Live Runtime Inspector
            </p>
          </div>
        </div>

        <div className="flex items-center gap-2.5 shrink-0">
          {approvals.length > 0 && (
            <button
              type="button"
              onClick={() => setActiveTab('approvals')}
              className="text-xs font-mono bg-amber-950/60 text-amber-300 border border-amber-700/70 px-2.5 py-1 rounded-full cursor-pointer hover:bg-amber-950 transition-colors"
            >
              {approvals.length} pending approval{approvals.length > 1 ? 's' : ''}
            </button>
          )}
          <div className="flex items-center gap-2 text-xs font-mono bg-zinc-900 px-3 py-1 rounded-full border border-zinc-800">
            <span
              aria-hidden="true"
              className={`w-2 h-2 rounded-full ${
                connectionStatus === 'connected'
                  ? 'bg-emerald-500'
                  : connectionStatus === 'connecting'
                  ? 'bg-amber-400'
                  : 'bg-rose-500'
              }`}
            />
            <span className="text-zinc-300 capitalize">SSE: {connectionStatus}</span>
          </div>
        </div>
      </header>

      {reminders.length > 0 && (
        <div
          role="region"
          aria-label="Due reminders"
          aria-live="polite"
          className="border-b border-amber-800/60 bg-amber-950/40 px-5 py-2 space-y-1.5 shrink-0"
        >
          {reminders.map((reminder) => (
            <div
              key={reminder.todo_id}
              className="max-w-7xl mx-auto flex items-center justify-between gap-3 text-xs"
            >
              <div className="min-w-0 flex items-center gap-2">
                <span className="font-mono uppercase text-[10px] px-1.5 py-0.5 rounded bg-amber-900/70 text-amber-200 border border-amber-700/60 shrink-0">
                  Reminder
                </span>
                <span className="font-medium text-amber-100 truncate">{reminder.title}</span>
                {reminder.description && (
                  <span className="text-amber-200/80 truncate">— {reminder.description}</span>
                )}
              </div>
              <button
                type="button"
                aria-label={`Dismiss reminder "${reminder.title}"`}
                onClick={() =>
                  setReminders((prev) => prev.filter((r) => r.todo_id !== reminder.todo_id))
                }
                className="text-amber-300 hover:text-amber-100 px-1.5 py-0.5 cursor-pointer shrink-0"
              >
                Dismiss
              </button>
            </div>
          ))}
        </div>
      )}

      <main className="flex-1 min-h-0 max-w-7xl w-full mx-auto p-4 lg:p-5 grid grid-cols-1 lg:grid-cols-12 gap-5 overflow-hidden">
        <ChatPanel
          tasks={chronologicalTasks}
          selectedTaskId={selectedTask?.id ?? null}
          eventsByTask={eventsByTask}
          approvals={approvals}
          resolvingId={resolvingId}
          prompt={prompt}
          formError={formError}
          isSubmitting={isSubmitting}
          onPromptChange={(value) => {
            setPrompt(value)
            if (formError) setFormError(null)
          }}
          onSubmit={() => void submitMessage()}
          onInspectTask={inspectTask}
          onResolveApproval={(id, action) => void handleResolveApproval(id, action)}
        />

        <aside className="lg:col-span-5 flex flex-col min-h-0 bg-zinc-900/60 border border-zinc-800 rounded-xl overflow-hidden">
          <div
            role="tablist"
            aria-label="Runtime inspector panels"
            className="px-3 pt-2.5 border-b border-zinc-800 flex items-center gap-1 shrink-0"
          >
            <button
              type="button"
              role="tab"
              aria-selected={activeTab === 'execution'}
              onClick={() => setActiveTab('execution')}
              className={`px-3 py-2 text-xs font-medium rounded-t-lg border-b-2 transition-colors cursor-pointer ${
                activeTab === 'execution'
                  ? 'border-indigo-500 text-zinc-100 bg-zinc-950/60'
                  : 'border-transparent text-zinc-400 hover:text-zinc-200'
              }`}
            >
              Live Execution
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={activeTab === 'todos'}
              onClick={() => setActiveTab('todos')}
              className={`px-3 py-2 text-xs font-medium rounded-t-lg border-b-2 transition-colors cursor-pointer flex items-center gap-1.5 ${
                activeTab === 'todos'
                  ? 'border-indigo-500 text-zinc-100 bg-zinc-950/60'
                  : 'border-transparent text-zinc-400 hover:text-zinc-200'
              }`}
            >
              <span>Todos</span>
              <span className="text-[11px] font-mono text-zinc-400">({openTodoCount})</span>
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={activeTab === 'routines'}
              onClick={() => setActiveTab('routines')}
              className={`px-3 py-2 text-xs font-medium rounded-t-lg border-b-2 transition-colors cursor-pointer flex items-center gap-1.5 ${
                activeTab === 'routines'
                  ? 'border-indigo-500 text-zinc-100 bg-zinc-950/60'
                  : 'border-transparent text-zinc-400 hover:text-zinc-200'
              }`}
            >
              <span>Routines</span>
              <span className="text-[11px] font-mono text-zinc-400">({activeRoutineCount})</span>
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={activeTab === 'approvals'}
              onClick={() => setActiveTab('approvals')}
              className={`px-3 py-2 text-xs font-medium rounded-t-lg border-b-2 transition-colors cursor-pointer flex items-center gap-1.5 ${
                activeTab === 'approvals'
                  ? 'border-indigo-500 text-zinc-100 bg-zinc-950/60'
                  : 'border-transparent text-zinc-400 hover:text-zinc-200'
              }`}
            >
              <span>Approvals</span>
              <span
                className={`text-[11px] font-mono ${
                  approvals.length > 0 ? 'text-amber-300' : 'text-zinc-500'
                }`}
              >
                ({approvals.length})
              </span>
            </button>
          </div>

          <div className="flex-1 min-h-0 overflow-y-auto p-4 space-y-4">
            {activeTab === 'execution' && (
              <LiveExecutionPanel
                task={selectedTask}
                liveEvents={selectedTask ? eventsByTask[selectedTask.id] ?? [] : []}
                tools={tools}
              />
            )}

            {activeTab === 'todos' && (
              <TodoListPanel
                todos={todos}
                onToggle={(todo) => void handleToggleTodo(todo)}
                onDelete={(id) => void handleDeleteTodo(id)}
              />
            )}

            {activeTab === 'routines' && (
              <RoutinesPanel
                routines={routines}
                onToggle={(routine) => void handleToggleRoutine(routine)}
                onDelete={(id) => void handleDeleteRoutine(id)}
              />
            )}

            {activeTab === 'approvals' && (
              <ApprovalsPanel
                approvals={approvals}
                resolvingId={resolvingId}
                onResolve={(id, action) => void handleResolveApproval(id, action)}
                onInspectTask={inspectTask}
              />
            )}
          </div>
        </aside>
      </main>
    </div>
  )
}

export default App
