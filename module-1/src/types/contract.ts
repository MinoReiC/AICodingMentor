export type PedagogicalLevel =
  | 'BASIC_HINT'
  | 'DETAILED_EXPLANATION'
  | 'SOLUTION';

export type AnalysisMode = 'AUTO' | 'STANDARD' | 'BUSINESS_DOCS';
export type ResolvedAnalysisMode = 'STANDARD' | 'BUSINESS_DOCS';

export type ScopeMode = 'SELECTION' | 'ACTIVE_FILE';

export type DiagnosticSeverityLabel =
  | 'Error'
  | 'Warning'
  | 'Information'
  | 'Hint';

export interface DiagnosticItem {
  message: string;
  severity: DiagnosticSeverityLabel;
  file: string;
  start_line: number;
  start_column: number;
  end_line: number;
  end_column: number;
  code: string | number | null;
  source: string;
}

export interface FileContext {
  relative_path: string;
  scope_mode: ScopeMode;
  start_line: number;
  end_line: number;
  document_version: number;
  cursor_line?: number;
}

export interface AnalyzeDebugRequest {
  request_id: string;
  session_id: string | null;
  message: string;
  code: string;
  language: string;
  selected_level: PedagogicalLevel;
  diagnostics: DiagnosticItem[];
  terminal_log: string | null;
  file_context: FileContext;
  use_user_docs?: boolean;
  analysis_mode?: AnalysisMode;
  selected_document_ids?: string[];
  debug_runtime_state?: DebugRuntimeState | null;
  user_hypothesis?: string | null;
}

export interface DebugRuntimeState {
  session_name: string;
  session_type?: string;
  stopped_reason?: string;
  file_path?: string;
  line?: number;
  frame_name?: string;
  stack_frames?: Array<{ name: string; file: string; line: number }>;
  variables: Record<string, string>;
  captured_at?: string;
}

export interface MistakeStatItem {
  language: string;
  error_category: string;
  count: number;
  last_error_type?: string | null;
  last_seen_at?: string | null;
}

export interface UserMistakesResponse {
  client_id: string;
  mistakes: MistakeStatItem[];
  total_recorded: number;
  storage_backend: string;
}

export interface ReferenceItem {
  title: string;
  source: string;
  programming_language: string;
}

export interface ApiErrorPayload {
  code?: string;
  message?: string;
}

export interface DebugAnalyzeResponse {
  request_id: string;
  session_id: string;
  status: string;
  level: PedagogicalLevel;
  answer: string;
  suggested_code: string | null;
  references: ReferenceItem[];
  analysis_mode?: ResolvedAnalysisMode;
  used_user_docs?: string[];
  error_category?: string | null;
  hypothesis_feedback?: string | null;
  agent_trace?: Record<string, unknown> | null;
  error: ApiErrorPayload | string | null;
}

export interface UserDocumentItem {
  document_id: string;
  scope: 'USER' | 'GLOBAL';
  user_id: string | null;
  file_name: string;
  file_type: 'pdf' | 'docx' | 'txt' | 'md';
  file_size_bytes: number;
  status: 'PROCESSING' | 'SUCCESS' | 'FAILED';
  chunk_count: number;
  error_message: string | null;
  created_at: string;
  updated_at: string;
}

export interface DocumentListResponse {
  user_id?: string;
  documents: UserDocumentItem[];
}

export interface CapturedTerminalError {
  commandLine: string;
  exitCode: number | undefined;
  terminalName: string;
  sanitizedLog: string;
  lineCount: number;
  capturedAt: string;
}

export type AnalyzeDebugResponse = DebugAnalyzeResponse;

export interface ContextPreview {
  relative_path: string;
  scope_mode: ScopeMode;
  start_line: number;
  end_line: number;
  document_version: number;
  language: string;
  error_count: number;
  line_count: number;
  cursor_line?: number;
}

export type HealthLevel = 'mock' | 'checking' | 'healthy' | 'degraded' | 'unhealthy';

export interface BackendHealthStatus {
  mode: 'mock' | 'backend';
  status: HealthLevel;
  online: boolean;
  backendUrl?: string;
  version?: string;
  timestamp?: string;
  components?: Record<string, string>;
  downComponents?: string[];
  detail?: string;
}

export interface SessionSummary {
  session_id: string;
  title: string;
  language: string;
  status?: string;
  created_at: string;
  updated_at: string;
  message_count?: number;
}

export interface SessionHistoryMessage {
  message_id?: string;
  role: 'user' | 'assistant';
  level?: PedagogicalLevel | string | null;
  content: string;
  suggested_code?: string | null;
  references?: ReferenceItem[];
  file_context?: FileContext | null;
  created_at?: string;
}

export interface SessionDetailResponse {
  session_id: string;
  title: string;
  language: string;
  status?: string;
  created_at: string;
  updated_at: string;
  messages: SessionHistoryMessage[];
}

export interface SessionListResponse {
  sessions: SessionSummary[];
  total?: number;
  limit?: number;
  offset?: number;
}
