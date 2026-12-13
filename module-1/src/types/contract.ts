export type PedagogicalLevel =
  | 'BASIC_HINT'
  | 'DETAILED_EXPLANATION'
  | 'SOLUTION';

export type ScopeMode = 'SELECTION' | 'FULL_FILE';

export interface DiagnosticItem {
  message: string;
  severity: 'Error';
  file: string;
  start_line: number;
  start_column: number;
  end_line: number;
  end_column: number;
  source: string;
}

export interface FileContext {
  relative_path: string;
  scope_mode: ScopeMode;
  start_line: number;
  end_line: number;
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
  use_user_docs: boolean;
}

export interface ReferenceItem {
  title: string;
  source: string;
  programming_language: string;
  snippet: string;
}

export interface AnalyzeDebugResponse {
  request_id: string;
  session_id: string;
  status: string;
  level: PedagogicalLevel;
  answer: string;
  suggested_code: string | null;
  references: ReferenceItem[];
  error: string | null;
}

export interface ContextPreview {
  relative_path: string;
  scope_mode: ScopeMode;
  start_line: number;
  end_line: number;
  language: string;
  error_count: number;
}

export interface BackendHealthStatus {
  mode: 'mock' | 'backend';
  online: boolean;
  backendUrl?: string;
  detail?: string;
}
