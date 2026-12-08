export type TaskStatus =
  | 'QUEUED'
  | 'EXECUTING'
  | 'WAITING_APPROVAL'
  | 'COMPLETED'
  | 'FAILED'

export type ApprovalStatus = 'PENDING' | 'APPROVED' | 'REJECTED'

export type UserApprovalAction = 'APPROVE' | 'REJECT'

export type PlanStepStatus = 'pending' | 'in_progress' | 'done' | 'failed'

export interface PlanStep {
  title: string
  status: PlanStepStatus
}

export interface Task {
  id: string
  source_type: string
  status: TaskStatus
  context_json: string
  messages_json?: string
  plan_json?: string
  result_json: string
  created_at: string
  updated_at: string
}

export interface Approval {
  id: string
  task_id: string
  tool_call_id: string
  tool_name: string
  proposed_args_json: string
  status: ApprovalStatus
  resolved_by: string | null
  created_at: string
  resolved_at: string | null
}

export interface ToolInfo {
  name: string
  description: string
  risk_level?: number
}

export interface Todo {
  id: string
  title: string
  description: string
  completed: boolean
  remind_at: string | null
  reminded_at: string | null
  created_at: string
}

export interface Routine {
  id: string
  name: string
  prompt: string
  schedule_type: 'cron' | 'once'
  cron_expr: string | null
  timezone: string
  enabled: boolean
  next_run_at: string | null
  last_run_at: string | null
  created_at: string
}

export interface ReminderNotification {
  todo_id: string
  title: string
  description: string
  remind_at: string | null
  reminded_at: string | null
}

export interface ToolResultRecord {
  tool_call_id?: string
  tool_name: string
  args: Record<string, unknown>
  success: boolean
  output: unknown
  status?: string
}

export interface AgentStepRecord {
  step: number
  thought: string
  tool_results: ToolResultRecord[]
}

export interface TaskResultPayload {
  message?: string
  error?: string
  steps?: AgentStepRecord[]
}

export type SSEEventType =
  | 'task_updated'
  | 'task_plan_updated'
  | 'agent_step'
  | 'workflow_step'
  | 'subagent_step'
  | 'tool_called'
  | 'tool_result'
  | 'approval_requested'
  | 'approval_resolved'
  | 'reminder_due'
  | 'routine_triggered'

export interface SSEEnvelope {
  event_type: SSEEventType
  payload: Record<string, unknown>
  timestamp: string
}
