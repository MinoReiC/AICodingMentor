import { randomBytes, randomUUID } from 'crypto';
import * as vscode from 'vscode';
import {
  isApiClientError,
  MAX_PAYLOAD_BYTES,
  MentorApiClient,
} from '../services/apiClient';
import { ContextCollector } from '../services/contextCollector';
import { SuggestedCodeContentProvider } from '../services/diffProvider';
import { sanitizeTerminalLog } from '../services/sanitizer';
import {
  isSafeDiagnosticCommand,
  MAX_TERMINAL_ROUNDS,
} from '../services/terminalCommands';
import {
  MAX_PROJECT_CONTEXT_FILES,
  MAX_ANALYSIS_CONTEXT_BYTES,
  WorkspaceContextCollector,
  WorkspaceContextError,
} from '../services/workspaceContextCollector';
import {
  AnalyzeDebugRequest,
  AnalysisValidation,
  AnalysisFinding,
  BackendHealthStatus,
  ContextPreview,
  FileContext,
  PedagogicalLevel,
  ReferenceItem,
  SessionSummary,
  SuggestedCodeTargetRange,
} from '../types/contract';

interface UserChatMessage {
  id: string;
  role: 'user';
  text: string;
  level: PedagogicalLevel;
  fileContext: FileContext;
  errorCount: number;
  timestamp: string;
}

interface AssistantChatMessage {
  id: string;
  role: 'assistant';
  level: PedagogicalLevel;
  answer: string;
  suggestedCode: string | null;
  confidence?: number | null;
  analysisLimitations?: string[];
  validation?: AnalysisValidation | null;
  findings: AnalysisFinding[];
  references: ReferenceItem[];
  fileContext?: FileContext | null;
  targetRange?: SuggestedCodeTargetRange | null;
  targetApplicable?: boolean;
  timestamp: string;
}

interface SuggestedCodeTarget {
  range: SuggestedCodeTargetRange;
  allowedFiles: string[];
  originalText: string;
}

function normalizeRelativePath(relativePath: string): string {
  return relativePath.replace(/\\/g, '/');
}

interface ErrorChatMessage {
  id: string;
  role: 'error';
  text: string;
  retryable?: boolean;
  timestamp: string;
}

interface InfoChatMessage {
  id: string;
  role: 'info';
  text: string;
  timestamp: string;
}

interface ContextRequestChatMessage {
  id: string;
  role: 'contextRequest';
  answer: string;
  requiredContext: string[];
  powershellCommand: string;
  status: 'pending' | 'reading' | 'allowed' | 'denied' | 'error';
  timestamp: string;
}

interface TerminalRequestChatMessage {
  id: string;
  role: 'terminalRequest';
  answer: string;
  command: string;
  status:
    | 'pending'
    | 'running'
    | 'completed'
    | 'denied'
    | 'cancelled'
    | 'unavailable'
    | 'error';
  timestamp: string;
}

type ChatMessage =
  | UserChatMessage
  | AssistantChatMessage
  | ErrorChatMessage
  | InfoChatMessage
  | ContextRequestChatMessage
  | TerminalRequestChatMessage;

interface PendingContextRequest {
  payload: AnalyzeDebugRequest;
  capturedSelectionRange: vscode.Range | null;
  contextRound: number;
}

interface PendingTerminalRequest {
  payload: AnalyzeDebugRequest;
  capturedSelectionRange: vscode.Range | null;
  contextRound: number;
}

interface PendingRetryPayload {
  message: string;
  selectedLevel: PedagogicalLevel;
  rawTerminalLog: string | null;
  includeTerminal: boolean;
  projectFileUris: vscode.Uri[];
  workspaceFiles: string[];
}

export interface SidebarRuntimeSettings {
  includeTerminalByDefault: boolean;
  autoCollectDiagnostics: boolean;
  autoCollectRelatedFiles: boolean;
}

type WebviewIncomingMessage =
  | { command?: 'ready'; type?: 'ready' }
  | {
      command?: 'sendMessage';
      type?: 'sendMessage';
      message: string;
      selectedLevel: PedagogicalLevel;
      terminalLog?: string | null;
      includeTerminal?: boolean;
    }
  | { command?: 'retryLast'; type?: 'retryLast' }
  | { command?: 'cancelRequest'; type?: 'cancelRequest' }
  | { command?: 'allowContextRequest'; type?: 'allowContextRequest'; requestId: string }
  | { command?: 'denyContextRequest'; type?: 'denyContextRequest'; requestId: string }
  | { command?: 'allowTerminalRequest'; type?: 'allowTerminalRequest'; requestId: string }
  | { command?: 'denyTerminalRequest'; type?: 'denyTerminalRequest'; requestId: string }
  | { command?: 'selectLevel'; type?: 'selectLevel'; selectedLevel: PedagogicalLevel }
  | { command?: 'setIncludeTerminal'; type?: 'setIncludeTerminal'; includeTerminal: boolean }
  | { command?: 'selectProjectFiles'; type?: 'selectProjectFiles' }
  | { command?: 'clearProjectFiles'; type?: 'clearProjectFiles' }
  | { command?: 'setProjectContext'; type?: 'setProjectContext'; enabled: boolean }
  | { command?: 'newSession'; type?: 'newSession' }
  | { command?: 'checkHealth'; type?: 'checkHealth' }
  | { command?: 'copyText'; type?: 'copyText'; text: string }
  | {
      command?: 'applySuggestedCode';
      type?: 'applySuggestedCode';
      messageId?: string;
      suggestedCode: string;
      fileContext?: FileContext | null;
    }
  | { command?: 'listSessions'; type?: 'listSessions'; limit?: number; offset?: number }
  | { command?: 'loadSession'; type?: 'loadSession'; sessionId: string }
  | { command?: 'deleteSession'; type?: 'deleteSession'; sessionId: string };

/**
 * Manages the AI Coding Mentor Webview Sidebar, in-memory session state,
 * context preview synchronization, AbortController cancellation, safe code apply/diff,
 * session history management, and communication with MentorApiClient.
 */
export class MentorSidebarProvider implements vscode.WebviewViewProvider {
  public static readonly viewType = 'aiCodingMentor.chatView';

  private view?: vscode.WebviewView;
  private sessionId: string | null = null;
  private messages: ChatMessage[] = [];
  private isLoading = false;
  private loadingPhase = '';
  private selectedLevel: PedagogicalLevel = 'BASIC_HINT';
  private includeTerminal: boolean;
  private healthStatus: BackendHealthStatus = {
    mode: 'mock',
    status: 'mock',
    online: true,
  };
  private activeAbortController: AbortController | null = null;
  private activeRequestId: string | null = null;
  private activeTerminal: vscode.Terminal | null = null;
  private activeTerminalRequestId: string | null = null;
  private readonly cancelledTerminalRequests = new Set<string>();
  private lastFailedRequest: PendingRetryPayload | null = null;
  private readonly selectionRanges = new Map<string, vscode.Range>();
  private readonly suggestionTargets = new Map<string, SuggestedCodeTarget>();
  private readonly workspaceContextCollector = new WorkspaceContextCollector();
  private readonly pendingContextRequests = new Map<
    string,
    PendingContextRequest
  >();
  private readonly pendingTerminalRequests = new Map<
    string,
    PendingTerminalRequest
  >();
  private selectedProjectFiles: vscode.Uri[] = [];
  private workspaceFiles: string[] = [];
  private workspaceMapEnabled = true;
  private autoCollectedProjectFiles: string[] = [];

  private sessionsList: SessionSummary[] = [];
  private historyLoading = false;
  private historyError: string | null = null;

  constructor(
    private readonly contextCollector: ContextCollector,
    private readonly apiClient: MentorApiClient,
    private readonly diffProvider: SuggestedCodeContentProvider = new SuggestedCodeContentProvider(),
    private readonly getRuntimeSettings: () => SidebarRuntimeSettings = () => ({
      includeTerminalByDefault: false,
      autoCollectDiagnostics: true,
      autoCollectRelatedFiles: true,
    })
  ) {
    this.workspaceMapEnabled = Boolean(
      this.getRuntimeSettings().autoCollectRelatedFiles
    );
    this.includeTerminal = Boolean(
      this.getRuntimeSettings().includeTerminalByDefault
    );
  }

  public resolveWebviewView(
    webviewView: vscode.WebviewView,
    _context: vscode.WebviewViewResolveContext,
    _token: vscode.CancellationToken
  ): void {
    this.view = webviewView;

    webviewView.webview.options = {
      enableScripts: true,
    };

    webviewView.webview.onDidReceiveMessage((msg: WebviewIncomingMessage) => {
      void this.handleWebviewMessage(msg);
    });

    webviewView.onDidChangeVisibility(() => {
      if (webviewView.visible) {
        this.syncFullState();
        void this.refreshHealth();
      }
    });

    webviewView.webview.html = this.getHtmlForWebview(webviewView.webview);
  }

  public async resetSession(): Promise<void> {
    this.cancelOngoingRequest();
    this.sessionId = null;
    this.messages = [];
    this.isLoading = false;
    this.loadingPhase = '';
    this.lastFailedRequest = null;
    this.pendingContextRequests.clear();
    this.pendingTerminalRequests.clear();
    this.selectionRanges.clear();
    this.suggestionTargets.clear();
    this.syncFullState();
    if (this.view) {
      void this.view.webview.postMessage({
        type: 'clearTerminalLog',
        includeTerminal: Boolean(
          this.getRuntimeSettings().includeTerminalByDefault
        ),
      });
    }
  }

  public refreshContextPreview(): void {
    if (!this.view) {
      return;
    }
    const { autoCollectDiagnostics } = this.getRuntimeSettings();
    const preview: ContextPreview | null = this.contextCollector.getPreview({
      autoCollectDiagnostics,
    });
    void this.view.webview.postMessage({
      type: 'contextUpdate',
      context: preview,
    });
  }

  public syncConfigurationChanges(): void {
    const { includeTerminalByDefault, autoCollectRelatedFiles } =
      this.getRuntimeSettings();
    this.includeTerminal = Boolean(includeTerminalByDefault);
    const projectContextEnabled = Boolean(autoCollectRelatedFiles);
    if (projectContextEnabled !== this.workspaceMapEnabled) {
      this.workspaceMapEnabled = projectContextEnabled;
      this.autoCollectedProjectFiles = [];
      if (projectContextEnabled) {
        void this.workspaceContextCollector
          .collectWorkspaceMap()
          .then((workspaceFiles) => {
            if (this.workspaceMapEnabled) {
              this.workspaceFiles = workspaceFiles;
              this.syncContextSelection();
            }
          })
          .catch((error: unknown) => {
            console.error(
              'Failed to refresh project map after settings change:',
              error
            );
            void vscode.window.showWarningMessage(
              'Không thể cập nhật sơ đồ project từ cài đặt hiện tại.'
            );
          });
      } else {
        this.workspaceFiles = [];
      }
    }
    this.refreshContextPreview();
    this.syncFullState();
    void this.refreshHealth();
  }

  public async refreshHealth(): Promise<void> {
    this.healthStatus = await this.apiClient.checkHealth();
    if (this.view) {
      void this.view.webview.postMessage({
        type: 'healthUpdate',
        health: this.healthStatus,
      });
    }
  }

  public openFromEditorContext(): void {
    this.refreshContextPreview();
    if (!this.view) {
      return;
    }
    this.view.show?.(true);
    void this.view.webview.postMessage({
      type: 'focusInput',
    });
  }

  public async handleWebviewMessage(msg: WebviewIncomingMessage): Promise<void> {
    const action = msg?.command ?? msg?.type;
    try {
      switch (action) {
        case 'ready':
          if (this.workspaceMapEnabled) {
            const activePath = vscode.window.activeTextEditor
              ? vscode.workspace.asRelativePath(
                  vscode.window.activeTextEditor.document.uri,
                  true
                )
              : undefined;
            this.workspaceFiles =
              await this.workspaceContextCollector.collectWorkspaceMap(
                activePath ? [activePath] : []
              );
          }
          this.syncFullState();
          await this.refreshHealth();
          break;

        case 'newSession':
          await this.resetSession();
          break;

        case 'checkHealth':
          await this.refreshHealth();
          break;

        case 'copyText':
          if ('text' in msg && typeof msg.text === 'string' && msg.text.length > 0) {
            await vscode.env.clipboard.writeText(msg.text);
          }
          break;

        case 'sendMessage':
          if ('message' in msg) {
            await this.handleSendMessage(
              typeof msg.message === 'string' ? msg.message : '',
              msg.selectedLevel ?? this.selectedLevel,
              msg.terminalLog ?? null,
              msg.includeTerminal ?? this.includeTerminal,
              this.selectedProjectFiles.slice(),
              this.workspaceFiles.slice()
            );
          }
          break;

        case 'retryLast':
          if (this.lastFailedRequest && !this.isLoading) {
            const retryPayload = this.lastFailedRequest;
            await this.handleSendMessage(
              retryPayload.message,
              retryPayload.selectedLevel,
              retryPayload.rawTerminalLog,
              retryPayload.includeTerminal,
              retryPayload.projectFileUris.slice(),
              retryPayload.workspaceFiles.slice()
            );
          }
          break;

        case 'cancelRequest':
          this.cancelOngoingRequest();
          break;

        case 'allowContextRequest':
          if ('requestId' in msg && typeof msg.requestId === 'string') {
            await this.handleContextPermission(msg.requestId, true);
          }
          break;

        case 'denyContextRequest':
          if ('requestId' in msg && typeof msg.requestId === 'string') {
            await this.handleContextPermission(msg.requestId, false);
          }
          break;

        case 'allowTerminalRequest':
          if ('requestId' in msg && typeof msg.requestId === 'string') {
            await this.handleTerminalPermission(msg.requestId, true);
          }
          break;

        case 'denyTerminalRequest':
          if ('requestId' in msg && typeof msg.requestId === 'string') {
            await this.handleTerminalPermission(msg.requestId, false);
          }
          break;

        case 'selectLevel':
          if ('selectedLevel' in msg && msg.selectedLevel) {
            this.selectedLevel = msg.selectedLevel;
          }
          break;

        case 'setIncludeTerminal':
          if ('includeTerminal' in msg) {
            this.includeTerminal = Boolean(msg.includeTerminal);
          }
          break;

        case 'selectProjectFiles':
          await this.selectProjectFiles();
          break;

        case 'clearProjectFiles':
          this.selectedProjectFiles = [];
          this.syncContextSelection();
          break;

        case 'setProjectContext':
          if ('enabled' in msg) {
            const enabled = Boolean(msg.enabled);
            const previousEnabled = this.workspaceMapEnabled;
            this.workspaceMapEnabled = enabled;
            try {
              const workspaceFiles = enabled
                ? await this.workspaceContextCollector.collectWorkspaceMap()
                : [];
              await vscode.workspace
                .getConfiguration('aiCodingMentor')
                .update(
                  'autoCollectRelatedFiles',
                  enabled,
                  vscode.ConfigurationTarget.Global
                );
              this.workspaceFiles = workspaceFiles;
              if (!enabled) {
                this.autoCollectedProjectFiles = [];
              }
            } catch (error) {
              this.workspaceMapEnabled = previousEnabled;
              this.syncFullState();
              throw error;
            }
            this.syncFullState();
          }
          break;

        case 'applySuggestedCode':
          if ('suggestedCode' in msg && typeof msg.suggestedCode === 'string') {
            await this.handleApplySuggestedCode(
              msg.messageId,
              msg.suggestedCode,
              msg.fileContext ?? null
            );
          }
          break;

        case 'listSessions':
          await this.handleListSessions(
            'limit' in msg ? msg.limit : 20,
            'offset' in msg ? msg.offset : 0
          );
          break;

        case 'loadSession':
          if ('sessionId' in msg && typeof msg.sessionId === 'string') {
            await this.handleLoadSession(msg.sessionId);
          }
          break;

        case 'deleteSession':
          if ('sessionId' in msg && typeof msg.sessionId === 'string') {
            await this.handleDeleteSession(msg.sessionId);
          }
          break;
      }
    } catch (error) {
      console.error('[AI Coding Mentor] Unhandled Webview message error:', error);
      this.isLoading = false;
      this.loadingPhase = '';
      this.activeAbortController = null;
      this.messages.push({
        id: randomUUID(),
        role: 'error',
        text:
          error instanceof Error
            ? `Lỗi xử lý Extension Host: ${error.message}`
            : 'Đã xảy ra lỗi không mong muốn ở Extension Host.',
        timestamp: this.formatTime(),
      });
      this.syncFullState();
    }
  }

  private cancelOngoingRequest(): void {
    if (this.activeTerminal && this.activeTerminalRequestId) {
      this.cancelledTerminalRequests.add(this.activeTerminalRequestId);
      this.activeTerminal.sendText('\u0003');
    }

    const requestId = this.activeRequestId;
    this.activeRequestId = null;
    if (requestId) {
      void this.apiClient.cancelAnalysis(requestId).catch((error: unknown) => {
        console.error('Failed to send analysis cancellation to Backend:', error);
        void vscode.window.showWarningMessage(
          'Đã dừng chờ ở giao diện nhưng chưa xác nhận được yêu cầu dừng từ Backend.'
        );
      });
    }

    if (this.activeAbortController) {
      this.activeAbortController.abort();
      this.activeAbortController = null;
    }
  }

  private inferLanguageFromTerminalLog(terminalLog: string | null): string {
    if (!terminalLog) {
      return 'python';
    }
    if (
      /\.py"|Traceback \(most recent call last\)|IndexError|ZeroDivisionError|KeyError|TypeError|SyntaxError/i.test(
        terminalLog
      )
    ) {
      return 'python';
    }
    if (/\.ts"|TypeScript/i.test(terminalLog)) {
      return 'typescript';
    }
    if (/\.js"|ReferenceError|node:internal/i.test(terminalLog)) {
      return 'javascript';
    }
    return 'python';
  }

  private getLevelNumberLabel(level: PedagogicalLevel): string {
    switch (level) {
      case 'BASIC_HINT':
        return 'Level 1';
      case 'DETAILED_EXPLANATION':
        return 'Level 2';
      case 'SOLUTION':
        return 'Level 3';
      default:
        return 'Level 1';
    }
  }

  private async handleSendMessage(
    rawMessage: string,
    level: PedagogicalLevel,
    rawTerminalLog: string | null,
    includeTerminal: boolean,
    projectFileUris: vscode.Uri[] = this.selectedProjectFiles.slice(),
    workspaceFiles: string[] = this.workspaceFiles.slice()
  ): Promise<void> {
    if (this.isLoading) {
      return;
    }

    const trimmed = rawMessage.trim();
    if (!trimmed) {
      this.syncFullState();
      return;
    }

    this.selectedLevel = level;
    this.includeTerminal = Boolean(includeTerminal);

    this.isLoading = true;
    this.loadingPhase = 'Đang thu thập ngữ cảnh...';
    this.syncFullState();
    if (this.workspaceMapEnabled) {
      workspaceFiles =
        await this.workspaceContextCollector.collectWorkspaceMap([
          ...(vscode.window.activeTextEditor
            ? [
                vscode.workspace.asRelativePath(
                  vscode.window.activeTextEditor.document.uri,
                  true
                ),
              ]
            : []),
          ...projectFileUris.map((uri) =>
            vscode.workspace.asRelativePath(uri, true)
          ),
        ]);
      this.workspaceFiles = workspaceFiles;
      this.syncContextSelection();
    }

    const sanitizedTerminalLog = this.includeTerminal
      ? sanitizeTerminalLog(rawTerminalLog)
      : null;

    const { autoCollectDiagnostics } = this.getRuntimeSettings();
    const collected = this.contextCollector.collect({
      autoCollectDiagnostics,
    });
    const activeDocumentUri =
      vscode.window.activeTextEditor?.document.uri.toString();

    let code = '';
    let language = this.inferLanguageFromTerminalLog(sanitizedTerminalLog);
    let diagnostics: AnalyzeDebugRequest['diagnostics'] = [];
    let fileContext: FileContext = {
      relative_path: '(chưa mở file)',
      scope_mode: 'ACTIVE_FILE',
      start_line: 1,
      end_line: 1,
      document_version: 1,
    };
    let capturedSelectionRange: vscode.Range | null = null;

    if (collected.ok) {
      code = collected.data.code;
      language = collected.data.language;
      diagnostics = collected.data.diagnostics;
      fileContext = collected.data.file_context;
      capturedSelectionRange = collected.data.selectionRange;
    } else if (
      !this.apiClient.isMockMode() &&
      projectFileUris.length === 0 &&
      workspaceFiles.length === 0
    ) {
      this.isLoading = false;
      this.loadingPhase = '';
      void vscode.window.showWarningMessage(collected.message);
      this.messages.push({
        id: randomUUID(),
        role: 'error',
        text: collected.message,
        retryable: false,
        timestamp: this.formatTime(),
      });
      this.syncFullState();
      if (this.view) {
        void this.view.webview.postMessage({
          type: 'restoreInput',
          text: trimmed,
        });
      }
      return;
    }

    const maxCodeLines = this.apiClient.getMaxCodeLines();
    const codeLineCount = code ? code.split(/\r?\n/).length : 0;
    if (codeLineCount > maxCodeLines) {
      this.isLoading = false;
      this.loadingPhase = '';
      const warningText =
        `Đoạn code đang chọn/mở có ${codeLineCount.toLocaleString('en-US')} dòng, vượt quá giới hạn ${maxCodeLines.toLocaleString('en-US')} dòng. ` +
        `Vui lòng bôi đen riêng hàm hoặc đoạn code chứa lỗi (SELECTION) trước khi gửi.`;
      void vscode.window.showWarningMessage(warningText);
      this.messages.push({
        id: randomUUID(),
        role: 'error',
        text: warningText,
        retryable: false,
        timestamp: this.formatTime(),
      });
      this.syncFullState();
      if (this.view) {
        void this.view.webview.postMessage({
          type: 'restoreInput',
          text: trimmed,
        });
      }
      return;
    }

    let projectFiles: AnalyzeDebugRequest['project_files'] = [];
    try {
      projectFiles = await this.workspaceContextCollector.collect(
        projectFileUris.filter(
          (uri) =>
            !collected.ok ||
            uri.toString() !== activeDocumentUri
        ),
        { autoCollectDiagnostics }
      );
      this.autoCollectedProjectFiles = [];
      if (!collected.ok) {
        language =
          this.workspaceContextCollector.inferLanguage(projectFiles) ??
          language;
      } else if (this.getRuntimeSettings().autoCollectRelatedFiles) {
        const primaryEditor = vscode.window.activeTextEditor;
        if (primaryEditor) {
          const manualBytes = projectFiles.reduce(
            (total, file) =>
              total + Buffer.byteLength(file.content, 'utf8'),
            0
          );
          const relatedFiles =
            await this.workspaceContextCollector.findRelatedFiles(
              primaryEditor.document.uri,
              primaryEditor.document.getText(),
              [
                primaryEditor.document.uri,
                ...projectFileUris,
              ],
              MAX_PROJECT_CONTEXT_FILES - projectFiles.length,
              Math.max(
                0,
                MAX_ANALYSIS_CONTEXT_BYTES -
                  Buffer.byteLength(code, 'utf8') -
                  manualBytes
              ),
              { autoCollectDiagnostics }
            );
          projectFiles = [...projectFiles, ...relatedFiles];
          this.autoCollectedProjectFiles = relatedFiles.map(
            (file) => file.relative_path
          );
          this.syncContextSelection();
        }
      }
    } catch (error) {
      if (!(error instanceof WorkspaceContextError)) {
        throw error;
      }

      this.isLoading = false;
      this.loadingPhase = '';
      void vscode.window.showWarningMessage(error.message);
      this.syncFullState();
      if (this.view) {
        void this.view.webview.postMessage({
          type: 'restoreInput',
          text: trimmed,
        });
      }
      return;
    }

    if (this.workspaceMapEnabled) {
      workspaceFiles =
        await this.workspaceContextCollector.collectWorkspaceMap([
          ...(collected.ok ? [fileContext.relative_path] : []),
          ...projectFiles.map((file) => file.relative_path),
        ]);
      this.workspaceFiles = workspaceFiles;
      this.syncContextSelection();
    }

    const payload: AnalyzeDebugRequest = {
      request_id: randomUUID(),
      session_id: this.sessionId,
      message: trimmed,
      code,
      language,
      selected_level: level,
      diagnostics,
      terminal_log: sanitizedTerminalLog,
      terminal_round: 0,
      file_context: fileContext,
      project_files: projectFiles,
      context_mode:
        workspaceFiles.length > 0
          ? 'PROJECT'
          : projectFiles.length > 0
            ? 'FILES'
            : 'FILE',
      workspace_files: workspaceFiles,
    };

    const analysisContextBytes =
      Buffer.byteLength(code, 'utf8') +
      projectFiles.reduce(
        (total, file) => total + Buffer.byteLength(file.content, 'utf8'),
        0
      );
    if (analysisContextBytes > MAX_ANALYSIS_CONTEXT_BYTES) {
      this.isLoading = false;
      this.loadingPhase = '';
      const warningText =
        `Code chính và file liên quan chiếm ${analysisContextBytes.toLocaleString('en-US')} bytes, vượt ngân sách ngữ cảnh ${MAX_ANALYSIS_CONTEXT_BYTES.toLocaleString('en-US')} bytes. ` +
        'Hãy bôi đen phần code liên quan hoặc bỏ bớt file project.';
      void vscode.window.showWarningMessage(warningText);
      this.messages.push({
        id: randomUUID(),
        role: 'error',
        text: warningText,
        retryable: false,
        timestamp: this.formatTime(),
      });
      this.syncFullState();
      if (this.view) {
        void this.view.webview.postMessage({
          type: 'restoreInput',
          text: trimmed,
        });
      }
      return;
    }

    const payloadBytes = Buffer.byteLength(JSON.stringify(payload), 'utf8');
    if (payloadBytes > MAX_PAYLOAD_BYTES) {
      this.isLoading = false;
      this.loadingPhase = '';
      const warningText =
        `Cảnh báo kích thước gói tin (${payloadBytes.toLocaleString('en-US')} bytes vượt giới hạn 100 KB / ${MAX_PAYLOAD_BYTES.toLocaleString('en-US')} bytes). ` +
        `Đã dừng gửi: hãy bỏ bớt file ngữ cảnh hoặc chọn đoạn code nhỏ hơn.`;
      void vscode.window.showWarningMessage(warningText);
      this.messages.push({
        id: randomUUID(),
        role: 'error',
        text: warningText,
        retryable: false,
        timestamp: this.formatTime(),
      });
      this.syncFullState();
      if (this.view) {
        void this.view.webview.postMessage({
          type: 'restoreInput',
          text: trimmed,
        });
      }
      return;
    }

    const userMessage: UserChatMessage = {
      id: randomUUID(),
      role: 'user',
      text: trimmed,
      level,
      fileContext,
      errorCount: diagnostics.filter((d) => d.severity === 'Error').length,
      timestamp: this.formatTime(),
    };
    this.messages.push(userMessage);
    this.loadingPhase = `AI Mentor đang phân tích lỗi (${this.getLevelNumberLabel(level)})...`;
    this.syncFullState();

    const abortController = new AbortController();
    this.activeAbortController = abortController;

    this.lastFailedRequest = {
      message: trimmed,
      selectedLevel: level,
      rawTerminalLog,
      includeTerminal: this.includeTerminal,
      projectFileUris: projectFileUris.slice(),
      workspaceFiles: workspaceFiles.slice(),
    };

    try {
      await this.submitAnalysisResponse(
        payload,
        capturedSelectionRange,
        0,
        abortController.signal
      );
    } catch (err) {
      if (isApiClientError(err) && err.code === 'ABORTED') {
        this.messages.push({
          id: randomUUID(),
          role: 'info',
          text: 'Đã dừng yêu cầu phân tích.',
          timestamp: this.formatTime(),
        });
      } else {
        if (isApiClientError(err) && err.code === 'SESSION_NOT_FOUND') {
          this.sessionId = null;
          void vscode.window.showWarningMessage(
            'Phiên hội thoại cũ không còn trên Backend (404 SESSION_NOT_FOUND). Đã tự động đặt lại phiên mới.'
          );
        }

        const errorText = isApiClientError(err)
          ? err.message
          : err instanceof Error
            ? err.message
            : 'Đã xảy ra lỗi không xác định khi phân tích.';

        const retryable = isApiClientError(err) ? err.retryable : true;

        this.messages.push({
          id: randomUUID(),
          role: 'error',
          text: errorText,
          retryable,
          timestamp: this.formatTime(),
        });
        await this.refreshHealth();
      }
    } finally {
      if (this.activeRequestId === payload.request_id) {
        this.activeRequestId = null;
      }
      if (this.activeAbortController === abortController) {
        this.activeAbortController = null;
      }
      this.isLoading = false;
      this.loadingPhase = '';
      this.syncFullState();
    }
  }

  private async submitAnalysisResponse(
    payload: AnalyzeDebugRequest,
    capturedSelectionRange: vscode.Range | null,
    contextRound: number,
    signal: AbortSignal
  ): Promise<void> {
    this.activeRequestId = payload.request_id;
    const response = await this.apiClient
      .analyzeDebug(payload, signal)
      .finally(() => {
        if (this.activeRequestId === payload.request_id) {
          this.activeRequestId = null;
        }
      });
    this.sessionId = response.session_id;

    if (response.status === 'need_more_context') {
      const workspacePaths = new Set(payload.workspace_files ?? []);
      const includedPaths = new Set(
        (payload.project_files ?? []).map((file) => file.relative_path)
      );
      const availableFiles =
        MAX_PROJECT_CONTEXT_FILES - (payload.project_files?.length ?? 0);
      const requestedPaths = [
        ...new Set(
          (response.required_context ?? []).filter(
            (path) => workspacePaths.has(path) && !includedPaths.has(path)
          )
        ),
      ].slice(0, Math.min(3, Math.max(0, availableFiles)));
      const usedBytes =
        Buffer.byteLength(payload.code, 'utf8') +
        (payload.project_files ?? []).reduce(
          (total, file) =>
            total + Buffer.byteLength(file.content, 'utf8'),
          0
        );
      const availableBytes = MAX_ANALYSIS_CONTEXT_BYTES - usedBytes;

      if (
        contextRound >= 2 ||
        requestedPaths.length === 0 ||
        availableBytes <= 0
      ) {
        this.lastFailedRequest = null;
        this.messages.push({
          id: randomUUID(),
          role: 'assistant',
          level: response.level,
          answer:
            `${response.answer}\n\n` +
            (requestedPaths.length === 0
              ? 'Không có đường dẫn file bổ sung hợp lệ để đọc. Nếu traceback đang hiện ở Terminal, hãy dán vào ô “Dán lỗi Terminal / Traceback” rồi gửi lại; chỉ bật Phân tích nhiều file/project nếu lỗi liên quan file phụ thuộc khác.'
              : contextRound >= 2
                ? 'Đã hết lượt xin thêm ngữ cảnh. Hãy gửi trực tiếp nội dung file còn thiếu.'
                : 'Ngữ cảnh vượt ngân sách request. Hãy bỏ bớt file hoặc chọn đoạn code nhỏ hơn.'),
          suggestedCode: null,
          findings: response.findings ?? [],
          references: response.references ?? [],
          fileContext: payload.file_context,
          timestamp: this.formatTime(),
        });
        await this.refreshHealth();
        return;
      }

      const powershellCommands =
        await this.workspaceContextCollector.buildPowerShellReadCommands(
          requestedPaths
        );
      const requestId = response.request_id || randomUUID();
      this.lastFailedRequest = null;
      this.pendingContextRequests.set(requestId, {
        payload,
        capturedSelectionRange,
        contextRound,
      });
      this.messages.push({
        id: requestId,
        role: 'contextRequest',
        answer: response.answer,
        requiredContext: requestedPaths,
        powershellCommand: powershellCommands.join('\n'),
        status: 'pending',
        timestamp: this.formatTime(),
      });
      await this.refreshHealth();
      return;
    }

    if (response.status === 'need_terminal') {
      if (
        payload.terminal_round >= MAX_TERMINAL_ROUNDS ||
        !response.terminal_command ||
        !isSafeDiagnosticCommand(response.terminal_command)
      ) {
        throw new Error(
          'AI Engine trả về yêu cầu terminal không an toàn hoặc vượt số lượt cho phép.'
        );
      }

      const requestId = response.request_id || randomUUID();
      this.lastFailedRequest = null;
      this.pendingTerminalRequests.set(requestId, {
        payload,
        capturedSelectionRange,
        contextRound,
      });
      this.messages.push({
        id: requestId,
        role: 'terminalRequest',
        answer: response.answer,
        command: response.terminal_command,
        status: 'pending',
        timestamp: this.formatTime(),
      });
      await this.refreshHealth();
      return;
    }

    this.lastFailedRequest = null;
    const assistantId = response.request_id || randomUUID();
    if (capturedSelectionRange) {
      this.selectionRanges.set(assistantId, capturedSelectionRange);
    }

    const resolvedLevel = response.level ?? payload.selected_level;
    const suggestedCode =
      resolvedLevel === 'SOLUTION' ? response.suggested_code : null;
    const targetableFiles = [
      payload.file_context.relative_path,
      ...(payload.project_files ?? []).map((file) => file.relative_path),
    ].map(normalizeRelativePath);
    const targetRange = suggestedCode
      ? this.resolveSuggestedCodeTargetRange(
          response.target_range ?? null,
          payload.file_context,
          targetableFiles
        )
      : null;
    if (
      response.target_range_invalid ||
      (suggestedCode && response.target_range && !targetRange)
    ) {
      void vscode.window.showWarningMessage(
        'AI trả về vị trí sửa không hợp lệ hoặc không nằm trong các file đã gửi. Code Preview sẽ không được áp dụng; hãy gửi lại yêu cầu.'
      );
    }
    const targetOriginalText = targetRange
      ? this.captureTargetOriginalText(payload, targetRange)
      : null;
    const targetApplicable = Boolean(
      targetRange && targetOriginalText !== null
    );
    if (targetRange && targetOriginalText !== null) {
      this.suggestionTargets.set(assistantId, {
        range: targetRange,
        allowedFiles: targetableFiles,
        originalText: targetOriginalText,
      });
    }
    this.messages.push({
      id: assistantId,
      role: 'assistant',
      level: resolvedLevel,
      answer: response.answer,
      suggestedCode,
      confidence: response.confidence,
      analysisLimitations: response.analysis_limitations ?? [],
      validation: response.validation,
      findings: response.findings ?? [],
      references: Array.isArray(response.references) ? response.references : [],
      fileContext: payload.file_context,
      targetRange,
      targetApplicable,
      timestamp: this.formatTime(),
    });
    await this.refreshHealth();
  }

  private async handleContextPermission(
    requestId: string,
    allowed: boolean
  ): Promise<void> {
    const pending = this.pendingContextRequests.get(requestId);
    const requestMessage = this.messages.find(
      (message): message is ContextRequestChatMessage =>
        message.role === 'contextRequest' && message.id === requestId
    );
    if (!pending || !requestMessage || this.isLoading) {
      return;
    }

    this.pendingContextRequests.delete(requestId);
    if (!allowed) {
      requestMessage.status = 'denied';
      this.messages.push({
        id: randomUUID(),
        role: 'assistant',
        level: pending.payload.selected_level,
        answer:
          `${requestMessage.answer}\n\n` +
          'Bạn đã từ chối đọc thêm file; không có nội dung file nào trong yêu cầu này được đọc.',
        suggestedCode: null,
        findings: [],
        references: [],
        fileContext: pending.payload.file_context,
        timestamp: this.formatTime(),
      });
      this.syncFullState();
      return;
    }

    this.isLoading = true;
    this.loadingPhase = 'Đang đọc các file bạn đã cho phép...';
    requestMessage.status = 'reading';
    this.syncFullState();

    const abortController = new AbortController();
    this.activeAbortController = abortController;
    try {
      const existingFiles = pending.payload.project_files ?? [];
      const usedBytes =
        Buffer.byteLength(pending.payload.code, 'utf8') +
        existingFiles.reduce(
          (total, file) =>
            total + Buffer.byteLength(file.content, 'utf8'),
          0
        );
      const requestedFiles =
        await this.workspaceContextCollector.collectRequestedFiles(
          requestMessage.requiredContext,
          existingFiles.map((file) => file.relative_path),
          MAX_PROJECT_CONTEXT_FILES - existingFiles.length,
          Math.max(0, MAX_ANALYSIS_CONTEXT_BYTES - usedBytes),
          { autoCollectDiagnostics: this.getRuntimeSettings().autoCollectDiagnostics }
        );
      if (requestedFiles.length === 0) {
        throw new WorkspaceContextError(
          'Không còn file mới nào để đọc trong yêu cầu này.'
        );
      }

      requestMessage.status = 'allowed';
      this.autoCollectedProjectFiles = [
        ...new Set([
          ...this.autoCollectedProjectFiles,
          ...requestedFiles.map((file) => file.relative_path),
        ]),
      ];
      const followupPayload: AnalyzeDebugRequest = {
        ...pending.payload,
        request_id: randomUUID(),
        session_id: this.sessionId,
        project_files: [...existingFiles, ...requestedFiles],
        context_mode: 'PROJECT',
      };
      this.syncContextSelection();
      await this.submitAnalysisResponse(
        followupPayload,
        pending.capturedSelectionRange,
        pending.contextRound + 1,
        abortController.signal
      );
    } catch (error) {
      if (abortController.signal.aborted) {
        requestMessage.status = 'denied';
        this.messages.push({
          id: randomUUID(),
          role: 'info',
          text: 'Đã dừng yêu cầu đọc thêm ngữ cảnh.',
          timestamp: this.formatTime(),
        });
        this.syncFullState();
        return;
      }
      requestMessage.status = 'error';
      this.messages.push({
        id: randomUUID(),
        role: 'error',
        text:
          error instanceof Error
            ? error.message
            : 'Không thể đọc các file đã được cho phép.',
        retryable: false,
        timestamp: this.formatTime(),
      });
      await this.refreshHealth();
    } finally {
      if (this.activeRequestId === pending.payload.request_id) {
        this.activeRequestId = null;
      }
      if (this.activeAbortController === abortController) {
        this.activeAbortController = null;
      }
      this.isLoading = false;
      this.loadingPhase = '';
      this.syncFullState();
    }
  }

  private async handleTerminalPermission(
    requestId: string,
    allowed: boolean
  ): Promise<void> {
    const pending = this.pendingTerminalRequests.get(requestId);
    const requestMessage = this.messages.find(
      (message): message is TerminalRequestChatMessage =>
        message.role === 'terminalRequest' && message.id === requestId
    );
    if (!pending || !requestMessage || this.isLoading) {
      return;
    }

    if (!allowed) {
      this.pendingTerminalRequests.delete(requestId);
      requestMessage.status = 'denied';
      this.messages.push({
        id: randomUUID(),
        role: 'assistant',
        level: pending.payload.selected_level,
        answer: 'Bạn đã từ chối chạy lệnh; terminal chưa được thực thi.',
        suggestedCode: null,
        findings: [],
        references: [],
        fileContext: pending.payload.file_context,
        timestamp: this.formatTime(),
      });
      this.syncFullState();
      return;
    }

    if (
      !isSafeDiagnosticCommand(requestMessage.command) ||
      pending.payload.terminal_round >= MAX_TERMINAL_ROUNDS
    ) {
      throw new Error('Lệnh terminal không vượt qua kiểm tra an toàn.');
    }

    this.isLoading = true;
    this.loadingPhase = 'Đang chờ terminal hoàn tất...';
    requestMessage.status = 'running';
    this.syncFullState();
    const abortController = new AbortController();
    this.activeAbortController = abortController;

    try {
      const activeUri = vscode.window.activeTextEditor?.document.uri;
      const workspaceFolder = activeUri
        ? vscode.workspace.getWorkspaceFolder(activeUri)
        : vscode.workspace.workspaceFolders?.[0];
      if (!workspaceFolder) {
        requestMessage.status = 'unavailable';
        void vscode.window.showWarningMessage(
          'Không tìm thấy workspace folder để chạy lệnh an toàn. Hãy mở project trong VS Code rồi thử lại.'
        );
        return;
      }
      const terminal = vscode.window.createTerminal({
        name: 'AI Coding Mentor Diagnostics',
        ...(workspaceFolder ? { cwd: workspaceFolder.uri } : {}),
      });
      this.activeTerminal = terminal;
      this.activeTerminalRequestId = requestId;
      terminal.show(true);

      const shellIntegration = await this.waitForShellIntegration(terminal);
      if (this.cancelledTerminalRequests.delete(requestId)) {
        this.pendingTerminalRequests.delete(requestId);
        requestMessage.status = 'cancelled';
        this.messages.push({
          id: randomUUID(),
          role: 'info',
          text: 'Đã dừng yêu cầu terminal; không có lệnh nào được thực thi.',
          timestamp: this.formatTime(),
        });
        return;
      }
      if (!shellIntegration) {
        requestMessage.status = 'unavailable';
        void vscode.window.showWarningMessage(
          'VS Code chưa bật Shell Integration. Không có lệnh nào được chạy; hãy sao chép lệnh, chạy thủ công rồi gửi output trong Terminal Log.'
        );
        return;
      }

      let timeoutHandle: ReturnType<typeof setTimeout> | undefined;
      let endSubscription: vscode.Disposable | undefined;
      let execution: vscode.TerminalShellExecution;
      const executionEnded = new Promise<{
        completed: true;
        exitCode: number | undefined;
      }>((resolve) => {
        endSubscription = vscode.window.onDidEndTerminalShellExecution(
          (event) => {
            if (!execution || event.execution !== execution) {
              return;
            }
            if (timeoutHandle) {
              clearTimeout(timeoutHandle);
            }
            endSubscription?.dispose();
            resolve({ completed: true, exitCode: event.exitCode });
          }
        );
      });
      execution = shellIntegration.executeCommand(requestMessage.command);
      let output = '';
      const outputReader = (async () => {
        for await (const chunk of execution.read()) {
          output = (output + chunk).slice(-10000);
        }
      })();
      const completion = await Promise.race([
        executionEnded,
        new Promise<{ completed: false }>((resolve) => {
          timeoutHandle = setTimeout(
            () => resolve({ completed: false }),
            120000
          );
        }),
      ]);
      if (timeoutHandle) {
        clearTimeout(timeoutHandle);
      }
      endSubscription?.dispose();
      if (!completion.completed) {
        terminal.sendText('\u0003');
        await Promise.race([
          outputReader,
          new Promise<void>((resolve) => setTimeout(resolve, 5000)),
        ]);
        requestMessage.status = 'error';
        throw new Error(
          'Terminal diagnostic timed out after 120 seconds and was interrupted.'
        );
      }
      await outputReader;

      if (this.cancelledTerminalRequests.delete(requestId)) {
        this.pendingTerminalRequests.delete(requestId);
        requestMessage.status = 'cancelled';
        this.messages.push({
          id: randomUUID(),
          role: 'info',
          text: 'Đã dừng lệnh terminal theo yêu cầu.',
          timestamp: this.formatTime(),
        });
        return;
      }

      const terminalLog = sanitizeTerminalLog(
        [
          pending.payload.terminal_log,
          `${output}\nExit code: ${completion.exitCode ?? 'unknown'}`,
        ]
          .filter(Boolean)
          .join('\n\n')
      );
      const followupPayload: AnalyzeDebugRequest = {
        ...pending.payload,
        request_id: randomUUID(),
        terminal_log:
          terminalLog ??
          `Diagnostic command completed with exit code ${completion.exitCode ?? 'unknown'} and no output.`,
        terminal_round: pending.payload.terminal_round + 1,
      };
      this.pendingTerminalRequests.delete(requestId);
      requestMessage.status = 'completed';

      await this.submitAnalysisResponse(
        followupPayload,
        pending.capturedSelectionRange,
        pending.contextRound,
        abortController.signal
      );
    } catch (error) {
      if (abortController.signal.aborted) {
        this.pendingTerminalRequests.delete(requestId);
        requestMessage.status = 'cancelled';
        this.messages.push({
          id: randomUUID(),
          role: 'info',
          text: 'Đã dừng phân tích terminal theo yêu cầu.',
          timestamp: this.formatTime(),
        });
        return;
      }
      requestMessage.status = 'error';
      throw error;
    } finally {
      this.isLoading = false;
      this.loadingPhase = '';
      if (this.activeAbortController === abortController) {
        this.activeAbortController = null;
      }
      this.activeTerminal = null;
      this.activeTerminalRequestId = null;
      this.cancelledTerminalRequests.delete(requestId);
      this.syncFullState();
    }
  }

  private async waitForShellIntegration(
    terminal: vscode.Terminal,
    timeoutMs = 10000
  ): Promise<vscode.TerminalShellIntegration | undefined> {
    if (terminal.shellIntegration) {
      return terminal.shellIntegration;
    }
    if (
      typeof vscode.window.onDidChangeTerminalShellIntegration !== 'function'
      || typeof vscode.window.onDidEndTerminalShellExecution !== 'function'
    ) {
      return undefined;
    }

    return new Promise((resolve) => {
      let subscription: vscode.Disposable | undefined;
      const timeoutHandle = setTimeout(() => {
        subscription?.dispose();
        resolve(undefined);
      }, timeoutMs);
      subscription = vscode.window.onDidChangeTerminalShellIntegration(
        (event) => {
          if (event.terminal !== terminal) {
            return;
          }
          clearTimeout(timeoutHandle);
          subscription?.dispose();
          resolve(event.shellIntegration);
        }
      );
    });
  }

  private async selectProjectFiles(): Promise<void> {
    const activeEditor = vscode.window.activeTextEditor;
    const activePath = activeEditor
      ? vscode.workspace.asRelativePath(activeEditor.document.uri, true)
      : undefined;
    const candidates =
      await this.workspaceContextCollector.listCandidates(activePath);

    if (candidates.length === 0) {
      void vscode.window.showInformationMessage(
        'Không tìm thấy file code hoặc tài liệu phù hợp trong workspace đang mở.'
      );
      return;
    }

    const selectedPaths = new Set(
      this.selectedProjectFiles.map((uri) =>
        vscode.workspace.asRelativePath(uri, true)
      )
    );
    const pickerItems = candidates.map((candidate) => ({
      ...candidate,
      picked: selectedPaths.has(candidate.label),
    }));
    const picked = await vscode.window.showQuickPick(pickerItems, {
      canPickMany: true,
      title: 'Chọn file liên quan để gửi làm ngữ cảnh',
      placeHolder:
        `Chọn tối đa ${MAX_PROJECT_CONTEXT_FILES} file. Chỉ các file được chọn mới được đọc và gửi.`,
      ignoreFocusOut: true,
      matchOnDescription: true,
      matchOnDetail: true,
    });

    if (picked === undefined) {
      return;
    }
    if (picked.length > MAX_PROJECT_CONTEXT_FILES) {
      void vscode.window.showWarningMessage(
        `Bạn đã chọn ${picked.length} file. Giới hạn là ${MAX_PROJECT_CONTEXT_FILES}; chưa thay đổi danh sách hiện tại.`
      );
      return;
    }

    this.selectedProjectFiles = picked.map((item) => item.uri);
    this.syncContextSelection();
  }

  private syncContextSelection(): void {
    if (!this.view) {
      return;
    }
    void this.view.webview.postMessage({
      type: 'contextSelectionUpdate',
      files: this.selectedProjectFiles.map((uri) =>
        vscode.workspace.asRelativePath(uri, true)
      ),
      relatedFiles: this.autoCollectedProjectFiles,
      workspaceFiles: this.workspaceFiles,
    });
  }

  private async handleApplySuggestedCode(
    messageId: string | undefined,
    suggestedCode: string,
    payloadFileContext: FileContext | null
  ): Promise<void> {
    const matchedMsg = messageId
      ? this.messages.find(
          (m): m is AssistantChatMessage =>
            m.role === 'assistant' && m.id === messageId
        )
      : undefined;
    const storedTarget = messageId
      ? this.suggestionTargets.get(messageId)
      : undefined;
    const fileContext = matchedMsg?.fileContext ?? payloadFileContext ?? null;

    const targetRange =
      storedTarget?.range ??
      (!matchedMsg && fileContext
        ? {
            relative_path: fileContext.relative_path,
            start_line: fileContext.start_line,
            end_line: fileContext.end_line,
          }
        : null);

    if (matchedMsg && (!targetRange || !storedTarget)) {
      void vscode.window.showWarningMessage(
        'Chưa xác định được file và dòng cần sửa. Hãy gửi lại yêu cầu để tạo Code Preview có vị trí đích.'
      );
      return;
    }

    if (!fileContext || fileContext.relative_path === '(chưa mở file)') {
      if (targetRange) {
        void vscode.window.showWarningMessage(
          'Không thể xác định file đích trong workspace.'
        );
        return;
      }
      const uri = this.diffProvider.registerSuggestedContent(
        messageId || randomUUID(),
        'suggested-fix.txt',
        suggestedCode
      );
      await vscode.window.showTextDocument(uri, { preview: false });
      return;
    }

    const effectiveTargetRange = targetRange ?? {
      relative_path: fileContext.relative_path,
      start_line: fileContext.start_line,
      end_line: fileContext.end_line,
    };
    const targetableFiles =
      storedTarget?.allowedFiles ?? [fileContext.relative_path];
    if (!targetableFiles.includes(effectiveTargetRange.relative_path)) {
      void vscode.window.showWarningMessage(
        `Tệp đích "${effectiveTargetRange.relative_path}" không nằm trong các file đã gửi làm ngữ cảnh.`
      );
      return;
    }

    let openDoc = this.findOpenDocument(effectiveTargetRange.relative_path);
    const savedRange = messageId ? this.selectionRanges.get(messageId) : undefined;

    const canDirectApply =
      Boolean(openDoc) &&
      normalizeRelativePath(effectiveTargetRange.relative_path) ===
        normalizeRelativePath(fileContext.relative_path) &&
      effectiveTargetRange.start_line === fileContext.start_line &&
      effectiveTargetRange.end_line === fileContext.end_line &&
      openDoc!.version === fileContext.document_version &&
      fileContext.scope_mode === 'SELECTION' &&
      effectiveTargetRange.start_line >= 1 &&
      effectiveTargetRange.end_line >= effectiveTargetRange.start_line &&
      effectiveTargetRange.end_line <= openDoc!.lineCount;

    if (canDirectApply && openDoc) {
      const targetRange =
        savedRange &&
        savedRange.end.line < openDoc.lineCount
          ? savedRange
          : new vscode.Range(
              fileContext.start_line - 1,
              0,
              fileContext.end_line - 1,
              openDoc.lineAt(fileContext.end_line - 1).text.length
            );

      const edit = new vscode.WorkspaceEdit();
      edit.replace(openDoc.uri, targetRange, suggestedCode);
      const applied = await vscode.workspace.applyEdit(edit);
      if (applied) {
        void vscode.window.showInformationMessage(
          `Đã áp dụng mã đề xuất vào ${fileContext.relative_path} (nhấn Ctrl+Z để hoàn tác).`
        );
        return;
      }
    }

    const originalUri =
      openDoc?.uri ??
      (await this.resolveWorkspaceUri(effectiveTargetRange.relative_path));
    const targetOriginalText = storedTarget?.originalText;
    if (matchedMsg && targetOriginalText !== null && targetOriginalText !== undefined) {
      if (!originalUri) {
        void vscode.window.showWarningMessage(
          `Không tìm thấy file đích "${effectiveTargetRange.relative_path}" trong workspace.`
        );
        return;
      }
      if (!openDoc) {
        openDoc = await vscode.workspace.openTextDocument(originalUri);
      }

      const currentLines = openDoc.getText().split(/\r\n|\n|\r/);
      if (
        effectiveTargetRange.start_line < 1 ||
        effectiveTargetRange.end_line < effectiveTargetRange.start_line ||
        effectiveTargetRange.end_line > currentLines.length
      ) {
        void vscode.window.showWarningMessage(
          `Vị trí ${effectiveTargetRange.relative_path}:${effectiveTargetRange.start_line}-${effectiveTargetRange.end_line} không còn hợp lệ. Hãy chạy lại phân tích.`
        );
        return;
      }
      const currentTargetText = currentLines
        .slice(
          effectiveTargetRange.start_line - 1,
          effectiveTargetRange.end_line
        )
        .join('\n');
      if (currentTargetText !== targetOriginalText) {
        void vscode.window.showWarningMessage(
          `Đoạn đích trong ${effectiveTargetRange.relative_path} đã thay đổi sau khi phân tích. Hãy chạy lại phân tích trước khi áp dụng.`
        );
        return;
      }

      const lineEnding = openDoc.getText().includes('\r\n') ? '\r\n' : '\n';
      currentLines.splice(
        effectiveTargetRange.start_line - 1,
        effectiveTargetRange.end_line - effectiveTargetRange.start_line + 1,
        ...suggestedCode.split(/\r\n|\n|\r/)
      );
      const suggestedUri = this.diffProvider.registerSuggestedContent(
        messageId || randomUUID(),
        effectiveTargetRange.relative_path,
        currentLines.join(lineEnding)
      );
      await vscode.commands.executeCommand(
        'vscode.diff',
        originalUri,
        suggestedUri,
        `So sánh sửa lỗi: ${effectiveTargetRange.relative_path} (dòng ${effectiveTargetRange.start_line}-${effectiveTargetRange.end_line})`
      );
      void vscode.window.showInformationMessage(
        `Đã mở Diff cho ${effectiveTargetRange.relative_path}, dòng ${effectiveTargetRange.start_line}-${effectiveTargetRange.end_line}. Đối chiếu và áp dụng thủ công.`
      );
      return;
    }

    if (matchedMsg) {
      void vscode.window.showWarningMessage(
        `Không có bản gốc của ${effectiveTargetRange.relative_path} trong ngữ cảnh đã phân tích. Hãy gửi lại yêu cầu để tránh áp dụng sai vị trí.`
      );
      return;
    }

    // Legacy responses have no source snapshot, so show the suggestion without applying it.
    const suggestedUri = this.diffProvider.registerSuggestedContent(
      messageId || randomUUID(),
      effectiveTargetRange.relative_path,
      suggestedCode
    );

    if (originalUri) {
      await vscode.commands.executeCommand(
        'vscode.diff',
        originalUri,
        suggestedUri,
        `So sánh sửa lỗi: ${effectiveTargetRange.relative_path}`
      );
      void vscode.window.showInformationMessage(
        `Đã mở Diff cho ${effectiveTargetRange.relative_path}. Đối chiếu và áp dụng thủ công.`
      );
    } else {
      await vscode.window.showTextDocument(suggestedUri, { preview: false });
      void vscode.window.showWarningMessage(
        `Không tìm thấy tệp gốc "${effectiveTargetRange.relative_path}" trong workspace. Đã mở mã đề xuất ở tab riêng.`
      );
    }
  }

  private resolveSuggestedCodeTargetRange(
    responseTarget: SuggestedCodeTargetRange | null,
    fileContext: FileContext,
    targetableFiles: string[]
  ): SuggestedCodeTargetRange | null {
    const target =
      responseTarget ??
      (fileContext.relative_path !== '(chưa mở file)'
        ? {
            relative_path: fileContext.relative_path,
            start_line: fileContext.start_line,
            end_line: fileContext.end_line,
          }
        : null);
    if (
      !target ||
      !targetableFiles.includes(normalizeRelativePath(target.relative_path)) ||
      !Number.isInteger(target.start_line) ||
      !Number.isInteger(target.end_line) ||
      target.start_line < 1 ||
      target.end_line < target.start_line
    ) {
      return null;
    }
    return {
      ...target,
      relative_path: normalizeRelativePath(target.relative_path),
    };
  }

  private captureTargetOriginalText(
    payload: AnalyzeDebugRequest,
    target: SuggestedCodeTargetRange
  ): string | null {
    let lines: string[];
    let sourceStartLine: number;
    if (
      normalizeRelativePath(target.relative_path) ===
      normalizeRelativePath(payload.file_context.relative_path)
    ) {
      lines = payload.code.split(/\r\n|\n|\r/);
      sourceStartLine = payload.file_context.start_line;
    } else {
      const projectFile = payload.project_files?.find(
        (file) =>
          normalizeRelativePath(file.relative_path) ===
          normalizeRelativePath(target.relative_path)
      );
      if (!projectFile) {
        return null;
      }
      lines = projectFile.content.split(/\r\n|\n|\r/);
      sourceStartLine = 1;
    }

    const startIndex = target.start_line - sourceStartLine;
    const endIndex = target.end_line - sourceStartLine;
    if (
      startIndex < 0 ||
      endIndex < startIndex ||
      endIndex >= lines.length
    ) {
      return null;
    }
    return lines.slice(startIndex, endIndex + 1).join('\n');
  }

  private findOpenDocument(relativePath: string): vscode.TextDocument | undefined {
    const targetPath = normalizeRelativePath(relativePath);
    const visibleMatch = vscode.window.visibleTextEditors?.find(
      (editor) =>
        !editor.document.isClosed &&
        normalizeRelativePath(
          vscode.workspace.asRelativePath(editor.document.uri)
        ) === targetPath
    );
    if (visibleMatch) {
      return visibleMatch.document;
    }

    const tabGroups = vscode.window.tabGroups?.all ?? [];
    for (const group of tabGroups) {
      for (const tab of group.tabs) {
        const input = tab.input as { uri?: vscode.Uri } | undefined;
        if (
          input?.uri &&
          normalizeRelativePath(
            vscode.workspace.asRelativePath(input.uri)
          ) === targetPath
        ) {
          const doc = vscode.workspace.textDocuments.find(
            (d) => !d.isClosed && d.uri.toString() === input.uri!.toString()
          );
          if (doc) {
            return doc;
          }
        }
      }
    }

    return undefined;
  }

  private async resolveWorkspaceUri(
    relativePath: string
  ): Promise<vscode.Uri | undefined> {
    if (!vscode.workspace.findFiles) {
      return undefined;
    }
    const matches = await vscode.workspace.findFiles(
      normalizeRelativePath(relativePath),
      undefined,
      1
    );
    return matches[0];
  }

  private async handleListSessions(
    limit: number = 20,
    offset: number = 0
  ): Promise<void> {
    this.historyLoading = true;
    this.historyError = null;
    this.postHistoryUpdate();

    try {
      const res = await this.apiClient.listSessions(limit, offset);
      this.sessionsList = res.sessions;
    } catch (err) {
      this.historyError =
        err instanceof Error
          ? err.message
          : 'Không thể tải danh sách phiên hội thoại.';
    } finally {
      this.historyLoading = false;
      this.postHistoryUpdate();
    }
  }

  private async handleLoadSession(sessionId: string): Promise<void> {
    this.historyLoading = true;
    this.historyError = null;
    this.postHistoryUpdate();

    try {
      const detail = await this.apiClient.getSessionDetail(sessionId);
      this.cancelOngoingRequest();
      this.sessionId = detail.session_id;
      this.lastFailedRequest = null;
      this.selectionRanges.clear();
      this.suggestionTargets.clear();
      this.isLoading = false;
      this.loadingPhase = '';

      this.messages = detail.messages.map((m) => {
        const level = this.normalizeLevel(m.level);
        const timestamp = this.formatIsoTime(m.created_at);
        if (m.role === 'user') {
          return {
            id: m.message_id || randomUUID(),
            role: 'user',
            text: m.content,
            level,
            fileContext: m.file_context ?? {
              relative_path: detail.title || '(phiên đã lưu)',
              scope_mode: 'ACTIVE_FILE',
              start_line: 1,
              end_line: 1,
              document_version: 1,
            },
            errorCount: 0,
            timestamp,
          } satisfies UserChatMessage;
        }
        return {
          id: m.message_id || randomUUID(),
          role: 'assistant',
          level,
          answer: m.content,
          suggestedCode:
            level === 'SOLUTION' ? (m.suggested_code ?? null) : null,
          findings: [],
          references: Array.isArray(m.references) ? m.references : [],
          fileContext: m.file_context ?? null,
          timestamp,
        } satisfies AssistantChatMessage;
      });

      this.historyLoading = false;
      this.syncFullState();
      if (this.view) {
        void this.view.webview.postMessage({ type: 'closeHistory' });
      }
    } catch (err) {
      if (isApiClientError(err) && err.code === 'SESSION_NOT_FOUND') {
        this.sessionsList = this.sessionsList.filter(
          (s) => s.session_id !== sessionId
        );
      }
      this.historyLoading = false;
      this.historyError =
        err instanceof Error
          ? err.message
          : 'Không thể tải chi tiết phiên hội thoại.';
      this.postHistoryUpdate();
    }
  }

  private async handleDeleteSession(sessionId: string): Promise<void> {
    this.historyError = null;
    try {
      await this.apiClient.deleteSession(sessionId);
      this.sessionsList = this.sessionsList.filter(
        (s) => s.session_id !== sessionId
      );
      if (this.sessionId === sessionId) {
        this.sessionId = null;
      }
      this.postHistoryUpdate();
    } catch (err) {
      this.historyError =
        err instanceof Error ? err.message : 'Không thể xóa phiên hội thoại.';
      this.postHistoryUpdate();
    }
  }

  private postHistoryUpdate(): void {
    if (!this.view) {
      return;
    }
    void this.view.webview.postMessage({
      type: 'historyUpdate',
      history: {
        sessions: this.sessionsList,
        loading: this.historyLoading,
        error: this.historyError,
        activeSessionId: this.sessionId,
      },
    });
  }

  private normalizeLevel(raw: unknown): PedagogicalLevel {
    if (raw === 'DETAILED_EXPLANATION' || raw === 'Level 2') {
      return 'DETAILED_EXPLANATION';
    }
    if (raw === 'SOLUTION' || raw === 'Level 3') {
      return 'SOLUTION';
    }
    return 'BASIC_HINT';
  }

  private syncFullState(): void {
    if (!this.view) {
      return;
    }
    const { autoCollectDiagnostics } = this.getRuntimeSettings();
    void this.view.webview.postMessage({
      type: 'stateSync',
      state: {
        sessionId: this.sessionId,
        messages: this.messages,
        isLoading: this.isLoading,
        loadingPhase: this.loadingPhase,
        selectedLevel: this.selectedLevel,
        includeTerminal: this.includeTerminal,
        selectedProjectFiles: this.selectedProjectFiles.map((uri) =>
          vscode.workspace.asRelativePath(uri, true)
        ),
        relatedProjectFiles: this.autoCollectedProjectFiles,
        workspaceFiles: this.workspaceFiles,
        projectContextEnabled:
          this.workspaceMapEnabled &&
          this.getRuntimeSettings().autoCollectRelatedFiles,
        workspaceMapEnabled: this.workspaceMapEnabled,
        health: this.healthStatus,
        context: this.contextCollector.getPreview({ autoCollectDiagnostics }),
      },
    });
  }

  private formatTime(): string {
    return new Date().toLocaleTimeString([], {
      hour: '2-digit',
      minute: '2-digit',
    });
  }

  private formatIsoTime(iso?: string): string {
    if (!iso) {
      return this.formatTime();
    }
    const parsed = new Date(iso);
    if (Number.isNaN(parsed.getTime())) {
      return this.formatTime();
    }
    return parsed.toLocaleTimeString([], {
      hour: '2-digit',
      minute: '2-digit',
    });
  }

  private getHtmlForWebview(webview: vscode.Webview): string {
    const nonce = randomBytes(16).toString('hex');

    return /* html */ `<!DOCTYPE html>
<html lang="vi">
<head>
  <meta charset="UTF-8" />
  <meta
    http-equiv="Content-Security-Policy"
    content="default-src 'none'; style-src ${webview.cspSource} 'nonce-${nonce}'; script-src 'nonce-${nonce}';"
  />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>AI Coding Mentor</title>
  <style nonce="${nonce}">
    :root {
      --radius: 6px;
      --gap: 8px;
    }

    * {
      box-sizing: border-box;
    }

    html, body {
      margin: 0;
      padding: 0;
      height: 100%;
      width: 100%;
      background-color: var(--vscode-sideBar-background, var(--vscode-editor-background));
      color: var(--vscode-foreground);
      font-family: var(--vscode-font-family);
      font-size: var(--vscode-font-size, 13px);
      line-height: 1.45;
    }

    .app {
      display: flex;
      flex-direction: column;
      height: 100vh;
      overflow: hidden;
      position: relative;
    }

    /* 1. Header Bar */
    .header {
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 6px;
      padding: 8px 10px;
      border-bottom: 1px solid var(--vscode-panel-border, var(--vscode-sideBarSectionHeader-border, rgba(128, 128, 128, 0.25)));
      background-color: var(--vscode-sideBarSectionHeader-background, var(--vscode-editor-background));
      flex-shrink: 0;
    }

    .status-group {
      display: flex;
      align-items: center;
      gap: 6px;
      min-width: 0;
      flex: 1;
    }

    .project-map-toggle {
      display: flex;
      align-items: center;
      gap: 5px;
      padding: 0 10px 6px;
      color: var(--vscode-descriptionForeground);
      font-size: 10.5px;
      flex-shrink: 0;
    }

    .header-actions {
      display: flex;
      align-items: center;
      gap: 4px;
      flex-shrink: 0;
    }

    .status-badge {
      display: inline-flex;
      align-items: center;
      gap: 5px;
      padding: 2px 8px;
      border-radius: 999px;
      font-size: 11px;
      font-weight: 600;
      letter-spacing: 0.02em;
      cursor: pointer;
      border: 1px solid transparent;
      user-select: none;
      white-space: nowrap;
      overflow: hidden;
      text-overflow: ellipsis;
      max-width: 100%;
      background-color: var(--vscode-badge-background);
      color: var(--vscode-badge-foreground);
    }

    .status-badge.mock {
      background-color: var(--vscode-badge-background);
      color: var(--vscode-badge-foreground);
    }

    .status-badge.healthy {
      background-color: rgba(46, 160, 67, 0.2);
      color: var(--vscode-testing-iconPassed, #3fb950);
      border-color: rgba(46, 160, 67, 0.45);
    }

    .status-badge.degraded {
      background-color: rgba(210, 153, 34, 0.2);
      color: var(--vscode-editorWarning-foreground, #d29922);
      border-color: rgba(210, 153, 34, 0.5);
    }

    .status-badge.unhealthy {
      background-color: rgba(248, 81, 73, 0.18);
      color: var(--vscode-errorForeground, #f85149);
      border-color: rgba(248, 81, 73, 0.45);
    }

    .status-dot {
      width: 7px;
      height: 7px;
      border-radius: 50%;
      background-color: currentColor;
      flex-shrink: 0;
    }

    .btn-secondary {
      background-color: var(--vscode-button-secondaryBackground, rgba(128, 128, 128, 0.2));
      color: var(--vscode-button-secondaryForeground, var(--vscode-foreground));
      border: 1px solid var(--vscode-panel-border, transparent);
      border-radius: 4px;
      padding: 3px 7px;
      font-size: 11px;
      cursor: pointer;
      white-space: nowrap;
    }

    .btn-secondary:hover:not(:disabled) {
      background-color: var(--vscode-button-secondaryHoverBackground, rgba(128, 128, 128, 0.35));
    }

    .btn-secondary:disabled {
      opacity: 0.5;
      cursor: not-allowed;
    }

    .btn-secondary.active-toggle {
      border-color: var(--vscode-focusBorder, var(--vscode-button-background));
      font-weight: 600;
    }

    /* 2. Context Indicator */
    .context-bar {
      padding: 7px 10px;
      border-bottom: 1px solid var(--vscode-panel-border, rgba(128, 128, 128, 0.2));
      background-color: var(--vscode-editorWidget-background, var(--vscode-editor-background));
      font-size: 11.5px;
      display: flex;
      flex-direction: column;
      gap: 4px;
      flex-shrink: 0;
    }

    .context-row {
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 6px;
      flex-wrap: wrap;
    }

    .context-file {
      font-weight: 600;
      color: var(--vscode-foreground);
      overflow: hidden;
      text-overflow: ellipsis;
      white-space: nowrap;
      max-width: 100%;
    }

    .context-meta {
      display: flex;
      align-items: center;
      gap: 6px;
      flex-wrap: wrap;
    }

    .pill {
      display: inline-flex;
      align-items: center;
      gap: 4px;
      padding: 1px 6px;
      border-radius: 4px;
      font-size: 10.5px;
      background-color: var(--vscode-textBlockQuote-background, rgba(128, 128, 128, 0.15));
      border: 1px solid var(--vscode-panel-border, rgba(128, 128, 128, 0.25));
      color: var(--vscode-descriptionForeground, var(--vscode-foreground));
    }

    .pill.has-errors {
      color: var(--vscode-errorForeground, #f85149);
      border-color: rgba(248, 81, 73, 0.4);
    }

    .pill.no-errors {
      color: var(--vscode-testing-iconPassed, #3fb950);
    }

    .context-empty {
      color: var(--vscode-descriptionForeground);
      font-style: italic;
    }

    .project-context-bar {
      display: flex;
      align-items: center;
      gap: 6px;
      padding: 6px 10px;
      border-bottom: 1px solid var(--vscode-panel-border, rgba(128, 128, 128, 0.2));
      font-size: 11px;
      flex-shrink: 0;
    }

    .project-context-summary {
      color: var(--vscode-descriptionForeground);
      overflow: hidden;
      text-overflow: ellipsis;
      white-space: nowrap;
      flex: 1;
    }

    /* History Panel */
    .history-panel {
      flex: 1;
      overflow-y: auto;
      padding: 10px;
      display: flex;
      flex-direction: column;
      gap: 8px;
    }

    .history-panel[hidden] {
      display: none;
    }

    .history-header {
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 6px;
      padding-bottom: 6px;
      border-bottom: 1px solid var(--vscode-panel-border, rgba(128, 128, 128, 0.25));
    }

    .history-title {
      font-weight: 600;
      font-size: 12.5px;
    }

    .history-list {
      display: flex;
      flex-direction: column;
      gap: 6px;
    }

    .history-item {
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 8px;
      padding: 7px 9px;
      border-radius: var(--radius);
      border: 1px solid var(--vscode-panel-border, rgba(128, 128, 128, 0.25));
      background-color: var(--vscode-editor-background);
      cursor: pointer;
    }

    .history-item:hover {
      background-color: var(--vscode-list-hoverBackground, rgba(128, 128, 128, 0.16));
    }

    .history-item.active {
      border-color: var(--vscode-focusBorder, var(--vscode-button-background));
    }

    .history-item-main {
      min-width: 0;
      flex: 1;
    }

    .history-item-title {
      font-weight: 600;
      font-size: 12px;
      white-space: nowrap;
      overflow: hidden;
      text-overflow: ellipsis;
    }

    .history-item-meta {
      font-size: 10.5px;
      color: var(--vscode-descriptionForeground);
    }

    .history-delete-btn {
      background: transparent;
      color: var(--vscode-errorForeground, #f85149);
      border: 1px solid rgba(248, 81, 73, 0.35);
      border-radius: 3px;
      padding: 2px 6px;
      font-size: 10.5px;
      cursor: pointer;
      flex-shrink: 0;
    }

    .history-delete-btn:hover {
      background-color: rgba(248, 81, 73, 0.15);
    }

    /* 3. Chat Thread */
    .chat-thread {
      flex: 1;
      overflow-y: auto;
      padding: 10px;
      display: flex;
      flex-direction: column;
      gap: 12px;
    }

    .chat-thread[hidden] {
      display: none;
    }

    .empty-state {
      margin: auto 0;
      padding: 14px;
      border-radius: var(--radius);
      border: 1px dashed var(--vscode-panel-border, rgba(128, 128, 128, 0.35));
      color: var(--vscode-descriptionForeground);
      text-align: left;
      font-size: 12px;
    }

    .empty-state h3 {
      margin: 0 0 6px 0;
      font-size: 13px;
      color: var(--vscode-foreground);
    }

    .empty-state ul {
      margin: 6px 0 0 16px;
      padding: 0;
    }

    .msg {
      display: flex;
      flex-direction: column;
      gap: 6px;
      padding: 9px 10px;
      border-radius: var(--radius);
      border: 1px solid var(--vscode-panel-border, rgba(128, 128, 128, 0.22));
      word-break: break-word;
    }

    .msg.user {
      background-color: var(--vscode-textBlockQuote-background, rgba(128, 128, 128, 0.12));
      border-left: 3px solid var(--vscode-button-background);
    }

    .msg.assistant {
      background-color: var(--vscode-editor-background);
    }

    .msg.error {
      background-color: rgba(248, 81, 73, 0.12);
      border-color: var(--vscode-errorForeground, #f85149);
      color: var(--vscode-errorForeground, #f85149);
    }

    .msg.info {
      background-color: var(--vscode-editorWidget-background, rgba(128, 128, 128, 0.1));
      border-style: dashed;
      color: var(--vscode-descriptionForeground);
      font-size: 12px;
    }

    .msg.context-request {
      background-color: var(--vscode-editorWidget-background, rgba(128, 128, 128, 0.1));
      border-color: var(--vscode-focusBorder, #007fd4);
    }

    .context-request-files {
      margin: 0;
      padding-left: 20px;
      font-family: var(--vscode-editor-font-family, monospace);
      font-size: 11px;
      word-break: break-all;
    }

    .context-request-command {
      margin: 0;
      padding: 7px;
      overflow-x: auto;
      border-radius: 4px;
      background-color: var(--vscode-textCodeBlock-background);
      font-family: var(--vscode-editor-font-family, monospace);
      font-size: 11px;
      white-space: pre-wrap;
      word-break: break-all;
    }

    .context-allow-btn,
    .context-deny-btn {
      border: 0;
      border-radius: 4px;
      padding: 4px 9px;
      font-size: 11px;
      cursor: pointer;
    }

    .context-allow-btn {
      background-color: var(--vscode-button-background);
      color: var(--vscode-button-foreground);
    }

    .context-deny-btn {
      background-color: var(--vscode-button-secondaryBackground);
      color: var(--vscode-button-secondaryForeground);
    }

    .msg-header {
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 6px;
      font-size: 11px;
      color: var(--vscode-descriptionForeground);
    }

    .msg-role {
      font-weight: 600;
      color: var(--vscode-foreground);
    }

    .msg.error .msg-role {
      color: var(--vscode-errorForeground, #f85149);
    }

    .msg-level-tag {
      font-size: 10px;
      padding: 1px 5px;
      border-radius: 3px;
      background-color: var(--vscode-badge-background);
      color: var(--vscode-badge-foreground);
    }

    .msg-actions {
      display: flex;
      align-items: center;
      gap: 6px;
      margin-top: 2px;
    }

    .retry-btn {
      background-color: var(--vscode-button-secondaryBackground, rgba(128, 128, 128, 0.25));
      color: var(--vscode-foreground);
      border: 1px solid var(--vscode-errorForeground, #f85149);
      border-radius: 4px;
      padding: 3px 9px;
      font-size: 11px;
      font-weight: 600;
      cursor: pointer;
    }

    .retry-btn:hover {
      background-color: rgba(248, 81, 73, 0.22);
    }

    .msg-body p {
      margin: 0 0 6px 0;
    }

    .msg-body p:last-child {
      margin-bottom: 0;
    }

    .msg-body h1, .msg-body h2, .msg-body h3 {
      margin: 6px 0 4px 0;
      font-size: 12.5px;
      font-weight: 700;
    }

    .msg-body ul, .msg-body ol {
      margin: 4px 0 6px 18px;
      padding: 0;
    }

    .msg-body li {
      margin-bottom: 2px;
    }

    .msg-body code.inline-code {
      font-family: var(--vscode-editor-font-family, monospace);
      font-size: 0.92em;
      padding: 1px 4px;
      border-radius: 3px;
      background-color: var(--vscode-textCodeBlock-background, rgba(128, 128, 128, 0.2));
    }

    .code-card {
      margin: 6px 0;
      border: 1px solid var(--vscode-panel-border, rgba(128, 128, 128, 0.3));
      border-radius: 5px;
      overflow: hidden;
      background-color: var(--vscode-textCodeBlock-background, var(--vscode-editor-background));
    }

    .code-card-header {
      display: flex;
      align-items: center;
      justify-content: space-between;
      padding: 4px 8px;
      font-size: 11px;
      color: var(--vscode-descriptionForeground);
      border-bottom: 1px solid var(--vscode-panel-border, rgba(128, 128, 128, 0.22));
      background-color: rgba(128, 128, 128, 0.08);
    }

    .code-card pre {
      margin: 0;
      padding: 8px;
      overflow-x: auto;
      font-family: var(--vscode-editor-font-family, monospace);
      font-size: 12px;
      line-height: 1.4;
    }

    .copy-btn, .apply-btn {
      background: transparent;
      color: var(--vscode-textLink-foreground, var(--vscode-foreground));
      border: 1px solid var(--vscode-panel-border, rgba(128, 128, 128, 0.35));
      border-radius: 3px;
      padding: 2px 7px;
      font-size: 10.5px;
      cursor: pointer;
    }

    .copy-btn:hover, .apply-btn:hover {
      background-color: var(--vscode-toolbar-hoverBackground, rgba(128, 128, 128, 0.2));
    }

    .apply-btn {
      color: var(--vscode-testing-iconPassed, #3fb950);
      border-color: rgba(46, 160, 67, 0.5);
      font-weight: 600;
    }

    /* 4. Special Mentor Blocks */
    .suggested-fix {
      margin-top: 4px;
      border: 1px solid var(--vscode-testing-iconPassed, rgba(46, 160, 67, 0.55));
      border-radius: 5px;
      overflow: hidden;
      background-color: var(--vscode-textCodeBlock-background, var(--vscode-editor-background));
    }

    .suggested-fix-header {
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 6px;
      padding: 5px 8px;
      font-size: 11px;
      font-weight: 600;
      color: var(--vscode-testing-iconPassed, #3fb950);
      background-color: rgba(46, 160, 67, 0.12);
      border-bottom: 1px solid rgba(46, 160, 67, 0.3);
    }

    .suggested-fix-actions {
      display: flex;
      align-items: center;
      gap: 4px;
    }

    .suggested-target {
      padding: 5px 8px;
      font-size: 11px;
      color: var(--vscode-descriptionForeground);
      border-bottom: 1px solid var(--vscode-panel-border);
    }

    .suggested-fix pre {
      margin: 0;
      padding: 8px;
      overflow-x: auto;
      font-family: var(--vscode-editor-font-family, monospace);
      font-size: 12px;
      line-height: 1.4;
    }

    .references-box {
      margin-top: 4px;
      border: 1px solid var(--vscode-panel-border, rgba(128, 128, 128, 0.25));
      border-radius: 5px;
      background-color: var(--vscode-editorWidget-background, rgba(128, 128, 128, 0.06));
      padding: 5px 8px;
      font-size: 11.5px;
    }

    .references-box summary {
      cursor: pointer;
      font-weight: 600;
      color: var(--vscode-foreground);
      user-select: none;
    }

    .ref-list {
      margin-top: 6px;
      display: flex;
      flex-direction: column;
      gap: 6px;
    }

    .ref-item {
      padding: 6px;
      border-radius: 4px;
      border: 1px solid var(--vscode-panel-border, rgba(128, 128, 128, 0.2));
      background-color: var(--vscode-editor-background);
    }

    .ref-title {
      font-weight: 600;
      margin-bottom: 2px;
    }

    .ref-meta {
      font-size: 10.5px;
      color: var(--vscode-descriptionForeground);
      display: flex;
      gap: 6px;
      flex-wrap: wrap;
    }

    .finding-item {
      padding: 6px;
      border-radius: 4px;
      border: 1px solid var(--vscode-panel-border, rgba(128, 128, 128, 0.2));
      background-color: var(--vscode-editor-background);
    }

    .finding-meta, .finding-evidence {
      margin-top: 3px;
      color: var(--vscode-descriptionForeground);
      font-size: 10.5px;
    }

    /* Loading indicator */
    .loading-indicator {
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 8px;
      padding: 8px 10px;
      border-radius: var(--radius);
      border: 1px solid var(--vscode-panel-border, rgba(128, 128, 128, 0.25));
      background-color: var(--vscode-editor-background);
      font-size: 12px;
      color: var(--vscode-descriptionForeground);
    }

    .loading-left {
      display: flex;
      align-items: center;
      gap: 8px;
      min-width: 0;
    }

    .analysis-elapsed {
      white-space: nowrap;
      font-variant-numeric: tabular-nums;
    }

    .spinner {
      width: 14px;
      height: 14px;
      border: 2px solid rgba(128, 128, 128, 0.3);
      border-top-color: var(--vscode-button-background);
      border-radius: 50%;
      animation: spin 0.8s linear infinite;
      flex-shrink: 0;
    }

    .cancel-btn {
      background: transparent;
      color: var(--vscode-errorForeground, #f85149);
      border: 1px solid rgba(248, 81, 73, 0.5);
      border-radius: 4px;
      padding: 2px 8px;
      font-size: 11px;
      font-weight: 600;
      cursor: pointer;
      flex-shrink: 0;
    }

    .cancel-btn:hover {
      background-color: rgba(248, 81, 73, 0.15);
    }

    @keyframes spin {
      to { transform: rotate(360deg); }
    }

    /* 5. Input Controls */
    .composer {
      padding: 8px 10px 10px;
      border-top: 1px solid var(--vscode-panel-border, rgba(128, 128, 128, 0.25));
      background-color: var(--vscode-sideBar-background, var(--vscode-editor-background));
      display: flex;
      flex-direction: column;
      gap: 8px;
      flex-shrink: 0;
    }

    .level-selector {
      display: grid;
      grid-template-columns: repeat(3, 1fr);
      gap: 4px;
    }

    .level-btn {
      padding: 5px 4px;
      border-radius: 4px;
      border: 1px solid var(--vscode-panel-border, rgba(128, 128, 128, 0.35));
      background-color: var(--vscode-input-background);
      color: var(--vscode-foreground);
      font-size: 10.5px;
      line-height: 1.25;
      cursor: pointer;
      text-align: center;
      transition: background-color 0.12s ease;
    }

    .level-btn:hover:not(:disabled) {
      background-color: var(--vscode-list-hoverBackground, rgba(128, 128, 128, 0.18));
    }

    .level-btn.active {
      background-color: var(--vscode-button-background);
      color: var(--vscode-button-foreground);
      border-color: var(--vscode-button-background);
      font-weight: 600;
    }

    .level-btn:disabled {
      opacity: 0.6;
      cursor: not-allowed;
    }

    .level-caption {
      font-size: 11px;
      color: var(--vscode-descriptionForeground);
    }

    .terminal-log-box {
      border: 1px solid var(--vscode-panel-border, rgba(128, 128, 128, 0.3));
      border-radius: 4px;
      background-color: var(--vscode-editorWidget-background, rgba(128, 128, 128, 0.08));
      padding: 4px 7px;
      font-size: 11px;
    }

    .terminal-log-box summary {
      cursor: pointer;
      user-select: none;
      color: var(--vscode-descriptionForeground, var(--vscode-foreground));
      font-weight: 600;
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 6px;
    }

    .terminal-toggle-row {
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 6px;
      margin-top: 6px;
      font-size: 11px;
      color: var(--vscode-foreground);
    }

    .terminal-toggle-label {
      display: inline-flex;
      align-items: center;
      gap: 5px;
      cursor: pointer;
    }

    .terminal-badge {
      font-size: 10px;
      padding: 0 5px;
      border-radius: 3px;
      background-color: var(--vscode-badge-background);
      color: var(--vscode-badge-foreground);
      font-weight: 500;
    }

    .terminal-log-textarea {
      width: 100%;
      margin-top: 6px;
      min-height: 58px;
      max-height: 140px;
      font-family: var(--vscode-editor-font-family, monospace);
      font-size: 11.5px;
    }

    .input-row {
      display: flex;
      gap: 6px;
      align-items: flex-end;
    }

    textarea {
      flex: 1;
      resize: vertical;
      min-height: 52px;
      max-height: 150px;
      padding: 7px 8px;
      border-radius: 4px;
      border: 1px solid var(--vscode-input-border, var(--vscode-panel-border, rgba(128, 128, 128, 0.35)));
      background-color: var(--vscode-input-background);
      color: var(--vscode-input-foreground);
      font-family: var(--vscode-font-family);
      font-size: var(--vscode-font-size, 13px);
      outline: none;
    }

    textarea:focus {
      border-color: var(--vscode-focusBorder);
    }

    textarea::placeholder {
      color: var(--vscode-input-placeholderForeground);
    }

    .send-btn {
      background-color: var(--vscode-button-background);
      color: var(--vscode-button-foreground);
      border: none;
      border-radius: 4px;
      padding: 8px 12px;
      font-weight: 600;
      font-size: 12px;
      cursor: pointer;
      height: 34px;
      white-space: nowrap;
    }

    .send-btn:hover:not(:disabled) {
      background-color: var(--vscode-button-hoverBackground);
    }

    .send-btn:disabled {
      opacity: 0.55;
      cursor: not-allowed;
    }
  </style>
</head>
<body>
  <div class="app">
    <header class="header">
      <div class="status-group">
        <button
          id="statusBadge"
          type="button"
          class="status-badge mock"
          title="Nhấn để kiểm tra lại kết nối"
        >
          <span class="status-dot"></span>
          <span id="statusText">MOCK MODE</span>
        </button>
      </div>
      <div class="header-actions">
        <button id="historyBtn" type="button" class="btn-secondary" title="Xem lịch sử phiên hội thoại">
          Lịch sử
        </button>
        <button id="newSessionBtn" type="button" class="btn-secondary" title="Bắt đầu phiên debug mới (reset session_id)">
          New Session
        </button>
      </div>
    </header>

    <section id="contextBar" class="context-bar" aria-live="polite"></section>
    <section class="project-context-bar" aria-label="Ngữ cảnh project">
      <button id="selectProjectFilesBtn" type="button" class="btn-secondary" title="Chọn file liên quan trong workspace">
        Thêm file project
      </button>
      <span id="projectContextSummary" class="project-context-summary">Chưa chọn file bổ sung</span>
      <button id="clearProjectFilesBtn" type="button" class="btn-secondary" title="Bỏ các file ngữ cảnh đã chọn" hidden>
        Xóa
      </button>
    </section>
    <label class="project-map-toggle" for="projectContextEnabledCheckbox">
      <input id="projectContextEnabledCheckbox" type="checkbox" checked />
      <span title="Gửi sơ đồ project chỉ gồm đường dẫn và tự động tìm file import, test, cấu hình liên quan trong giới hạn an toàn.">
        Phân tích nhiều file/project (sơ đồ đường dẫn + tự động đọc file liên quan)
      </span>
    </label>

    <section id="historyPanel" class="history-panel" hidden>
      <div class="history-header">
        <span class="history-title">Lịch sử phiên hội thoại</span>
        <div class="header-actions">
          <button id="historyRefreshBtn" type="button" class="btn-secondary">Làm mới</button>
          <button id="historyCloseBtn" type="button" class="btn-secondary">Đóng</button>
        </div>
      </div>
      <div id="historyContent" class="history-list"></div>
    </section>

    <main id="chatThread" class="chat-thread"></main>

    <footer class="composer">
      <div class="level-selector" role="group" aria-label="Cấp độ sư phạm">
        <button type="button" class="level-btn active" data-level="BASIC_HINT">
          Level 1<br />Gợi ý
        </button>
        <button type="button" class="level-btn" data-level="DETAILED_EXPLANATION">
          Level 2<br />Giải thích
        </button>
        <button type="button" class="level-btn" data-level="SOLUTION">
          Level 3<br />Giải pháp
        </button>
      </div>
      <div id="levelCaption" class="level-caption">
        Level 1: Gợi ý cơ bản (không đưa sẵn code sửa)
      </div>
      <details id="terminalLogDetails" class="terminal-log-box">
        <summary>
          <span>Dán lỗi Terminal / Traceback (tùy chọn)</span>
          <span id="terminalLogBadge" class="terminal-badge" hidden>Sẽ gửi</span>
        </summary>
        <div class="terminal-toggle-row">
          <label class="terminal-toggle-label" for="includeTerminalCheckbox">
            <input id="includeTerminalCheckbox" type="checkbox" />
            <span>Gửi kèm Terminal Log (tự lọc ANSI &amp; bí mật)</span>
          </label>
        </div>
        <textarea
          id="terminalLogInput"
          class="terminal-log-textarea"
          placeholder="Dán traceback hoặc thông báo lỗi từ Terminal tại đây (tối đa 50 dòng cuối / 4.000 ký tự)..."
        ></textarea>
      </details>
      <div class="input-row">
        <textarea
          id="messageInput"
          placeholder="Hỏi AI Coding Mentor về lỗi hoặc đoạn code hiện tại... (Enter gửi, Shift+Enter xuống dòng)"
        ></textarea>
        <button id="sendBtn" type="button" class="send-btn">Send</button>
      </div>
    </footer>
  </div>

  <script nonce="${nonce}">
    (function () {
      const vscode = acquireVsCodeApi();

      const statusBadge = document.getElementById('statusBadge');
      const statusText = document.getElementById('statusText');
      const historyBtn = document.getElementById('historyBtn');
      const newSessionBtn = document.getElementById('newSessionBtn');
      const contextBar = document.getElementById('contextBar');
      const selectProjectFilesBtn = document.getElementById('selectProjectFilesBtn');
      const clearProjectFilesBtn = document.getElementById('clearProjectFilesBtn');
      const projectContextSummary = document.getElementById('projectContextSummary');
      const projectContextEnabledCheckbox = document.getElementById('projectContextEnabledCheckbox');
      const historyPanel = document.getElementById('historyPanel');
      const historyContent = document.getElementById('historyContent');
      const historyRefreshBtn = document.getElementById('historyRefreshBtn');
      const historyCloseBtn = document.getElementById('historyCloseBtn');
      const chatThread = document.getElementById('chatThread');
      const terminalLogDetails = document.getElementById('terminalLogDetails');
      const includeTerminalCheckbox = document.getElementById('includeTerminalCheckbox');
      const terminalLogInput = document.getElementById('terminalLogInput');
      const terminalLogBadge = document.getElementById('terminalLogBadge');
      const messageInput = document.getElementById('messageInput');
      const sendBtn = document.getElementById('sendBtn');
      const levelCaption = document.getElementById('levelCaption');
      const levelButtons = Array.from(document.querySelectorAll('.level-btn'));

      const LEVEL_LABELS = {
        BASIC_HINT: 'Level 1: Gợi ý cơ bản',
        DETAILED_EXPLANATION: 'Level 2: Giải thích chi tiết',
        SOLUTION: 'Level 3: Đề xuất giải pháp'
      };

      const LEVEL_DESCRIPTIONS = {
        BASIC_HINT: 'Level 1: Gợi ý cơ bản (câu hỏi dẫn dắt tự debug)',
        DETAILED_EXPLANATION: 'Level 2: Giải thích chi tiết nguyên nhân kỹ thuật & tài liệu',
        SOLUTION: 'Level 3: Đề xuất giải pháp & Code Preview'
      };

      let state = {
        sessionId: null,
        messages: [],
        isLoading: false,
        loadingPhase: '',
        selectedLevel: 'BASIC_HINT',
        includeTerminal: false,
        selectedProjectFiles: [],
        relatedProjectFiles: [],
        workspaceFiles: [],
        workspaceMapEnabled: true,
        projectContextEnabled: true,
        health: { mode: 'mock', status: 'mock', online: true },
        context: null
      };

      let historyOpen = false;
      let analysisStartedAt = 0;
      let analysisElapsedTimer = null;
      let historyState = {
        sessions: [],
        loading: false,
        error: null,
        activeSessionId: null
      };

      function escapeHtml(str) {
        return String(str)
          .replace(/&/g, '&amp;')
          .replace(/</g, '&lt;')
          .replace(/>/g, '&gt;')
          .replace(/"/g, '&quot;')
          .replace(/'/g, '&#39;');
      }

      function renderInlineMarkdown(escapedLine) {
        const inlineCodes = [];
        let result = escapedLine.replace(/\`([^\`]+)\`/g, function (_, code) {
          const idx = inlineCodes.length;
          inlineCodes.push('<code class="inline-code">' + code + '</code>');
          return '@@INLINE_CODE_' + idx + '@@';
        });

        result = result.replace(/\\*\\*([^*]+)\\*\\*/g, '<strong>$1</strong>');
        result = result.replace(/\\*([^*\\n]+)\\*/g, '<em>$1</em>');

        result = result.replace(/@@INLINE_CODE_(\\d+)@@/g, function (_, idx) {
          return inlineCodes[Number(idx)] || '';
        });
        return result;
      }

      function renderTextBlock(rawText) {
        const escaped = escapeHtml(rawText);
        const lines = escaped.split(/\\r?\\n/);
        let html = '';
        let listTag = null;
        let paragraphLines = [];

        function flushParagraph() {
          if (paragraphLines.length > 0) {
            html += '<p>' + paragraphLines.map(renderInlineMarkdown).join('<br />') + '</p>';
            paragraphLines = [];
          }
        }

        function closeList() {
          if (listTag) {
            html += '</' + listTag + '>';
            listTag = null;
          }
        }

        for (const line of lines) {
          const trimmed = line.trim();
          const headingMatch = trimmed.match(/^(#{1,3})\\s+(.*)$/);
          const ulMatch = trimmed.match(/^[-*]\\s+(.*)$/);
          const olMatch = trimmed.match(/^\\d+\\.\\s+(.*)$/);

          if (headingMatch) {
            flushParagraph();
            closeList();
            const level = headingMatch[1].length;
            html += '<h' + level + '>' + renderInlineMarkdown(headingMatch[2]) + '</h' + level + '>';
          } else if (ulMatch) {
            flushParagraph();
            if (listTag !== 'ul') {
              closeList();
              html += '<ul>';
              listTag = 'ul';
            }
            html += '<li>' + renderInlineMarkdown(ulMatch[1]) + '</li>';
          } else if (olMatch) {
            flushParagraph();
            if (listTag !== 'ol') {
              closeList();
              html += '<ol>';
              listTag = 'ol';
            }
            html += '<li>' + renderInlineMarkdown(olMatch[1]) + '</li>';
          } else if (trimmed === '') {
            flushParagraph();
            closeList();
          } else {
            closeList();
            paragraphLines.push(line);
          }
        }

        flushParagraph();
        closeList();
        return html;
      }

      function renderMarkdown(markdownText) {
        const text = String(markdownText || '');
        const fenceRegex = /\`\`\`([a-zA-Z0-9_-]*)[ \\t]*\\r?\\n([\\s\\S]*?)\`\`\`/g;
        let lastIndex = 0;
        let html = '';
        let match;

        while ((match = fenceRegex.exec(text)) !== null) {
          if (match.index > lastIndex) {
            html += renderTextBlock(text.slice(lastIndex, match.index));
          }
          const lang = escapeHtml(match[1] || 'code');
          const codeBody = escapeHtml(match[2].replace(/\\r?\\n$/, ''));
          html +=
            '<div class="code-card">' +
              '<div class="code-card-header">' +
                '<span>' + lang + '</span>' +
                '<button type="button" class="copy-btn" data-copy-target="code">Sao chép</button>' +
              '</div>' +
              '<pre><code>' + codeBody + '</code></pre>' +
            '</div>';
          lastIndex = fenceRegex.lastIndex;
        }

        if (lastIndex < text.length) {
          html += renderTextBlock(text.slice(lastIndex));
        }

        return html || '<p></p>';
      }

      function renderHealth() {
        const health = state.health || { mode: 'mock', status: 'mock', online: true };
        statusBadge.classList.remove('mock', 'healthy', 'degraded', 'unhealthy');

        if (health.mode === 'mock' || health.status === 'mock') {
          statusBadge.classList.add('mock');
          statusText.textContent = 'MOCK MODE';
          statusBadge.title = 'Đang chạy Mock Mode cục bộ (nhấn để làm mới)';
          return;
        }

        if (health.status === 'healthy' || (health.online && health.status !== 'degraded')) {
          statusBadge.classList.add('healthy');
          statusText.textContent = 'Sẵn sàng';
          statusBadge.title =
            'Backend Sẵn sàng tại ' + (health.backendUrl || 'http://localhost:8000') +
            (health.version ? ' (v' + health.version + ')' : '') +
            ' — nhấn để kiểm tra lại';
          return;
        }

        if (health.status === 'degraded') {
          const downList = Array.isArray(health.downComponents) && health.downComponents.length > 0
            ? health.downComponents.join(', ')
            : (health.detail || 'suy giảm');
          statusBadge.classList.add('degraded');
          statusText.textContent = 'Cảnh báo: ' + downList;
          statusBadge.title =
            'Backend đang ở trạng thái degraded (' + downList + ' đang ngắt). Nhấn để kiểm tra lại.';
          return;
        }

        statusBadge.classList.add('unhealthy');
        statusText.textContent = 'Backend Offline';
        statusBadge.title =
          'Backend Offline tại ' + (health.backendUrl || 'http://localhost:8000') +
          '. Vui lòng kiểm tra server đang chạy tại cổng :8000' +
          (health.detail ? ' (' + health.detail + ')' : '') +
          ' — nhấn để thử lại';
      }

      function renderContext() {
        const ctx = state.context;
        if (!ctx) {
          contextBar.innerHTML =
            '<div class="context-empty">Chưa có file nào đang mở trong Editor. Hãy mở một file mã nguồn để bắt đầu debug.</div>';
          return;
        }

        const errorClass = ctx.error_count > 0 ? 'has-errors' : 'no-errors';
        const scopeLabel = ctx.scope_mode + ' (' + ctx.start_line + '–' + ctx.end_line + ')';

        contextBar.innerHTML =
          '<div class="context-row">' +
            '<span class="context-file" title="' + escapeHtml(ctx.relative_path) + '">' +
              escapeHtml(ctx.relative_path) +
            '</span>' +
          '</div>' +
          '<div class="context-meta">' +
            '<span class="pill">' + escapeHtml(scopeLabel) + '</span>' +
            '<span class="pill">' + escapeHtml(ctx.language) + '</span>' +
            '<span class="pill">v' + (ctx.document_version ?? 1) + '</span>' +
            '<span class="pill ' + errorClass + '">' + ctx.error_count + ' Error(s)</span>' +
          '</div>';
      }

      function renderProjectFiles() {
        const files = Array.isArray(state.selectedProjectFiles)
          ? state.selectedProjectFiles
          : [];
        const relatedFiles = Array.isArray(state.relatedProjectFiles)
          ? state.relatedProjectFiles
          : [];
        const allFiles = files.concat(relatedFiles);
        clearProjectFilesBtn.hidden = files.length === 0;
        projectContextSummary.textContent =
          allFiles.length === 0
            ? (state.projectContextEnabled
                ? 'Sơ đồ project: ' + state.workspaceFiles.length + ' đường dẫn'
                : 'Chưa chọn file bổ sung')
            : allFiles.length + ' file sẽ gửi: ' + allFiles.join(', ') +
              (state.projectContextEnabled
                ? ' · sơ đồ: ' + state.workspaceFiles.length + ' đường dẫn'
                : '');
        projectContextSummary.title = allFiles.concat(
          state.projectContextEnabled ? state.workspaceFiles : []
        ).join(' | ');
        projectContextEnabledCheckbox.checked =
          Boolean(state.projectContextEnabled);
      }

      function renderHistory() {
        historyPanel.hidden = !historyOpen;
        chatThread.hidden = historyOpen;
        historyBtn.classList.toggle('active-toggle', historyOpen);

        if (!historyOpen) {
          return;
        }

        if (historyState.loading) {
          historyContent.innerHTML =
            '<div class="loading-indicator"><div class="loading-left"><span class="spinner"></span><span>Đang tải danh sách phiên...</span></div></div>';
          return;
        }

        let html = '';
        if (historyState.error) {
          html +=
            '<div class="msg error"><div class="msg-body">' +
              escapeHtml(historyState.error) +
            '</div></div>';
        }

        const sessions = Array.isArray(historyState.sessions) ? historyState.sessions : [];
        if (sessions.length === 0) {
          html +=
            '<div class="empty-state">Chưa có phiên hội thoại nào được lưu.</div>';
          historyContent.innerHTML = html;
          return;
        }

        for (const s of sessions) {
          const isActive = state.sessionId && s.session_id === state.sessionId;
          const timeLabel = s.updated_at ? new Date(s.updated_at).toLocaleString() : '';
          const countLabel = typeof s.message_count === 'number' ? ' · ' + s.message_count + ' tin nhắn' : '';
          html +=
            '<div class="history-item' + (isActive ? ' active' : '') + '" data-session-id="' + escapeHtml(s.session_id) + '">' +
              '<div class="history-item-main">' +
                '<div class="history-item-title" title="' + escapeHtml(s.title) + '">' + escapeHtml(s.title) + '</div>' +
                '<div class="history-item-meta">' + escapeHtml(s.language || 'plaintext') + escapeHtml(countLabel) + (timeLabel ? ' · ' + escapeHtml(timeLabel) : '') + '</div>' +
              '</div>' +
              '<button type="button" class="history-delete-btn" data-action="delete-session" data-session-id="' + escapeHtml(s.session_id) + '">Xóa</button>' +
            '</div>';
        }

        historyContent.innerHTML = html;
      }

      function renderMessages() {
        if (state.isLoading) {
          if (!analysisStartedAt) {
            analysisStartedAt = Date.now();
          }
          if (analysisElapsedTimer === null) {
            analysisElapsedTimer = setInterval(updateAnalysisElapsed, 1000);
          }
        } else {
          analysisStartedAt = 0;
          if (analysisElapsedTimer !== null) {
            clearInterval(analysisElapsedTimer);
            analysisElapsedTimer = null;
          }
        }

        if (!state.messages || state.messages.length === 0) {
          chatThread.innerHTML =
            '<div class="empty-state">' +
              '<h3>AI Coding Mentor</h3>' +
              '<div>Mở file mã nguồn (hoặc bôi đen đoạn code nghi ngờ lỗi), chọn cấp độ sư phạm bên dưới rồi đặt câu hỏi.</div>' +
              '<ul>' +
                '<li><strong>Level 1:</strong> Gợi ý câu hỏi tự kiểm tra</li>' +
                '<li><strong>Level 2:</strong> Giải thích nguyên nhân kỹ thuật</li>' +
                '<li><strong>Level 3:</strong> Đề xuất cách sửa &amp; Code Preview</li>' +
              '</ul>' +
            '</div>';
        } else {
          let html = '';
          for (const msg of state.messages) {
            if (msg.role === 'user') {
              const scope = msg.fileContext
                ? escapeHtml(msg.fileContext.relative_path) + ' · ' + escapeHtml(msg.fileContext.scope_mode) +
                  ' (' + msg.fileContext.start_line + '–' + msg.fileContext.end_line + ')'
                : '';
              html +=
                '<article class="msg user">' +
                  '<div class="msg-header">' +
                    '<span class="msg-role">Bạn</span>' +
                    '<span>' + escapeHtml(msg.timestamp) + '</span>' +
                  '</div>' +
                  '<div class="msg-body">' + renderTextBlock(msg.text) + '</div>' +
                  '<div class="msg-header">' +
                    '<span>' + scope + '</span>' +
                    '<span class="msg-level-tag">' + escapeHtml(LEVEL_LABELS[msg.level] || msg.level) + '</span>' +
                  '</div>' +
                '</article>';
            } else if (msg.role === 'contextRequest') {
              const filesHtml = msg.requiredContext
                .map(function (path) {
                  return '<li>' + escapeHtml(path) + '</li>';
                })
                .join('');
              const actionHtml = msg.status === 'pending'
                ? '<div class="msg-actions">' +
                    '<button type="button" class="context-allow-btn" data-action="allow-context" data-request-id="' +
                    escapeHtml(msg.id) + '">Cho phép một lần</button>' +
                    '<button type="button" class="context-deny-btn" data-action="deny-context" data-request-id="' +
                    escapeHtml(msg.id) + '">Bỏ qua</button>' +
                  '</div>'
                : '<div class="msg-body">' +
                    escapeHtml(
                      msg.status === 'reading'
                        ? 'Đang đọc các file đã được cho phép...'
                        : msg.status === 'allowed'
                          ? 'Đã cho phép đọc và gửi các file này.'
                          : msg.status === 'denied'
                            ? 'Đã từ chối; các file này chưa được đọc.'
                            : 'Không thể đọc các file được yêu cầu.'
                    ) +
                  '</div>';
              html +=
                '<article class="msg context-request">' +
                  '<div class="msg-header">' +
                    '<span class="msg-role">AI cần thêm ngữ cảnh</span>' +
                    '<span>' + escapeHtml(msg.timestamp) + '</span>' +
                  '</div>' +
                  '<div class="msg-body">' + renderMarkdown(msg.answer) + '</div>' +
                  '<ul class="context-request-files">' + filesHtml + '</ul>' +
                  '<div class="msg-body">Lệnh chỉ đọc các file trên và chỉ chạy sau khi bạn xác nhận:</div>' +
                  '<pre class="context-request-command">' +
                    escapeHtml(msg.powershellCommand) +
                  '</pre>' +
                  actionHtml +
                '</article>';
            } else if (msg.role === 'terminalRequest') {
              const statusLabel = {
                pending: 'Chờ bạn duyệt; lệnh chưa chạy.',
                running: 'Lệnh đang chạy trong terminal...',
                completed: 'Đã chạy xong; output đã gửi lại cho AI.',
                denied: 'Bạn đã từ chối; lệnh chưa chạy.',
                cancelled: 'Bạn đã dừng lệnh; không gửi yêu cầu phân tích tiếp.',
                unavailable:
                  'Không thể chạy tự động do thiếu workspace hoặc Shell Integration. Hãy sao chép lệnh, chạy thủ công rồi gửi output trong Terminal Log.',
                error: 'Không thể hoàn tất lệnh terminal.',
              }[msg.status];
              const actionsHtml = msg.status === 'pending' || msg.status === 'unavailable'
                ? '<div class="msg-actions">' +
                    '<button type="button" class="context-allow-btn" data-action="allow-terminal" data-request-id="' +
                    escapeHtml(msg.id) + '">' +
                    (msg.status === 'pending' ? 'Duyệt và chạy một lần' : 'Thử lại trong terminal') +
                    '</button>' +
                    '<button type="button" class="context-deny-btn" data-action="deny-terminal" data-request-id="' +
                    escapeHtml(msg.id) + '">Bỏ qua</button>' +
                    '<button type="button" class="copy-btn" data-action="copy-terminal-command" data-command="' +
                    escapeHtml(msg.command) + '">Sao chép lệnh</button>' +
                  '</div>'
                : '<div class="msg-body">' + escapeHtml(statusLabel) + '</div>';
              html +=
                '<article class="msg terminal-request">' +
                  '<div class="msg-header">' +
                    '<span class="msg-role">AI cần kiểm tra terminal</span>' +
                    '<span>' + escapeHtml(msg.timestamp) + '</span>' +
                  '</div>' +
                  '<div class="msg-body">' + renderMarkdown(msg.answer) + '</div>' +
                  '<div class="msg-body">Lệnh được phép chạy một lần sau khi bạn duyệt:</div>' +
                  '<pre class="context-request-command">' +
                    escapeHtml(msg.command) +
                  '</pre>' +
                  '<div class="msg-body">' + escapeHtml(statusLabel) + '</div>' +
                  actionsHtml +
                '</article>';
            } else if (msg.role === 'error') {
              const retryHtml = msg.retryable
                ? '<div class="msg-actions"><button type="button" class="retry-btn" data-action="retry-last">Thử lại</button></div>'
                : '';
              html +=
                '<article class="msg error">' +
                  '<div class="msg-header">' +
                    '<span class="msg-role">Lỗi</span>' +
                    '<span>' + escapeHtml(msg.timestamp) + '</span>' +
                  '</div>' +
                  '<div class="msg-body">' + escapeHtml(msg.text) + '</div>' +
                  retryHtml +
                '</article>';
            } else if (msg.role === 'info') {
              html +=
                '<article class="msg info">' +
                  '<div class="msg-header">' +
                    '<span class="msg-role">Thông báo</span>' +
                    '<span>' + escapeHtml(msg.timestamp) + '</span>' +
                  '</div>' +
                  '<div class="msg-body">' + escapeHtml(msg.text) + '</div>' +
                '</article>';
            } else {
              let specialBlocks = '';

              if (msg.suggestedCode !== null && msg.suggestedCode !== undefined) {
                const canApplyTarget = Boolean(
                  msg.targetRange && msg.targetApplicable
                );
                const targetLabel = canApplyTarget && msg.targetRange
                  ? 'File đích: ' + escapeHtml(msg.targetRange.relative_path) +
                    ' (dòng ' + msg.targetRange.start_line + '-' + msg.targetRange.end_line + ')'
                  : 'Chưa xác thực được file đích trong ngữ cảnh đã gửi. Hãy phân tích lại để áp dụng an toàn.';
                specialBlocks +=
                  '<div class="suggested-fix">' +
                    '<div class="suggested-fix-header">' +
                      '<span>Code Preview</span>' +
                      '<div class="suggested-fix-actions">' +
                        '<button type="button" class="copy-btn" data-copy-target="suggested">Sao chép</button>' +
                        (canApplyTarget
                          ? '<button type="button" class="apply-btn" data-action="apply-fix" data-message-id="' + escapeHtml(msg.id) + '">Mở Diff đúng file</button>'
                          : '') +
                      '</div>' +
                    '</div>' +
                    '<div class="suggested-target">' + targetLabel + '</div>' +
                    '<pre><code>' + escapeHtml(msg.suggestedCode) + '</code></pre>' +
                  '</div>';
              }

              const analysisLimitations = Array.isArray(msg.analysisLimitations)
                ? msg.analysisLimitations
                : [];
              if (
                msg.validation ||
                (msg.confidence !== null && msg.confidence !== undefined) ||
                analysisLimitations.length > 0
              ) {
                const validationSummary = msg.validation
                  ? msg.validation.status === 'passed'
                    ? 'Đầu ra đã qua kiểm tra schema/guardrail'
                    : 'Đầu ra chưa qua kiểm tra schema/guardrail'
                  : 'Chưa có trạng thái kiểm tra từ AI Engine';
                const validationNote = msg.validation
                  ? 'Trạng thái này không xác nhận code đã chạy thành công.'
                  : 'Không có kết quả xác nhận code đã chạy thành công.';
                let metadataItems =
                  '<div class="ref-item">' +
                    '<div>' + escapeHtml(validationSummary) + '</div>' +
                    '<div class="ref-meta">' + escapeHtml(validationNote) + '</div>' +
                    (msg.validation
                      ? '<div class="ref-meta">Số lần tạo lại: ' +
                        escapeHtml(String(msg.validation.retries)) + '</div>'
                      : '') +
                  '</div>';
                if (
                  typeof msg.confidence === 'number' &&
                  Number.isFinite(msg.confidence)
                ) {
                  metadataItems +=
                    '<div class="ref-item">' +
                      '<div>Độ tin cậy ước tính của AI: ' +
                        Math.round(msg.confidence * 100) + '%</div>' +
                      '<div class="ref-meta">Đây là ước lượng của mô hình, không phải xác suất đã hiệu chuẩn.</div>' +
                    '</div>';
                }
                if (analysisLimitations.length > 0) {
                  metadataItems += analysisLimitations
                    .map(function (limitation) {
                      return '<div class="ref-item">' + escapeHtml(limitation) + '</div>';
                    })
                    .join('');
                }
                specialBlocks +=
                  '<details class="references-box">' +
                    '<summary>' + escapeHtml(validationSummary) +
                      (analysisLimitations.length > 0
                        ? ' · ' + analysisLimitations.length + ' giới hạn phân tích'
                        : '') +
                    '</summary>' +
                    '<div class="ref-list">' + metadataItems + '</div>' +
                  '</details>';
              }

              if (Array.isArray(msg.findings) && msg.findings.length > 0) {
                const categoryLabels = {
                  SYNTAX: 'Cú pháp',
                  TYPE: 'Kiểu dữ liệu',
                  NAME_RESOLUTION: 'Tên biến/hàm',
                  RUNTIME: 'Lỗi khi chạy',
                  LOGIC: 'Logic',
                  BUSINESS_RULE: 'Quy tắc nghiệp vụ',
                  ENVIRONMENT_DEPENDENCY: 'Môi trường / phụ thuộc',
                  UNKNOWN: 'Chưa phân loại',
                };
                const statusLabels = {
                  CONFIRMED: 'Đã xác nhận',
                  SUSPECTED: 'Nghi vấn',
                  INSUFFICIENT_EVIDENCE: 'Chưa đủ bằng chứng',
                  NO_VIOLATION_OBSERVED: 'Không phát hiện vi phạm',
                };
                const findingItems = msg.findings.map(function (finding) {
                  const location = finding.error_location
                    ? (finding.error_location.relative_path || '') +
                      (finding.error_location.line
                        ? ':' + finding.error_location.line
                        : '')
                    : '';
                  const evidence = (finding.evidence || [])
                    .map(function (item) {
                      return '<div class="finding-evidence">' + escapeHtml(item) + '</div>';
                    })
                    .join('');
                  return (
                    '<div class="finding-item">' +
                      '<strong>' + escapeHtml(categoryLabels[finding.category] || finding.category) +
                        ' · ' + escapeHtml(finding.error_type) + '</strong>' +
                      '<div class="finding-meta">' +
                        escapeHtml(statusLabels[finding.finding_status] || finding.finding_status) +
                        ' · ' + Math.round(finding.confidence * 100) + '%' +
                        (location ? ' · ' + escapeHtml(location) : '') +
                      '</div>' +
                      '<div>' + escapeHtml(finding.root_cause) + '</div>' +
                      evidence +
                    '</div>'
                  );
                }).join('');
                specialBlocks +=
                  '<details class="references-box finding-box">' +
                    '<summary>Phát hiện sơ bộ (' + msg.findings.length + ')</summary>' +
                    '<div class="ref-list">' + findingItems + '</div>' +
                  '</details>';
              }

              if (Array.isArray(msg.references) && msg.references.length > 0) {
                let refItemsHtml = '';
                for (const ref of msg.references) {
                  refItemsHtml +=
                    '<div class="ref-item">' +
                      '<div class="ref-title">' + escapeHtml(ref.title) + '</div>' +
                      '<div class="ref-meta">' +
                        '<span>' + escapeHtml(ref.source) + '</span>' +
                        '<span>· ' + escapeHtml(ref.programming_language) + '</span>' +
                      '</div>' +
                    '</div>';
                }
                specialBlocks +=
                  '<details class="references-box">' +
                    '<summary>Nguồn tham chiếu RAG (' + msg.references.length + ')</summary>' +
                    '<div class="ref-list">' + refItemsHtml + '</div>' +
                  '</details>';
              }

              html +=
                '<article class="msg assistant">' +
                  '<div class="msg-header">' +
                    '<span class="msg-role">Mentor</span>' +
                    '<span class="msg-level-tag">' + escapeHtml(LEVEL_LABELS[msg.level] || msg.level) + '</span>' +
                  '</div>' +
                  '<div class="msg-body">' + renderMarkdown(msg.answer) + '</div>' +
                  specialBlocks +
                '</article>';
            }
          }

          if (state.isLoading) {
            const phaseText = state.loadingPhase || 'AI Mentor đang phân tích lỗi...';
            html +=
              '<div class="loading-indicator">' +
                '<div class="loading-left">' +
                  '<span class="spinner"></span>' +
                  '<span>' + escapeHtml(phaseText) + '</span>' +
                  '<span class="analysis-elapsed" id="analysis-elapsed"></span>' +
                '</div>' +
                '<button type="button" class="cancel-btn" data-action="cancel-request">Dừng</button>' +
              '</div>';
          }

          chatThread.innerHTML = html;
          updateAnalysisElapsed();
        }

        chatThread.scrollTop = chatThread.scrollHeight;
      }

      function updateAnalysisElapsed() {
        const elapsedElement = document.getElementById('analysis-elapsed');
        if (!elapsedElement || !analysisStartedAt) {
          return;
        }

        const totalSeconds = Math.floor((Date.now() - analysisStartedAt) / 1000);
        const hours = Math.floor(totalSeconds / 3600);
        const minutes = Math.floor((totalSeconds % 3600) / 60);
        const seconds = totalSeconds % 60;
        const elapsed = hours > 0
          ? hours + ':' + String(minutes).padStart(2, '0') + ':' + String(seconds).padStart(2, '0')
          : minutes + ':' + String(seconds).padStart(2, '0');
        elapsedElement.textContent = 'Đã chờ ' + elapsed;
      }

      function updateTerminalBadge() {
        const hasValue = terminalLogInput.value.trim().length > 0;
        const enabled = Boolean(includeTerminalCheckbox.checked);
        terminalLogBadge.hidden = !hasValue && !enabled;
        if (hasValue && enabled) {
          terminalLogBadge.textContent = 'Sẽ gửi';
        } else if (hasValue && !enabled) {
          terminalLogBadge.textContent = 'Đang tắt';
        } else if (enabled) {
          terminalLogBadge.textContent = 'Bật (trống)';
        }
      }

      function clearTerminalLog(defaultInclude) {
        terminalLogInput.value = '';
        terminalLogDetails.open = false;
        if (typeof defaultInclude === 'boolean') {
          includeTerminalCheckbox.checked = defaultInclude;
          state.includeTerminal = defaultInclude;
        }
        updateTerminalBadge();
      }

      function renderControls() {
        for (const btn of levelButtons) {
          const isSelected = btn.getAttribute('data-level') === state.selectedLevel;
          btn.classList.toggle('active', isSelected);
          btn.disabled = state.isLoading;
        }
        levelCaption.textContent = LEVEL_DESCRIPTIONS[state.selectedLevel] || '';
        sendBtn.disabled = state.isLoading;
        sendBtn.textContent = state.isLoading ? 'Đang gửi...' : 'Send';
        newSessionBtn.disabled = state.isLoading;
        terminalLogInput.disabled = state.isLoading;
        includeTerminalCheckbox.disabled = state.isLoading;
        includeTerminalCheckbox.checked = Boolean(state.includeTerminal);
        selectProjectFilesBtn.disabled = state.isLoading;
        clearProjectFilesBtn.disabled = state.isLoading;
        projectContextEnabledCheckbox.disabled = state.isLoading;
      }

      function renderAll() {
        renderHealth();
        renderContext();
        renderProjectFiles();
        renderHistory();
        renderMessages();
        renderControls();
        updateTerminalBadge();
      }

      function showWebviewError(errText) {
        state.isLoading = false;
        state.loadingPhase = '';
        state.messages = Array.isArray(state.messages) ? state.messages : [];
        state.messages.push({
          id: 'client-err-' + Date.now(),
          role: 'error',
          text: String(errText || 'Đã xảy ra lỗi giao diện Webview.'),
          timestamp: new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })
        });
        renderMessages();
        renderControls();
      }

      function submitQuestion(e) {
        if (e && typeof e.preventDefault === 'function') {
          e.preventDefault();
        }
        try {
          if (state.isLoading) {
            return;
          }
          const text = messageInput.value.trim();
          if (!text) {
            return;
          }
          if (historyOpen) {
            historyOpen = false;
            renderHistory();
          }

          const includeTerminal = Boolean(includeTerminalCheckbox.checked);
          const rawLog = terminalLogInput.value;
          const terminalLog = includeTerminal && rawLog.trim().length > 0 ? rawLog.trim() : null;
          const previewCtx = state.context
            ? {
                relative_path: state.context.relative_path,
                scope_mode: state.context.scope_mode,
                start_line: state.context.start_line,
                end_line: state.context.end_line,
                document_version: state.context.document_version ?? 1
              }
            : {
                relative_path: '(chưa mở file)',
                scope_mode: 'ACTIVE_FILE',
                start_line: 1,
                end_line: 1,
                document_version: 1
              };

          messageInput.value = '';
          state.messages = Array.isArray(state.messages) ? state.messages : [];
          state.messages.push({
            id: 'pending-' + Date.now(),
            role: 'user',
            text: text,
            level: state.selectedLevel,
            fileContext: previewCtx,
            errorCount: state.context ? state.context.error_count : 0,
            timestamp: new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })
          });
          state.isLoading = true;
          state.loadingPhase = 'Đang thu thập ngữ cảnh...';
          renderMessages();
          renderControls();

          vscode.postMessage({
            command: 'sendMessage',
            message: text,
            selectedLevel: state.selectedLevel,
            terminalLog: terminalLog,
            includeTerminal: includeTerminal
          });
        } catch (err) {
          showWebviewError(err && err.message ? err.message : String(err));
        }
      }

      statusBadge.addEventListener('click', function () {
        vscode.postMessage({ command: 'checkHealth' });
      });

      historyBtn.addEventListener('click', function () {
        historyOpen = !historyOpen;
        renderHistory();
        if (historyOpen) {
          vscode.postMessage({ command: 'listSessions', limit: 20, offset: 0 });
        }
      });

      historyRefreshBtn.addEventListener('click', function () {
        vscode.postMessage({ command: 'listSessions', limit: 20, offset: 0 });
      });

      historyCloseBtn.addEventListener('click', function () {
        historyOpen = false;
        renderHistory();
      });

      historyContent.addEventListener('click', function (e) {
        const target = e.target;
        if (!(target instanceof HTMLElement)) {
          return;
        }
        const delBtn = target.closest('[data-action="delete-session"]');
        if (delBtn) {
          e.stopPropagation();
          const delId = delBtn.getAttribute('data-session-id');
          if (delId) {
            vscode.postMessage({ command: 'deleteSession', sessionId: delId });
          }
          return;
        }
        const item = target.closest('.history-item');
        if (item) {
          const sid = item.getAttribute('data-session-id');
          if (sid) {
            vscode.postMessage({ command: 'loadSession', sessionId: sid });
          }
        }
      });

      newSessionBtn.addEventListener('click', function () {
        historyOpen = false;
        clearTerminalLog();
        vscode.postMessage({ command: 'newSession' });
      });

      includeTerminalCheckbox.addEventListener('change', function () {
        state.includeTerminal = Boolean(includeTerminalCheckbox.checked);
        updateTerminalBadge();
        vscode.postMessage({
          command: 'setIncludeTerminal',
          includeTerminal: state.includeTerminal
        });
      });

      selectProjectFilesBtn.addEventListener('click', function () {
        vscode.postMessage({ command: 'selectProjectFiles' });
      });

      clearProjectFilesBtn.addEventListener('click', function () {
        vscode.postMessage({ command: 'clearProjectFiles' });
      });

      projectContextEnabledCheckbox.addEventListener('change', function () {
        vscode.postMessage({
          command: 'setProjectContext',
          enabled: Boolean(projectContextEnabledCheckbox.checked)
        });
      });

      terminalLogInput.addEventListener('input', updateTerminalBadge);

      for (const btn of levelButtons) {
        btn.addEventListener('click', function () {
          const level = btn.getAttribute('data-level');
          if (level) {
            state.selectedLevel = level;
            renderControls();
            vscode.postMessage({ command: 'selectLevel', selectedLevel: level });
          }
        });
      }

      sendBtn.addEventListener('click', submitQuestion);

      messageInput.addEventListener('keydown', function (e) {
        if (e.key === 'Enter' && !e.shiftKey) {
          e.preventDefault();
          submitQuestion(e);
        }
      });

      chatThread.addEventListener('click', function (e) {
        const target = e.target;
        if (!(target instanceof HTMLElement)) {
          return;
        }

        const cancelBtn = target.closest('[data-action="cancel-request"]');
        if (cancelBtn) {
          vscode.postMessage({ command: 'cancelRequest' });
          return;
        }

        const allowContextBtn = target.closest('[data-action="allow-context"]');
        if (allowContextBtn) {
          vscode.postMessage({
            command: 'allowContextRequest',
            requestId: allowContextBtn.getAttribute('data-request-id') || ''
          });
          return;
        }

        const denyContextBtn = target.closest('[data-action="deny-context"]');
        if (denyContextBtn) {
          vscode.postMessage({
            command: 'denyContextRequest',
            requestId: denyContextBtn.getAttribute('data-request-id') || ''
          });
          return;
        }

        const allowTerminalBtn = target.closest('[data-action="allow-terminal"]');
        if (allowTerminalBtn) {
          vscode.postMessage({
            command: 'allowTerminalRequest',
            requestId: allowTerminalBtn.getAttribute('data-request-id') || ''
          });
          return;
        }

        const denyTerminalBtn = target.closest('[data-action="deny-terminal"]');
        if (denyTerminalBtn) {
          vscode.postMessage({
            command: 'denyTerminalRequest',
            requestId: denyTerminalBtn.getAttribute('data-request-id') || ''
          });
          return;
        }

        const copyTerminalCommandBtn = target.closest('[data-action="copy-terminal-command"]');
        if (copyTerminalCommandBtn) {
          const command = copyTerminalCommandBtn.getAttribute('data-command') || '';
          vscode.postMessage({ command: 'copyText', text: command });
          return;
        }

        const retryBtn = target.closest('[data-action="retry-last"]');
        if (retryBtn) {
          vscode.postMessage({ command: 'retryLast' });
          return;
        }

        const applyBtn = target.closest('[data-action="apply-fix"]');
        if (applyBtn) {
          const messageId = applyBtn.getAttribute('data-message-id') || '';
          const matched = (state.messages || []).find(function (m) {
            return m && m.id === messageId;
          });
          const container = applyBtn.closest('.suggested-fix');
          const codeEl = container ? container.querySelector('pre code') : null;
          const suggestedCode = matched && typeof matched.suggestedCode === 'string'
            ? matched.suggestedCode
            : (codeEl ? codeEl.textContent || '' : '');
          vscode.postMessage({
            command: 'applySuggestedCode',
            messageId: messageId,
            suggestedCode: suggestedCode,
            fileContext: matched ? matched.fileContext || null : null
          });
          return;
        }

        const btn = target.closest('.copy-btn');
        if (!btn) {
          return;
        }
        const container = btn.closest('.code-card, .suggested-fix');
        const codeEl = container ? container.querySelector('pre code') : null;
        if (!codeEl) {
          return;
        }
        const textToCopy = codeEl.textContent || '';
        vscode.postMessage({ command: 'copyText', text: textToCopy });

        const originalLabel = btn.textContent;
        btn.textContent = 'Đã chép!';
        setTimeout(function () {
          btn.textContent = originalLabel;
        }, 1400);
      });

      window.addEventListener('message', function (event) {
        try {
          const msg = event.data;
          if (!msg || typeof msg !== 'object') {
            return;
          }
          if (msg.type === 'stateSync') {
            state = msg.state;
            renderAll();
          } else if (msg.type === 'contextUpdate') {
            state.context = msg.context;
            renderContext();
          } else if (msg.type === 'contextSelectionUpdate') {
            state.selectedProjectFiles = msg.files || [];
            state.relatedProjectFiles = msg.relatedFiles || [];
            state.workspaceFiles = msg.workspaceFiles || [];
            renderProjectFiles();
          } else if (msg.type === 'healthUpdate') {
            state.health = msg.health;
            renderHealth();
          } else if (msg.type === 'historyUpdate') {
            historyState = msg.history || { sessions: [], loading: false, error: null };
            renderHistory();
          } else if (msg.type === 'closeHistory') {
            historyOpen = false;
            renderHistory();
          } else if (msg.type === 'clearTerminalLog') {
            clearTerminalLog(msg.includeTerminal);
          } else if (msg.type === 'focusInput') {
            messageInput.focus();
          } else if (msg.type === 'restoreInput') {
            if (!messageInput.value) {
              messageInput.value = msg.text || '';
            }
            messageInput.focus();
          } else if (msg.type === 'prefillInput') {
            messageInput.value = msg.text || '';
            messageInput.focus();
          }
        } catch (err) {
          showWebviewError(err && err.message ? err.message : String(err));
        }
      });

      vscode.postMessage({ command: 'ready' });
    })();
  </script>
</body>
</html>`;
  }
}
