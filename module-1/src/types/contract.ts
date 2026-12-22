export type PedagogicalLevel =
  | 'BASIC_HINT'
  | 'DETAILED_EXPLANATION'
  | 'SOLUTION';

export type ScopeMode = 'SELECTION' | 'ACTIVE_FILE';
export type ContextMode = 'FILE' | 'FILES' | 'PROJECT';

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
}

export interface ProjectFileContext {
  relative_path: string;
  content: string;
  diagnostics: DiagnosticItem[];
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
  terminal_round: number;
  file_context: FileContext;
  project_files?: ProjectFileContext[];
  context_mode?: ContextMode;
  workspace_files?: string[];
}

export interface ReferenceItem {
  title: string;
  source: string;
  programming_language: string;
}

export interface FindingLocation {
  relative_path: string | null;
  line: number | null;
}

export interface AnalysisFinding {
  category:
    | 'SYNTAX'
    | 'TYPE'
    | 'NAME_RESOLUTION'
    | 'RUNTIME'
    | 'LOGIC'
    | 'BUSINESS_RULE'
    | 'ENVIRONMENT_DEPENDENCY'
    | 'UNKNOWN';
  error_type: string;
  error_code: string | null;
  error_location: FindingLocation | null;
  root_cause: string;
  finding_status:
    | 'CONFIRMED'
    | 'SUSPECTED'
    | 'INSUFFICIENT_EVIDENCE'
    | 'NO_VIOLATION_OBSERVED';
  confidence: number;
  evidence: string[];
  sources: string[];
}

export interface SuggestedCodeTargetRange {
  relative_path: string;
  start_line: number;
  end_line: number;
}

export interface AnalysisValidation {
  status: 'passed' | 'failed';
  retries: number;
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
  target_range?: SuggestedCodeTargetRange | null;
  target_range_invalid?: boolean;
  confidence?: number | null;
  analysis_limitations?: string[];
  validation?: AnalysisValidation | null;
  findings?: AnalysisFinding[];
  references: ReferenceItem[];
  required_context?: string[];
  terminal_command?: string | null;
  error: ApiErrorPayload | string | null;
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
}

export type HealthLevel = 'mock' | 'healthy' | 'degraded' | 'unhealthy';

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
  target_range?: SuggestedCodeTargetRange | null;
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
