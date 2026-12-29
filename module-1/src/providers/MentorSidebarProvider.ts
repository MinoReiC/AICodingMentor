import { randomBytes, randomUUID } from 'crypto';
import * as vscode from 'vscode';
import {
  isApiClientError,
  MAX_PAYLOAD_BYTES,
  MentorApiClient,
} from '../services/apiClient';
import { ContextCollector } from '../services/contextCollector';
import { DebugContextService } from '../services/debugContext';
import { SuggestedCodeContentProvider } from '../services/diffProvider';
import { sanitizeTerminalLog, splitMessageAndTerminalLog } from '../services/sanitizer';
import { TerminalCaptureService } from '../services/terminalCapture';
import {
  AnalysisMode,
  AnalyzeDebugRequest,
  BackendHealthStatus,
  CapturedTerminalError,
  ContextPreview,
  DebugRuntimeState,
  FileContext,
  MistakeStatItem,
  PedagogicalLevel,
  ReferenceItem,
  ResolvedAnalysisMode,
  SessionSummary,
  UserDocumentItem,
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
  references: ReferenceItem[];
  analysisMode?: ResolvedAnalysisMode;
  usedUserDocs?: string[];
  errorCategory?: string | null;
  hypothesisFeedback?: string | null;
  agentTrace?: Record<string, unknown> | null;
  fileContext?: FileContext | null;
  timestamp: string;
}

interface ErrorChatMessage {
  id: string;
  role: 'error';
  text: string;
  retryable?: boolean;
  openDocsAction?: boolean;
  timestamp: string;
}

interface InfoChatMessage {
  id: string;
  role: 'info';
  text: string;
  timestamp: string;
}

type ChatMessage =
  | UserChatMessage
  | AssistantChatMessage
  | ErrorChatMessage
  | InfoChatMessage;

interface PendingRetryPayload {
  message: string;
  selectedLevel: PedagogicalLevel;
  rawTerminalLog: string | null;
  includeTerminal: boolean;
  analysisMode: AnalysisMode;
  selectedDocumentIds: string[];
  debugRuntimeState?: DebugRuntimeState | null;
  userHypothesis?: string | null;
}

interface ContextSnapshot {
  userMessage: string;
  code: string;
  language: string;
  diagnostics: AnalyzeDebugRequest['diagnostics'];
  fileContext: FileContext;
  selectionRange: vscode.Range | null;
  rawTerminalLog: string | null;
  includeTerminal: boolean;
  analysisMode: AnalysisMode;
  selectedDocumentIds: string[];
  debugRuntimeState?: DebugRuntimeState | null;
}

export interface SidebarRuntimeSettings {
  includeTerminalByDefault: boolean;
  autoCollectDiagnostics: boolean;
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
      userHypothesis?: string | null;
    }
  | { command?: 'retryLast'; type?: 'retryLast' }
  | {
      command?: 'escalateLevel';
      type?: 'escalateLevel';
      targetLevel: PedagogicalLevel;
      terminalLog?: string | null;
      includeTerminal?: boolean;
      userHypothesis?: string | null;
    }
  | { command?: 'cancelRequest'; type?: 'cancelRequest' }
  | { command?: 'selectLevel'; type?: 'selectLevel'; selectedLevel: PedagogicalLevel }
  | { command?: 'setIncludeTerminal'; type?: 'setIncludeTerminal'; includeTerminal: boolean }
  | { command?: 'newSession'; type?: 'newSession' }
  | { command?: 'checkHealth'; type?: 'checkHealth' }
  | { command?: 'switchToBackend'; type?: 'switchToBackend' }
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
  | { command?: 'deleteSession'; type?: 'deleteSession'; sessionId: string }
  | { command?: 'setAnalysisMode'; type?: 'setAnalysisMode'; analysisMode: AnalysisMode }
  | { command?: 'listDocuments'; type?: 'listDocuments' }
  | { command?: 'uploadDocument'; type?: 'uploadDocument' }
  | { command?: 'toggleDocumentSelection'; type?: 'toggleDocumentSelection'; documentId: string }
  | { command?: 'deleteDocument'; type?: 'deleteDocument'; documentId: string }
  | { command?: 'toggleAttachCapturedTerminal'; type?: 'toggleAttachCapturedTerminal'; attach?: boolean }
  | { command?: 'dismissCapturedTerminal'; type?: 'dismissCapturedTerminal' }
  | { command?: 'toggleStrictMentor'; type?: 'toggleStrictMentor'; enabled?: boolean }
  | { command?: 'toggleAttachDebugState'; type?: 'toggleAttachDebugState'; attach?: boolean }
  | { command?: 'captureDebugState'; type?: 'captureDebugState' }
  | { command?: 'dismissDebugState'; type?: 'dismissDebugState' }
  | { command?: 'listMistakes'; type?: 'listMistakes' }
  | { command?: 'resetMistakes'; type?: 'resetMistakes' };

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
  private selectedLevel: PedagogicalLevel = 'DETAILED_EXPLANATION';
  private includeTerminal: boolean;
  private healthStatus: BackendHealthStatus;
  private activeAbortController: AbortController | null = null;
  private lastFailedRequest: PendingRetryPayload | null = null;
  private lastContextSnapshot: ContextSnapshot | null = null;
  private readonly selectionRanges = new Map<string, vscode.Range>();

  private sessionsList: SessionSummary[] = [];
  private historyLoading = false;
  private historyError: string | null = null;

  private analysisMode: AnalysisMode = 'AUTO';
  private userDocs: UserDocumentItem[] = [];
  private selectedDocumentIds = new Set<string>();
  private docsLoading = false;
  private docsError: string | null = null;
  private attachCapturedTerminal: boolean;

  private mistakesList: MistakeStatItem[] = [];
  private mistakesTotalRecorded = 0;
  private mistakesLoading = false;
  private mistakesError: string | null = null;
  private strictMentorMode = false;
  private attachDebugState = true;

  constructor(
    private readonly contextCollector: ContextCollector,
    private readonly apiClient: MentorApiClient,
    private readonly diffProvider: SuggestedCodeContentProvider = new SuggestedCodeContentProvider(),
    private readonly getRuntimeSettings: () => SidebarRuntimeSettings = () => ({
      includeTerminalByDefault: false,
      autoCollectDiagnostics: true,
    }),
    private readonly onRequestSwitchToBackend?: () => Promise<void>,
    private readonly terminalCapture?: TerminalCaptureService,
    private readonly onRequestUpdateBackendUrl?: (nextUrl: string) => Promise<void>,
    private readonly debugContext?: DebugContextService
  ) {
    const initialInclude = Boolean(
      this.getRuntimeSettings().includeTerminalByDefault
    );
    this.includeTerminal = initialInclude;
    this.attachCapturedTerminal = initialInclude;
    this.healthStatus = this.apiClient.isMockMode()
      ? { mode: 'mock', status: 'mock', online: true }
      : { mode: 'backend', status: 'checking', online: false };
  }

  private async switchMockToBackend(): Promise<void> {
    if (this.onRequestSwitchToBackend) {
      await this.onRequestSwitchToBackend();
    }
    this.healthStatus = this.apiClient.isMockMode()
      ? { mode: 'mock', status: 'mock', online: true }
      : { mode: 'backend', status: 'checking', online: false };
    this.syncFullState();
    await this.refreshHealth();
    if (!this.apiClient.isMockMode()) {
      void this.handleListDocuments(true);
      void this.handleListMistakes(true);
      return;
    }
    void vscode.window.showWarningMessage(
      'Vẫn còn cấu hình aiCodingMentor.useMockMode = true trong Settings. Hãy tắt thủ công trong Settings.',
      'Mở Settings'
    ).then((picked) => {
      if (picked === 'Mở Settings') {
        void vscode.commands.executeCommand(
          'workbench.action.openSettings',
          'aiCodingMentor.useMockMode'
        );
      }
    });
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
    void this.refreshHealth();
  }

  public async resetSession(): Promise<void> {
    this.cancelOngoingRequest();
    this.sessionId = null;
    this.messages = [];
    this.isLoading = false;
    this.loadingPhase = '';
    this.selectedLevel = 'DETAILED_EXPLANATION';
    this.lastFailedRequest = null;
    this.lastContextSnapshot = null;
    this.selectionRanges.clear();
    this.syncFullState();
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
    const { includeTerminalByDefault } = this.getRuntimeSettings();
    this.includeTerminal = Boolean(includeTerminalByDefault);
    this.attachCapturedTerminal = Boolean(includeTerminalByDefault);
    this.healthStatus = this.apiClient.isMockMode()
      ? { mode: 'mock', status: 'mock', online: true }
      : { mode: 'backend', status: 'checking', online: false };
    this.refreshContextPreview();
    this.syncFullState();
    void this.refreshHealth();
  }

  public refreshTerminalCapture(): void {
    const captured = this.terminalCapture?.getLatestError() ?? null;
    if (captured) {
      this.attachCapturedTerminal = true;
    }
    if (!this.view) {
      return;
    }
    void this.view.webview.postMessage({
      type: 'terminalCaptureUpdate',
      terminalCapture: this.buildCapturedTerminalSummary(captured),
      attachCapturedTerminal: this.attachCapturedTerminal,
    });
  }

  public refreshDebugContext(): void {
    const captured = this.debugContext?.getLatestState() ?? null;
    if (captured) {
      this.attachDebugState = true;
    }
    if (!this.view) {
      return;
    }
    void this.view.webview.postMessage({
      type: 'debugCaptureUpdate',
      debugCapture: this.buildDebugCaptureSummary(captured),
      attachDebugState: this.attachDebugState,
    });
  }

  private buildDebugCaptureSummary(captured: DebugRuntimeState | null): {
    sessionName: string;
    stoppedReason: string;
    filePath: string;
    line: number;
    variableCount: number;
    variablesPreview: string;
    capturedAt: string;
  } | null {
    if (!captured) {
      return null;
    }
    const entries = Object.entries(captured.variables || {});
    const preview = entries
      .slice(0, 3)
      .map(([k, v]) => `${k}=${v}`)
      .join(', ');
    return {
      sessionName: captured.session_name,
      stoppedReason: captured.stopped_reason || 'breakpoint',
      filePath: captured.file_path || '(frame)',
      line: captured.line || 0,
      variableCount: entries.length,
      variablesPreview: preview,
      capturedAt: captured.captured_at || '',
    };
  }

  private buildCapturedTerminalSummary(
    captured: CapturedTerminalError | null
  ): {
    commandLine: string;
    exitCode: number | undefined;
    lineCount: number;
    capturedAt: string;
  } | null {
    if (!captured) {
      return null;
    }
    return {
      commandLine: captured.commandLine,
      exitCode: captured.exitCode,
      lineCount: captured.lineCount,
      capturedAt: captured.capturedAt,
    };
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

  private normalizeBackendUrlInput(rawInput: string): string | null {
    const trimmed = rawInput.trim().replace(/\/+$/, '');
    if (!trimmed) {
      return null;
    }
    if (/^\d{2,5}$/.test(trimmed)) {
      const port = Number(trimmed);
      if (port >= 1 && port <= 65535) {
        return `http://localhost:${port}`;
      }
      return null;
    }
    try {
      const parsed = new URL(trimmed);
      if (parsed.protocol !== 'http:' && parsed.protocol !== 'https:') {
        return null;
      }
      return trimmed;
    } catch {
      return null;
    }
  }

  private async promptChangeBackendUrl(): Promise<void> {
    const currentUrl =
      this.healthStatus.backendUrl || 'http://localhost:8000';
    const raw = await vscode.window.showInputBox({
      title: 'Đổi cổng hoặc URL Backend (Module 2)',
      value: currentUrl,
      prompt:
        'Nhập số cổng (ví dụ 8080 -> http://localhost:8080) hoặc URL đầy đủ (ví dụ https://api.yourdomain.com).',
      validateInput: (val) =>
        this.normalizeBackendUrlInput(val)
          ? null
          : 'Nhập số cổng hợp lệ (1–65535) hoặc URL bắt đầu bằng http:// / https://',
    });
    if (!raw) {
      return;
    }
    const nextUrl = this.normalizeBackendUrlInput(raw);
    if (!nextUrl) {
      return;
    }
    if (this.onRequestUpdateBackendUrl) {
      await this.onRequestUpdateBackendUrl(nextUrl);
    } else {
      try {
        await vscode.workspace
          .getConfiguration('aiCodingMentor')
          .update('backendBaseUrl', nextUrl, vscode.ConfigurationTarget.Global);
      } catch {
        // Fallback silently if settings are unavailable in tests
      }
    }
    await this.refreshHealth();
    if (this.healthStatus.online) {
      void this.handleListDocuments(true);
    }
  }

  public async handleWebviewMessage(msg: WebviewIncomingMessage): Promise<void> {
    const action = msg?.command ?? msg?.type;
    try {
      switch (action) {
        case 'ready':
          this.syncFullState();
          await this.refreshHealth();
          void this.handleListDocuments(true);
          void this.handleListMistakes(true);
          break;

        case 'newSession':
          await this.resetSession();
          break;

        case 'checkHealth':
          if (this.apiClient.isMockMode() || this.healthStatus.mode === 'mock') {
            const choice = await vscode.window.showInformationMessage(
              'Đang chạy Mock Mode (giả lập cục bộ, không gọi Backend).',
              {
                modal: true,
                detail:
                  'Chọn "Kết nối Backend thật" để tắt Mock Mode ở cả User Settings & Workspace Settings và kết nối tới Backend.',
              },
              'Kết nối Backend thật',
              'Mở Settings'
            );
            if (choice === 'Kết nối Backend thật') {
              await this.switchMockToBackend();
              break;
            } else if (choice === 'Mở Settings') {
              void vscode.commands.executeCommand(
                'workbench.action.openSettings',
                'aiCodingMentor.useMockMode'
              );
            }
          }
          await this.refreshHealth();
          if (!this.apiClient.isMockMode() && this.healthStatus.status === 'unhealthy') {
            const failedUrl =
              this.healthStatus.backendUrl || 'http://localhost:8000';
            const picked = await vscode.window.showWarningMessage(
              `Không kết nối được Backend tại ${failedUrl}. Nếu bạn chạy Docker ở cổng khác (ví dụ 8080), hãy đổi cổng/URL ngay.`,
              'Đổi cổng / URL Backend',
              'Mở Settings'
            );
            if (picked === 'Đổi cổng / URL Backend') {
              await this.promptChangeBackendUrl();
            } else if (picked === 'Mở Settings') {
              void vscode.commands.executeCommand(
                'workbench.action.openSettings',
                'aiCodingMentor.backendBaseUrl'
              );
            }
          }
          break;

        case 'switchToBackend':
          await this.switchMockToBackend();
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
              typeof msg.userHypothesis === 'string' ? msg.userHypothesis : null
            );
          }
          break;

        case 'retryLast':
          if (this.lastFailedRequest && !this.isLoading) {
            const retryPayload = this.lastFailedRequest;
            this.analysisMode = retryPayload.analysisMode;
            this.selectedDocumentIds = new Set(retryPayload.selectedDocumentIds);
            await this.handleSendMessage(
              retryPayload.message,
              retryPayload.selectedLevel,
              retryPayload.rawTerminalLog,
              retryPayload.includeTerminal,
              retryPayload.userHypothesis ?? null
            );
          }
          break;

        case 'escalateLevel':
          if ('targetLevel' in msg && msg.targetLevel && !this.isLoading) {
            await this.handleEscalateLevel(
              msg.targetLevel,
              msg.terminalLog ?? null,
              msg.includeTerminal ?? this.includeTerminal,
              typeof msg.userHypothesis === 'string' ? msg.userHypothesis : null
            );
          }
          break;

        case 'cancelRequest':
          this.cancelOngoingRequest();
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

        case 'setAnalysisMode':
          if (
            'analysisMode' in msg &&
            (msg.analysisMode === 'AUTO' ||
              msg.analysisMode === 'STANDARD' ||
              msg.analysisMode === 'BUSINESS_DOCS')
          ) {
            this.analysisMode = msg.analysisMode;
            this.syncFullState();
          }
          break;

        case 'listDocuments':
          await this.handleListDocuments(false);
          break;

        case 'uploadDocument':
          await this.handleUploadDocument();
          break;

        case 'toggleDocumentSelection':
          if ('documentId' in msg && typeof msg.documentId === 'string') {
            if (this.selectedDocumentIds.has(msg.documentId)) {
              this.selectedDocumentIds.delete(msg.documentId);
            } else {
              this.selectedDocumentIds.add(msg.documentId);
            }
            this.postDocsUpdate();
            this.syncFullState();
          }
          break;

        case 'deleteDocument':
          if ('documentId' in msg && typeof msg.documentId === 'string') {
            await this.handleDeleteDocument(msg.documentId);
          }
          break;

        case 'toggleAttachCapturedTerminal':
          this.attachCapturedTerminal =
            'attach' in msg && typeof msg.attach === 'boolean'
              ? msg.attach
              : !this.attachCapturedTerminal;
          this.syncFullState();
          break;

        case 'dismissCapturedTerminal':
          this.attachCapturedTerminal = false;
          this.terminalCapture?.clear();
          this.syncFullState();
          break;

        case 'toggleStrictMentor':
          this.strictMentorMode =
            'enabled' in msg && typeof msg.enabled === 'boolean'
              ? msg.enabled
              : !this.strictMentorMode;
          this.syncFullState();
          break;

        case 'toggleAttachDebugState':
          this.attachDebugState =
            'attach' in msg && typeof msg.attach === 'boolean'
              ? msg.attach
              : !this.attachDebugState;
          this.syncFullState();
          break;

        case 'captureDebugState': {
          const captured = await this.debugContext?.captureActiveSession();
          if (captured) {
            this.attachDebugState = true;
          } else {
            void vscode.window.showInformationMessage(
              'Chưa có phiên Debug VS Code nào đang dừng tại Breakpoint. Hãy đặt Breakpoint và nhấn F5 (Debug) rồi bấm "Bắt DAP".'
            );
          }
          this.syncFullState();
          break;
        }

        case 'dismissDebugState':
          this.attachDebugState = false;
          this.debugContext?.clear();
          this.syncFullState();
          break;

        case 'listMistakes':
          await this.handleListMistakes(false);
          break;

        case 'resetMistakes':
          await this.handleResetMistakes();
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
        return 'Gợi ý (cũ)';
      case 'DETAILED_EXPLANATION':
        return 'Mức 1 · Giải thích';
      case 'SOLUTION':
        return 'Mức 2 · Giải pháp';
      default:
        return 'Mức 1 · Giải thích';
    }
  }

  private async handleSendMessage(
    rawMessage: string,
    level: PedagogicalLevel,
    rawTerminalLog: string | null = null,
    includeTerminal: boolean = true,
    userHypothesis: string | null = null
  ): Promise<void> {
    if (this.isLoading) {
      return;
    }

    const trimmed = rawMessage.trim();
    if (!trimmed) {
      if (
        level === 'SOLUTION' &&
        (this.sessionId || this.lastContextSnapshot) &&
        this.messages.some((m) => m.role === 'assistant')
      ) {
        await this.handleEscalateLevel('SOLUTION', rawTerminalLog, includeTerminal, userHypothesis);
        return;
      }
      this.syncFullState();
      return;
    }

    this.selectedLevel = level;

    const extracted =
      rawTerminalLog && rawTerminalLog.trim().length > 0
        ? {
            message: trimmed,
            terminalLog: includeTerminal ? sanitizeTerminalLog(rawTerminalLog) : null,
          }
        : splitMessageAndTerminalLog(trimmed);
    const effectiveApiMessage = extracted.message || trimmed;
    const capturedError = this.terminalCapture?.getLatestError() ?? null;
    const sanitizedTerminalLog =
      extracted.terminalLog ??
      (this.attachCapturedTerminal && capturedError ? capturedError.sanitizedLog : null);
    const effectiveRawLog = rawTerminalLog ?? sanitizedTerminalLog;
    this.includeTerminal = Boolean(sanitizedTerminalLog);

    this.isLoading = true;
    this.loadingPhase = 'Đang thu thập ngữ cảnh...';
    this.syncFullState();

    const { autoCollectDiagnostics } = this.getRuntimeSettings();
    const collectorAny = this.contextCollector as ContextCollector & {
      collectForMessage?: (
        msg: string,
        opts?: { autoCollectDiagnostics?: boolean }
      ) => ReturnType<ContextCollector['collect']> | Promise<ReturnType<ContextCollector['collect']>>;
    };
    const collected =
      typeof collectorAny.collectForMessage === 'function'
        ? await collectorAny.collectForMessage(effectiveApiMessage, {
            autoCollectDiagnostics,
          })
        : this.contextCollector.collect({
            autoCollectDiagnostics,
          });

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
    } else if (!this.apiClient.isMockMode()) {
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

    const selectedDocIds = Array.from(this.selectedDocumentIds);
    const activeDebugState = this.attachDebugState
      ? (this.debugContext?.getLatestState() ?? null)
      : null;
    this.lastContextSnapshot = {
      userMessage: effectiveApiMessage,
      code,
      language,
      diagnostics,
      fileContext,
      selectionRange: capturedSelectionRange,
      rawTerminalLog: effectiveRawLog,
      includeTerminal: Boolean(sanitizedTerminalLog),
      analysisMode: this.analysisMode,
      selectedDocumentIds: selectedDocIds,
      debugRuntimeState: activeDebugState,
    };

    await this.executeAnalyzeRequest({
      displayMessage: trimmed,
      apiMessage: effectiveApiMessage,
      level,
      code,
      language,
      diagnostics,
      fileContext,
      capturedSelectionRange,
      rawTerminalLog: effectiveRawLog,
      sanitizedTerminalLog,
      analysisMode: this.analysisMode,
      selectedDocumentIds: selectedDocIds,
      debugRuntimeState: activeDebugState,
      userHypothesis: userHypothesis?.trim() ? userHypothesis.trim() : null,
      restoreTextOnOverflow: trimmed,
    });
  }

  private async handleEscalateLevel(
    targetLevel: PedagogicalLevel,
    rawTerminalLog: string | null,
    includeTerminal: boolean,
    userHypothesis: string | null = null
  ): Promise<void> {
    if (this.isLoading) {
      return;
    }

    this.selectedLevel = targetLevel;
    this.includeTerminal = Boolean(includeTerminal);
    this.isLoading = true;
    this.loadingPhase = 'Đang thu thập ngữ cảnh nâng cấp...';
    this.syncFullState();

    const { autoCollectDiagnostics } = this.getRuntimeSettings();
    const snapshot = this.lastContextSnapshot;
    const lastUserMessage = [...this.messages]
      .reverse()
      .find((m): m is UserChatMessage => m.role === 'user');
    const baseQuestion = (
      snapshot?.userMessage ||
      lastUserMessage?.text ||
      'Phân tích lỗi trong đoạn mã hiện tại.'
    ).trim();

    const collectorAny = this.contextCollector as ContextCollector & {
      collectForMessage?: (
        msg: string,
        opts?: { autoCollectDiagnostics?: boolean }
      ) => ReturnType<ContextCollector['collect']> | Promise<ReturnType<ContextCollector['collect']>>;
    };
    const collected =
      typeof collectorAny.collectForMessage === 'function'
        ? await collectorAny.collectForMessage(baseQuestion, {
            autoCollectDiagnostics,
          })
        : this.contextCollector.collect({
            autoCollectDiagnostics,
          });

    let code = '';
    let language = 'python';
    let diagnostics: AnalyzeDebugRequest['diagnostics'] = [];
    let fileContext: FileContext = {
      relative_path: '(chưa mở file)',
      scope_mode: 'ACTIVE_FILE',
      start_line: 1,
      end_line: 1,
      document_version: 1,
    };
    let capturedSelectionRange: vscode.Range | null = null;

    if (
      collected.ok &&
      (!snapshot ||
        collected.data.file_context.relative_path === snapshot.fileContext.relative_path)
    ) {
      const keepSnapshotSelection =
        snapshot &&
        snapshot.fileContext.scope_mode === 'SELECTION' &&
        collected.data.file_context.scope_mode === 'ACTIVE_FILE' &&
        collected.data.file_context.document_version === snapshot.fileContext.document_version;

      if (keepSnapshotSelection && snapshot) {
        code = snapshot.code;
        language = snapshot.language;
        diagnostics = collected.data.diagnostics;
        fileContext = snapshot.fileContext;
        capturedSelectionRange = snapshot.selectionRange;
      } else {
        code = collected.data.code;
        language = collected.data.language;
        diagnostics = collected.data.diagnostics;
        fileContext = collected.data.file_context;
        capturedSelectionRange = collected.data.selectionRange;
      }
    } else if (snapshot) {
      code = snapshot.code;
      language = snapshot.language;
      diagnostics = snapshot.diagnostics;
      fileContext = snapshot.fileContext;
      capturedSelectionRange = snapshot.selectionRange;
    } else if (collected.ok) {
      code = collected.data.code;
      language = collected.data.language;
      diagnostics = collected.data.diagnostics;
      fileContext = collected.data.file_context;
      capturedSelectionRange = collected.data.selectionRange;
    } else if (!this.apiClient.isMockMode()) {
      this.isLoading = false;
      this.loadingPhase = '';
      this.messages.push({
        id: randomUUID(),
        role: 'error',
        text: collected.message,
        retryable: false,
        timestamp: this.formatTime(),
      });
      this.syncFullState();
      return;
    }

    const effectiveRawLog =
      rawTerminalLog && rawTerminalLog.trim().length > 0
        ? rawTerminalLog
        : (snapshot?.rawTerminalLog ?? null);
    const sanitizedTerminalLog = this.includeTerminal
      ? sanitizeTerminalLog(effectiveRawLog)
      : null;

    const displayMessage =
      targetLevel === 'SOLUTION'
        ? 'Xem giải pháp & sửa code'
        : 'Giải thích lỗi chi tiết';
    const prefix =
      targetLevel === 'SOLUTION'
        ? 'Dựa trên kết quả giải thích lỗi trước đó (không phân tích lại từ đầu), hãy đưa ra hướng sửa và mã nguồn đề xuất tối thiểu cho vấn đề: '
        : 'Hãy chỉ rõ vị trí lỗi, phân loại lỗi và giải thích chi tiết nguyên nhân cho vấn đề: ';
    const apiMessage = `${prefix}${baseQuestion}`.slice(0, 4000);

    const escalatedAnalysisMode = this.analysisMode ?? snapshot?.analysisMode ?? 'AUTO';
    const escalatedDocIds =
      this.selectedDocumentIds.size > 0
        ? Array.from(this.selectedDocumentIds)
        : (snapshot?.selectedDocumentIds ?? []);
    const activeDebugState = this.attachDebugState
      ? (this.debugContext?.getLatestState() ?? snapshot?.debugRuntimeState ?? null)
      : null;

    this.lastContextSnapshot = {
      userMessage: baseQuestion,
      code,
      language,
      diagnostics,
      fileContext,
      selectionRange: capturedSelectionRange,
      rawTerminalLog: effectiveRawLog,
      includeTerminal: this.includeTerminal,
      analysisMode: escalatedAnalysisMode,
      selectedDocumentIds: escalatedDocIds,
      debugRuntimeState: activeDebugState,
    };

    await this.executeAnalyzeRequest({
      displayMessage,
      apiMessage,
      level: targetLevel,
      code,
      language,
      diagnostics,
      fileContext,
      capturedSelectionRange,
      rawTerminalLog: effectiveRawLog,
      sanitizedTerminalLog,
      analysisMode: escalatedAnalysisMode,
      selectedDocumentIds: escalatedDocIds,
      debugRuntimeState: activeDebugState,
      userHypothesis: userHypothesis?.trim() ? userHypothesis.trim() : null,
      restoreTextOnOverflow: null,
    });
  }

  private async executeAnalyzeRequest(params: {
    displayMessage: string;
    apiMessage: string;
    level: PedagogicalLevel;
    code: string;
    language: string;
    diagnostics: AnalyzeDebugRequest['diagnostics'];
    fileContext: FileContext;
    capturedSelectionRange: vscode.Range | null;
    rawTerminalLog: string | null;
    sanitizedTerminalLog: string | null;
    analysisMode: AnalysisMode;
    selectedDocumentIds: string[];
    debugRuntimeState?: DebugRuntimeState | null;
    userHypothesis?: string | null;
    restoreTextOnOverflow: string | null;
  }): Promise<void> {
    const {
      displayMessage,
      apiMessage,
      level,
      code,
      language,
      diagnostics,
      fileContext,
      capturedSelectionRange,
      rawTerminalLog,
      sanitizedTerminalLog,
      analysisMode,
      selectedDocumentIds,
      debugRuntimeState = null,
      userHypothesis = null,
      restoreTextOnOverflow,
    } = params;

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
      if (this.view && restoreTextOnOverflow) {
        void this.view.webview.postMessage({
          type: 'restoreInput',
          text: restoreTextOnOverflow,
        });
      }
      return;
    }

    const effectiveSelectedIds =
      analysisMode === 'STANDARD' ? [] : selectedDocumentIds;
    const payload: AnalyzeDebugRequest = {
      request_id: randomUUID(),
      session_id: this.sessionId,
      message: apiMessage,
      code,
      language,
      selected_level: level,
      diagnostics,
      terminal_log: sanitizedTerminalLog,
      file_context: fileContext,
      use_user_docs: analysisMode !== 'STANDARD',
      analysis_mode: analysisMode,
      selected_document_ids: effectiveSelectedIds,
      debug_runtime_state: debugRuntimeState,
      user_hypothesis: userHypothesis,
    };

    const payloadBytes = Buffer.byteLength(JSON.stringify(payload), 'utf8');
    if (payloadBytes > MAX_PAYLOAD_BYTES) {
      this.isLoading = false;
      this.loadingPhase = '';
      const warningText =
        `Cảnh báo kích thước gói tin (${payloadBytes.toLocaleString('en-US')} bytes vượt giới hạn 100 KB / ${MAX_PAYLOAD_BYTES.toLocaleString('en-US')} bytes). ` +
        `Đã dừng gửi: vui lòng bôi đen riêng hàm hoặc đoạn code chứa lỗi (SELECTION) thay vì gửi toàn bộ file.`;
      void vscode.window.showWarningMessage(warningText);
      this.messages.push({
        id: randomUUID(),
        role: 'error',
        text: warningText,
        retryable: false,
        timestamp: this.formatTime(),
      });
      this.syncFullState();
      if (this.view && restoreTextOnOverflow) {
        void this.view.webview.postMessage({
          type: 'restoreInput',
          text: restoreTextOnOverflow,
        });
      }
      return;
    }

    const userMessage: UserChatMessage = {
      id: randomUUID(),
      role: 'user',
      text: displayMessage,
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
      message: apiMessage,
      selectedLevel: level,
      rawTerminalLog,
      includeTerminal: this.includeTerminal,
      analysisMode,
      selectedDocumentIds,
      debugRuntimeState,
      userHypothesis,
    };

    try {
      const response = await this.apiClient.analyzeDebug(
        payload,
        abortController.signal
      );
      this.sessionId = response.session_id;
      this.lastFailedRequest = null;

      const assistantId = response.request_id || randomUUID();
      if (capturedSelectionRange) {
        this.selectionRanges.set(assistantId, capturedSelectionRange);
      }

      const resolvedLevel = response.level ?? level;
      const assistantMessage: AssistantChatMessage = {
        id: assistantId,
        role: 'assistant',
        level: resolvedLevel,
        answer: response.answer,
        suggestedCode:
          resolvedLevel === 'SOLUTION' ? response.suggested_code : null,
        references: Array.isArray(response.references) ? response.references : [],
        analysisMode: response.analysis_mode ?? 'STANDARD',
        usedUserDocs: Array.isArray(response.used_user_docs) ? response.used_user_docs : [],
        errorCategory: response.error_category ?? null,
        hypothesisFeedback: response.hypothesis_feedback ?? null,
        agentTrace: response.agent_trace ?? null,
        fileContext,
        timestamp: this.formatTime(),
      };
      this.messages.push(assistantMessage);
      void this.handleListMistakes(true);
      await this.refreshHealth();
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
        const openDocsAction =
          isApiClientError(err) &&
          (err.code === 'USER_DOCS_REQUIRED' ||
            err.code === 'USER_DOCS_NOT_READY' ||
            err.code === 'USER_DOC_INVALID');

        this.messages.push({
          id: randomUUID(),
          role: 'error',
          text: errorText,
          retryable,
          openDocsAction,
          timestamp: this.formatTime(),
        });
        await this.refreshHealth();
      }
    } finally {
      if (this.activeAbortController === abortController) {
        this.activeAbortController = null;
      }
      this.isLoading = false;
      this.loadingPhase = '';
      this.syncFullState();
    }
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
    const fileContext = payloadFileContext ?? matchedMsg?.fileContext ?? null;

    if (!fileContext || fileContext.relative_path === '(chưa mở file)') {
      const uri = this.diffProvider.registerSuggestedContent(
        messageId || randomUUID(),
        'suggested-fix.txt',
        suggestedCode
      );
      await vscode.window.showTextDocument(uri, { preview: false });
      return;
    }

    const openDoc = this.findOpenDocument(fileContext.relative_path);
    const savedRange = messageId ? this.selectionRanges.get(messageId) : undefined;

    const canDirectApply =
      Boolean(openDoc) &&
      openDoc!.version === fileContext.document_version &&
      fileContext.scope_mode === 'SELECTION' &&
      fileContext.start_line >= 1 &&
      fileContext.end_line >= fileContext.start_line &&
      fileContext.end_line <= openDoc!.lineCount;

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

    // Otherwise open Diff View (vscode.diff) safely without overwriting
    const originalUri =
      openDoc?.uri ?? (await this.resolveWorkspaceUri(fileContext.relative_path));
    const suggestedUri = this.diffProvider.registerSuggestedContent(
      messageId || randomUUID(),
      fileContext.relative_path,
      suggestedCode
    );

    if (originalUri) {
      const reasonNote = !openDoc
        ? 'Tệp gốc hiện không mở trong Editor'
        : openDoc.version !== fileContext.document_version
          ? 'Tệp gốc đã được chỉnh sửa sau khi gửi câu hỏi'
          : 'Phạm vi là toàn tệp (ACTIVE_FILE)';

      await vscode.commands.executeCommand(
        'vscode.diff',
        originalUri,
        suggestedUri,
        `So sánh sửa lỗi: ${fileContext.relative_path}`
      );
      void vscode.window.showInformationMessage(
        `${reasonNote}. Đã mở Diff View để bạn đối chiếu và áp dụng thủ công.`
      );
    } else {
      await vscode.window.showTextDocument(suggestedUri, { preview: false });
      void vscode.window.showWarningMessage(
        `Không tìm thấy tệp gốc "${fileContext.relative_path}" trong workspace. Đã mở mã đề xuất ở tab riêng.`
      );
    }
  }

  private findOpenDocument(relativePath: string): vscode.TextDocument | undefined {
    const visibleMatch = vscode.window.visibleTextEditors?.find(
      (editor) =>
        !editor.document.isClosed &&
        vscode.workspace.asRelativePath(editor.document.uri) === relativePath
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
          vscode.workspace.asRelativePath(input.uri) === relativePath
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
    const matches = await vscode.workspace.findFiles(relativePath, undefined, 1);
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

  private async handleListDocuments(silent: boolean = false): Promise<void> {
    if (!silent) {
      this.docsLoading = true;
      this.docsError = null;
      this.postDocsUpdate();
    }
    try {
      const res = await this.apiClient.listDocuments();
      this.userDocs = Array.isArray(res.documents) ? res.documents : [];
      const validReadyIds = new Set(
        this.userDocs
          .filter((doc) => doc.status === 'SUCCESS')
          .map((doc) => doc.document_id)
      );
      this.selectedDocumentIds = new Set(
        Array.from(this.selectedDocumentIds).filter((id) => validReadyIds.has(id))
      );
      this.docsLoading = false;
      this.postDocsUpdate();
      this.syncFullState();
    } catch (err) {
      this.docsLoading = false;
      if (!silent) {
        this.docsError =
          err instanceof Error ? err.message : 'Không thể tải danh sách tài liệu RAG.';
        this.postDocsUpdate();
      }
    }
  }

  private async handleUploadDocument(): Promise<void> {
    this.docsError = null;
    const picked = await vscode.window.showOpenDialog({
      title: 'Chọn tài liệu nghiệp vụ / RAG cá nhân (.pdf, .docx, .md, .txt)',
      canSelectMany: false,
      filters: {
        'Tài liệu RAG': ['pdf', 'docx', 'md', 'txt'],
      },
    });
    if (!picked || picked.length === 0) {
      return;
    }

    const fileUri = picked[0];
    this.docsLoading = true;
    this.postDocsUpdate();

    try {
      const rawBytes = await vscode.workspace.fs.readFile(fileUri);
      if (rawBytes.byteLength === 0) {
        throw new Error('Tệp được chọn bị rỗng.');
      }
      if (rawBytes.byteLength > 10 * 1024 * 1024) {
        throw new Error('Dung lượng tệp vượt quá giới hạn 10 MB.');
      }
      const fileName =
        fileUri.fsPath.split(/[\\/]/).pop() ||
        fileUri.path.split('/').pop() ||
        'document';
      const uploaded = await this.apiClient.uploadDocument(fileName, rawBytes);
      this.userDocs = [
        uploaded,
        ...this.userDocs.filter((d) => d.document_id !== uploaded.document_id),
      ];
      if (uploaded.status === 'SUCCESS') {
        this.selectedDocumentIds.add(uploaded.document_id);
        this.analysisMode = 'BUSINESS_DOCS';
        void vscode.window.showInformationMessage(
          `Đã nạp tài liệu "${uploaded.file_name}" (${uploaded.chunk_count} chunks) và bật chế độ Business Docs.`
        );
      } else {
        this.docsError =
          uploaded.error_message ||
          `Xử lý tài liệu "${uploaded.file_name}" thất bại (${uploaded.status}).`;
      }
    } catch (err) {
      this.docsError =
        err instanceof Error ? err.message : 'Tải tài liệu RAG thất bại.';
    } finally {
      this.docsLoading = false;
      this.postDocsUpdate();
      this.syncFullState();
    }
  }

  private async handleDeleteDocument(documentId: string): Promise<void> {
    this.docsError = null;
    try {
      await this.apiClient.deleteDocument(documentId);
      this.userDocs = this.userDocs.filter((d) => d.document_id !== documentId);
      this.selectedDocumentIds.delete(documentId);
      if (this.selectedDocumentIds.size === 0 && this.analysisMode === 'BUSINESS_DOCS') {
        this.analysisMode = 'AUTO';
      }
      this.postDocsUpdate();
      this.syncFullState();
    } catch (err) {
      this.docsError =
        err instanceof Error ? err.message : 'Không thể xóa tài liệu RAG.';
      this.postDocsUpdate();
    }
  }

  private postDocsUpdate(): void {
    if (!this.view) {
      return;
    }
    void this.view.webview.postMessage({
      type: 'docsUpdate',
      docs: {
        documents: this.userDocs,
        selectedIds: Array.from(this.selectedDocumentIds),
        analysisMode: this.analysisMode,
        loading: this.docsLoading,
        error: this.docsError,
      },
    });
  }

  private async handleListMistakes(silent: boolean = false): Promise<void> {
    if (!silent) {
      this.mistakesLoading = true;
      this.mistakesError = null;
      this.postMistakesUpdate();
    }
    try {
      const res = await this.apiClient.getMistakeProfile(5);
      this.mistakesList = Array.isArray(res.mistakes) ? res.mistakes : [];
      this.mistakesTotalRecorded = Number(res.total_recorded ?? 0);
      this.mistakesLoading = false;
      this.postMistakesUpdate();
      this.syncFullState();
    } catch (err) {
      this.mistakesLoading = false;
      if (!silent) {
        this.mistakesError =
          err instanceof Error ? err.message : 'Không thể tải thống kê điểm yếu.';
        this.postMistakesUpdate();
      }
    }
  }

  private async handleResetMistakes(): Promise<void> {
    this.mistakesLoading = true;
    this.mistakesError = null;
    this.postMistakesUpdate();
    try {
      await this.apiClient.resetMistakeProfile();
      this.mistakesList = [];
      this.mistakesTotalRecorded = 0;
      this.mistakesLoading = false;
      this.postMistakesUpdate();
      this.syncFullState();
    } catch (err) {
      this.mistakesLoading = false;
      this.mistakesError =
        err instanceof Error ? err.message : 'Không thể đặt lại thống kê điểm yếu.';
      this.postMistakesUpdate();
    }
  }

  private postMistakesUpdate(): void {
    if (!this.view) {
      return;
    }
    void this.view.webview.postMessage({
      type: 'mistakesUpdate',
      mistakes: {
        items: this.mistakesList,
        totalRecorded: this.mistakesTotalRecorded,
        loading: this.mistakesLoading,
        error: this.mistakesError,
      },
    });
  }

  private normalizeLevel(raw: unknown): PedagogicalLevel {
    if (raw === 'BASIC_HINT' || raw === 'Level 1') {
      return 'BASIC_HINT';
    }
    if (raw === 'SOLUTION' || raw === 'Level 3') {
      return 'SOLUTION';
    }
    return 'DETAILED_EXPLANATION';
  }

  private syncFullState(): void {
    if (!this.view) {
      return;
    }
    const { autoCollectDiagnostics } = this.getRuntimeSettings();
    const captured = this.terminalCapture?.getLatestError() ?? null;
    const capturedDebug = this.debugContext?.getLatestState() ?? null;
    void this.view.webview.postMessage({
      type: 'stateSync',
      state: {
        sessionId: this.sessionId,
        messages: this.messages,
        isLoading: this.isLoading,
        loadingPhase: this.loadingPhase,
        selectedLevel: this.selectedLevel,
        includeTerminal: this.includeTerminal,
        analysisMode: this.analysisMode,
        selectedDocumentIds: Array.from(this.selectedDocumentIds),
        readyDocsCount: this.userDocs.filter((d) => d.status === 'SUCCESS').length,
        terminalCapture: this.buildCapturedTerminalSummary(captured),
        attachCapturedTerminal: this.attachCapturedTerminal,
        debugCapture: this.buildDebugCaptureSummary(capturedDebug),
        attachDebugState: this.attachDebugState,
        strictMentorMode: this.strictMentorMode,
        mistakesCount: this.mistakesList.length,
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
    const isInitialMock = this.apiClient.isMockMode();
    const initialBadgeClass = isInitialMock ? 'mock' : 'checking';
    const initialBadgeText = isInitialMock ? 'MOCK MODE' : 'Đang kết nối...';
    const initialHealthJson = JSON.stringify(this.healthStatus).replace(/</g, '\\u003c');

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

    .status-badge.checking {
      background-color: rgba(128, 128, 128, 0.2);
      color: var(--vscode-descriptionForeground, var(--vscode-foreground));
      border-color: rgba(128, 128, 128, 0.35);
    }

    .mock-notice-bar {
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 6px;
      padding: 6px 10px;
      font-size: 11px;
      border-bottom: 1px solid rgba(210, 153, 34, 0.45);
      background-color: rgba(210, 153, 34, 0.12);
      color: var(--vscode-foreground);
      flex-shrink: 0;
    }

    .mock-notice-bar[hidden] {
      display: none;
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

    .escalate-btn {
      background-color: var(--vscode-button-secondaryBackground, rgba(128, 128, 128, 0.2));
      color: var(--vscode-button-secondaryForeground, var(--vscode-foreground));
      border: 1px solid var(--vscode-button-background, rgba(14, 99, 156, 0.6));
      border-radius: 4px;
      padding: 4px 10px;
      font-size: 11px;
      font-weight: 600;
      cursor: pointer;
    }

    .escalate-btn:hover {
      background-color: var(--vscode-button-background);
      color: var(--vscode-button-foreground);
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
      grid-template-columns: repeat(2, 1fr);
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

    /* Docs Panel & Mode / Terminal Strip */
    .docs-mode-bar {
      display: grid;
      grid-template-columns: repeat(3, 1fr);
      gap: 4px;
    }

    .mode-btn {
      padding: 4px 4px;
      border-radius: 4px;
      border: 1px solid var(--vscode-panel-border, rgba(128, 128, 128, 0.35));
      background-color: var(--vscode-input-background);
      color: var(--vscode-foreground);
      font-size: 10.5px;
      cursor: pointer;
      text-align: center;
    }

    .mode-btn.active {
      background-color: var(--vscode-button-background);
      color: var(--vscode-button-foreground);
      border-color: var(--vscode-button-background);
      font-weight: 600;
    }

    .docs-hint {
      font-size: 11px;
      color: var(--vscode-descriptionForeground);
      line-height: 1.35;
    }

    .doc-item {
      display: flex;
      align-items: flex-start;
      justify-content: space-between;
      gap: 8px;
      padding: 7px 9px;
      border-radius: var(--radius);
      border: 1px solid var(--vscode-panel-border, rgba(128, 128, 128, 0.25));
      background-color: var(--vscode-editor-background);
    }

    .doc-item.selected {
      border-color: var(--vscode-focusBorder, var(--vscode-button-background));
    }

    .doc-select-label {
      display: flex;
      align-items: flex-start;
      gap: 7px;
      min-width: 0;
      flex: 1;
      cursor: pointer;
    }

    .doc-status-badge {
      display: inline-block;
      font-size: 9.5px;
      font-weight: 600;
      padding: 1px 5px;
      border-radius: 3px;
      margin-left: 4px;
    }

    .doc-status-badge.success {
      background-color: rgba(63, 185, 80, 0.16);
      color: var(--vscode-testing-iconPassed, #3fb950);
    }

    .doc-status-badge.failed {
      background-color: rgba(248, 81, 73, 0.16);
      color: var(--vscode-errorForeground, #f85149);
    }

    .doc-status-badge.processing {
      background-color: rgba(210, 153, 34, 0.18);
      color: var(--vscode-editorWarning-foreground, #cca700);
    }

    .composer-strip {
      display: flex;
      flex-direction: column;
      gap: 5px;
    }

    .mode-summary-row {
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 6px;
      flex-wrap: wrap;
    }

    .mode-pill-btn {
      display: inline-flex;
      align-items: center;
      gap: 5px;
      padding: 2px 7px;
      border-radius: 4px;
      font-size: 10.5px;
      border: 1px solid var(--vscode-panel-border, rgba(128, 128, 128, 0.35));
      background-color: var(--vscode-textBlockQuote-background, rgba(128, 128, 128, 0.15));
      color: var(--vscode-foreground);
      cursor: pointer;
    }

    .mode-pill-btn.business {
      border-color: var(--vscode-button-background);
      color: var(--vscode-textLink-foreground, #3794ff);
      font-weight: 600;
    }

    .terminal-capture-bar {
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 6px;
      padding: 4px 7px;
      border-radius: 4px;
      font-size: 10.5px;
      border: 1px solid rgba(210, 153, 34, 0.45);
      background-color: rgba(210, 153, 34, 0.1);
    }

    .terminal-capture-info {
      min-width: 0;
      flex: 1;
      white-space: nowrap;
      overflow: hidden;
      text-overflow: ellipsis;
    }

    .terminal-capture-actions {
      display: flex;
      align-items: center;
      gap: 4px;
      flex-shrink: 0;
    }

    .mini-toggle-btn {
      padding: 1px 6px;
      font-size: 10px;
      border-radius: 3px;
      border: 1px solid var(--vscode-panel-border, rgba(128, 128, 128, 0.4));
      background: transparent;
      color: var(--vscode-foreground);
      cursor: pointer;
    }

    .mini-toggle-btn.active {
      background-color: var(--vscode-button-background);
      color: var(--vscode-button-foreground);
      border-color: var(--vscode-button-background);
      font-weight: 600;
    }

    .used-docs-banner {
      font-size: 10.5px;
      color: var(--vscode-textLink-foreground, #3794ff);
      padding: 3px 6px;
      border-radius: 3px;
      background-color: rgba(55, 148, 255, 0.08);
      border-left: 2px solid var(--vscode-textLink-foreground, #3794ff);
    }

    .debug-capture-bar {
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 6px;
      padding: 4px 7px;
      border-radius: 4px;
      font-size: 10.5px;
      border: 1px solid rgba(55, 148, 255, 0.45);
      background-color: rgba(55, 148, 255, 0.1);
    }

    .hypothesis-gate {
      display: flex;
      flex-direction: column;
      gap: 4px;
      padding: 6px 8px;
      border-radius: 5px;
      border: 1px solid rgba(55, 148, 255, 0.45);
      background-color: rgba(55, 148, 255, 0.08);
    }

    .hypothesis-gate[hidden] {
      display: none;
    }

    .hypothesis-gate-header {
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 6px;
      font-size: 10.5px;
      font-weight: 600;
      color: var(--vscode-foreground);
    }

    .hypothesis-hint-tag {
      font-size: 9.5px;
      padding: 1px 5px;
      border-radius: 3px;
      background-color: var(--vscode-badge-background);
      color: var(--vscode-badge-foreground);
    }

    .hypothesis-row {
      display: flex;
      align-items: center;
      gap: 5px;
    }

    .hypothesis-row input {
      flex: 1;
      min-width: 0;
      padding: 4px 7px;
      font-size: 11.5px;
      border-radius: 4px;
      border: 1px solid var(--vscode-input-border, rgba(128, 128, 128, 0.4));
      background-color: var(--vscode-input-background);
      color: var(--vscode-input-foreground);
      outline: none;
    }

    .hypothesis-row input:focus {
      border-color: var(--vscode-focusBorder);
    }

    .hypothesis-warn {
      font-size: 10.5px;
      color: var(--vscode-editorWarning-foreground, #d29922);
    }

    .hypothesis-warn[hidden] {
      display: none;
    }

    .hypothesis-feedback-box {
      font-size: 11.5px;
      padding: 6px 8px;
      border-radius: 4px;
      background-color: rgba(63, 185, 80, 0.1);
      border-left: 3px solid var(--vscode-testing-iconPassed, #3fb950);
    }

    .agent-trace-note {
      font-size: 10px;
      color: var(--vscode-descriptionForeground);
      opacity: 0.85;
    }

    .mistake-item {
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 8px;
      padding: 7px 9px;
      border-radius: var(--radius);
      border: 1px solid var(--vscode-panel-border, rgba(128, 128, 128, 0.25));
      background-color: var(--vscode-editor-background);
    }

    .mistake-badge {
      font-size: 10px;
      font-weight: 600;
      padding: 2px 6px;
      border-radius: 999px;
      background-color: rgba(210, 153, 34, 0.18);
      color: var(--vscode-editorWarning-foreground, #d29922);
      white-space: nowrap;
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
          class="status-badge ${initialBadgeClass}"
          title="Nhấn để kiểm tra lại kết nối"
        >
          <span class="status-dot"></span>
          <span id="statusText">${initialBadgeText}</span>
        </button>
      </div>
      <div class="header-actions">
        <button id="mistakesBtn" type="button" class="btn-secondary" title="Thống kê lỗi thường gặp theo ngôn ngữ">
          Điểm yếu
        </button>
        <button id="docsBtn" type="button" class="btn-secondary" title="Quản lý tài liệu cá nhân / Business Rules (RAG)">
          Tài liệu
        </button>
        <button id="historyBtn" type="button" class="btn-secondary" title="Xem lịch sử phiên hội thoại">
          Lịch sử
        </button>
        <button id="newSessionBtn" type="button" class="btn-secondary" title="Bắt đầu phiên debug mới (reset session_id)">
          New Session
        </button>
      </div>
    </header>

    <div id="mockNoticeBar" class="mock-notice-bar" ${isInitialMock ? '' : 'hidden'}>
      <span>Đang chạy <strong>Mock Mode</strong> (chưa gọi Backend)</span>
      <button id="switchBackendBtn" type="button" class="mini-toggle-btn active" data-action="switch-to-backend">
        Kết nối Backend thật
      </button>
    </div>

    <section id="contextBar" class="context-bar" aria-live="polite"></section>

    <section id="docsPanel" class="history-panel" hidden>
      <div class="history-header">
        <span class="history-title">Tài liệu cá nhân (Business RAG)</span>
        <div class="header-actions">
          <button id="docsUploadBtn" type="button" class="btn-secondary">+ Tải lên</button>
          <button id="docsRefreshBtn" type="button" class="btn-secondary">Làm mới</button>
          <button id="docsCloseBtn" type="button" class="btn-secondary">Đóng</button>
        </div>
      </div>
      <div class="docs-mode-bar" role="group" aria-label="Chế độ phân tích tài liệu">
        <button type="button" class="mode-btn active" data-mode="AUTO">Tự động</button>
        <button type="button" class="mode-btn" data-mode="STANDARD">Code thường</button>
        <button type="button" class="mode-btn" data-mode="BUSINESS_DOCS">Theo Tài liệu</button>
      </div>
      <div id="docsModeHint" class="docs-hint"></div>
      <div id="docsContent" class="history-list"></div>
    </section>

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

    <section id="mistakesPanel" class="history-panel" hidden>
      <div class="history-header">
        <span class="history-title">Điểm yếu thường gặp (Mistake Profile)</span>
        <div class="header-actions">
          <button id="mistakesRefreshBtn" type="button" class="btn-secondary">Làm mới</button>
          <button id="mistakesResetBtn" type="button" class="btn-secondary">Đặt lại</button>
          <button id="mistakesCloseBtn" type="button" class="btn-secondary">Đóng</button>
        </div>
      </div>
      <div id="mistakesContent" class="history-list"></div>
    </section>

    <main id="chatThread" class="chat-thread"></main>

    <footer class="composer">
      <div class="composer-strip">
        <div class="mode-summary-row">
          <button id="modeSummaryBtn" type="button" class="mode-pill-btn" title="Nhấn để chọn chế độ phân tích & tài liệu Business">
            Chế độ: Tự động
          </button>
          <div class="header-actions">
            <button id="captureDapBtn" type="button" class="mode-pill-btn" title="Bắt giá trị biến tại Breakpoint (F5 Debug)">
              ⚡ DAP
            </button>
            <button id="strictMentorBtn" type="button" class="mode-pill-btn" title="Khi Bật: yêu cầu đoán nguyên nhân lỗi trước khi mở khóa Mức 2">
              Luyện tập: Tắt
            </button>
          </div>
        </div>
        <div id="terminalCaptureBar" class="terminal-capture-bar" hidden></div>
        <div id="debugCaptureBar" class="debug-capture-bar" hidden></div>
      </div>
      <div class="level-selector" role="group" aria-label="Cấp độ hỗ trợ">
        <button type="button" class="level-btn active" data-level="DETAILED_EXPLANATION">
          Mức 1<br />Giải thích lỗi
        </button>
        <button type="button" class="level-btn" data-level="SOLUTION">
          Mức 2<br />Giải pháp &amp; Sửa
        </button>
      </div>
      <div id="levelCaption" class="level-caption">
        Mức 1: Chỉ rõ vị trí lỗi, loại lỗi (cú pháp/logic/runtime) &amp; giải thích nguyên nhân
      </div>
      <div id="hypothesisGate" class="hypothesis-gate" hidden>
        <div class="hypothesis-gate-header">
          <span>Bạn đoán lỗi nằm ở đâu?</span>
          <span class="hypothesis-hint-tag">Learn-Review</span>
        </div>
        <div class="hypothesis-row">
          <input
            id="hypothesisInput"
            type="text"
            maxlength="1500"
            placeholder="Nhập ngắn gọn 1 câu dự đoán nguyên nhân để mở Mức 2..."
          />
          <button id="hypothesisSubmitBtn" type="button" class="mini-toggle-btn active">Kiểm tra &amp; Mở</button>
        </div>
        <div id="hypothesisWarn" class="hypothesis-warn" hidden>
          Hãy gõ ngắn gọn 1 câu dự đoán nguyên nhân trước khi mở khóa Mức 2 (hoặc bấm "Luyện tập" để tắt).
        </div>
      </div>
      <div class="input-row">
        <textarea
          id="messageInput"
          placeholder="Hỏi AI Coding Mentor hoặc dán trực tiếp lỗi Terminal / Traceback vào đây... (Enter gửi, Shift+Enter xuống dòng)"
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
      const mockNoticeBar = document.getElementById('mockNoticeBar');
      const switchBackendBtn = document.getElementById('switchBackendBtn');
      const docsBtn = document.getElementById('docsBtn');
      const mistakesBtn = document.getElementById('mistakesBtn');
      const historyBtn = document.getElementById('historyBtn');
      const newSessionBtn = document.getElementById('newSessionBtn');
      const contextBar = document.getElementById('contextBar');
      const docsPanel = document.getElementById('docsPanel');
      const docsContent = document.getElementById('docsContent');
      const docsModeHint = document.getElementById('docsModeHint');
      const docsUploadBtn = document.getElementById('docsUploadBtn');
      const docsRefreshBtn = document.getElementById('docsRefreshBtn');
      const docsCloseBtn = document.getElementById('docsCloseBtn');
      const docsModeButtons = Array.from(document.querySelectorAll('.mode-btn'));
      const modeSummaryBtn = document.getElementById('modeSummaryBtn');
      const captureDapBtn = document.getElementById('captureDapBtn');
      const strictMentorBtn = document.getElementById('strictMentorBtn');
      const terminalCaptureBar = document.getElementById('terminalCaptureBar');
      const debugCaptureBar = document.getElementById('debugCaptureBar');
      const historyPanel = document.getElementById('historyPanel');
      const historyContent = document.getElementById('historyContent');
      const historyRefreshBtn = document.getElementById('historyRefreshBtn');
      const historyCloseBtn = document.getElementById('historyCloseBtn');
      const mistakesPanel = document.getElementById('mistakesPanel');
      const mistakesContent = document.getElementById('mistakesContent');
      const mistakesRefreshBtn = document.getElementById('mistakesRefreshBtn');
      const mistakesResetBtn = document.getElementById('mistakesResetBtn');
      const mistakesCloseBtn = document.getElementById('mistakesCloseBtn');
      const hypothesisGate = document.getElementById('hypothesisGate');
      const hypothesisInput = document.getElementById('hypothesisInput');
      const hypothesisSubmitBtn = document.getElementById('hypothesisSubmitBtn');
      const hypothesisWarn = document.getElementById('hypothesisWarn');
      const chatThread = document.getElementById('chatThread');
      const messageInput = document.getElementById('messageInput');
      const sendBtn = document.getElementById('sendBtn');
      const levelCaption = document.getElementById('levelCaption');
      const levelButtons = Array.from(document.querySelectorAll('.level-btn'));

      const LEVEL_LABELS = {
        BASIC_HINT: 'Gợi ý cơ bản (cũ)',
        DETAILED_EXPLANATION: 'Mức 1: Giải thích lỗi',
        SOLUTION: 'Mức 2: Giải pháp & Sửa'
      };

      const LEVEL_DESCRIPTIONS = {
        BASIC_HINT: 'Gợi ý cơ bản (phiên cũ)',
        DETAILED_EXPLANATION: 'Mức 1: Chỉ rõ vị trí lỗi, phân loại lỗi & giải thích nguyên nhân (chưa sửa code)',
        SOLUTION: 'Mức 2: Dựa trên phân tích trước đó để đề xuất hướng sửa & Code Preview'
      };

      let state = {
        sessionId: null,
        messages: [],
        isLoading: false,
        loadingPhase: '',
        selectedLevel: 'DETAILED_EXPLANATION',
        includeTerminal: false,
        analysisMode: 'AUTO',
        selectedDocumentIds: [],
        readyDocsCount: 0,
        terminalCapture: null,
        attachCapturedTerminal: false,
        debugCapture: null,
        attachDebugState: true,
        strictMentorMode: false,
        mistakesCount: 0,
        health: ${initialHealthJson},
        context: null
      };

      let pendingEscalationFromM1 = false;
      let mistakesOpen = false;
      let mistakesState = {
        items: [],
        totalRecorded: 0,
        loading: false,
        error: null
      };

      let docsOpen = false;
      let docsState = {
        documents: [],
        selectedIds: [],
        analysisMode: 'AUTO',
        loading: false,
        error: null
      };

      let historyOpen = false;
      let historyState = {
        sessions: [],
        loading: false,
        error: null,
        activeSessionId: null
      };

      const MODE_HINTS = {
        AUTO: 'Tự động: Gửi code thường khi không chọn tài liệu; nếu đã tích chọn tài liệu bên dưới hoặc câu hỏi nhắc đến nghiệp vụ/tài liệu, Backend sẽ kiểm tra trước và bật Business Docs.',
        STANDARD: 'Code thường: Chỉ kiểm tra cú pháp, runtime & lỗi kỹ thuật từ AST/Log (bỏ qua tài liệu cá nhân để tiết kiệm token).',
        BUSINESS_DOCS: 'Theo Tài liệu (Business): Bắt buộc đối chiếu code với các tài liệu cá nhân đã chọn. Nếu chưa có tài liệu hợp lệ, Backend chặn ngay trước khi gọi AI.'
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
        const health = state.health || { mode: 'backend', status: 'checking', online: false };
        statusBadge.classList.remove('mock', 'checking', 'healthy', 'degraded', 'unhealthy');

        if (health.mode === 'mock' || health.status === 'mock') {
          statusBadge.classList.add('mock');
          statusText.textContent = 'MOCK MODE';
          statusBadge.title = 'Đang chạy Mock Mode cục bộ (nhấn để chuyển sang Backend thật hoặc làm mới)';
          if (mockNoticeBar) {
            mockNoticeBar.hidden = false;
          }
          return;
        }

        if (mockNoticeBar) {
          mockNoticeBar.hidden = true;
        }

        if (health.status === 'checking') {
          statusBadge.classList.add('checking');
          statusText.textContent = 'Đang kết nối...';
          statusBadge.title = 'Đang kiểm tra kết nối tới Backend...';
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

      function renderDocsPanel() {
        const currentMode = state.analysisMode || 'AUTO';
        const selectedCount = Array.isArray(state.selectedDocumentIds) ? state.selectedDocumentIds.length : 0;
        const readyCount = Number(state.readyDocsCount || 0);
        const docsLabelCount = selectedCount > 0 ? selectedCount : readyCount;
        docsBtn.textContent = docsLabelCount > 0 ? 'Tài liệu (' + docsLabelCount + ')' : 'Tài liệu';
        docsBtn.classList.toggle('active-toggle', docsOpen);

        docsPanel.hidden = !docsOpen;
        mistakesPanel.hidden = docsOpen || !mistakesOpen;
        historyPanel.hidden = docsOpen || mistakesOpen || !historyOpen;
        chatThread.hidden = docsOpen || mistakesOpen || historyOpen;
        historyBtn.classList.toggle('active-toggle', !docsOpen && !mistakesOpen && historyOpen);
        mistakesBtn.classList.toggle('active-toggle', !docsOpen && mistakesOpen);

        for (const btn of docsModeButtons) {
          btn.classList.toggle('active', btn.getAttribute('data-mode') === currentMode);
          btn.disabled = state.isLoading;
        }
        docsModeHint.textContent = MODE_HINTS[currentMode] || MODE_HINTS.AUTO;

        if (!docsOpen) {
          return;
        }

        if (docsState.loading) {
          docsContent.innerHTML =
            '<div class="loading-indicator"><div class="loading-left"><span class="spinner"></span><span>Đang đồng bộ tài liệu RAG...</span></div></div>';
          return;
        }

        let html = '';
        if (docsState.error) {
          html +=
            '<div class="msg error"><div class="msg-body">' +
              escapeHtml(docsState.error) +
            '</div></div>';
        }

        const documents = Array.isArray(docsState.documents) ? docsState.documents : [];
        if (documents.length === 0) {
          html +=
            '<div class="empty-state">Chưa có tài liệu cá nhân nào. Nhấn <strong>+ Tải lên</strong> (.pdf, .docx, .md, .txt) để nạp quy tắc nghiệp vụ cho AI đối chiếu.</div>';
          docsContent.innerHTML = html;
          return;
        }

        const selectedSet = new Set(Array.isArray(state.selectedDocumentIds) ? state.selectedDocumentIds : []);
        for (const doc of documents) {
          const isReady = doc.status === 'SUCCESS';
          const isChecked = isReady && selectedSet.has(doc.document_id);
          const badgeClass = isReady ? 'success' : (doc.status === 'FAILED' ? 'failed' : 'processing');
          const statusLabel = isReady
            ? ('SUCCESS · ' + doc.chunk_count + ' chunks')
            : (doc.status === 'FAILED' ? 'FAILED' : 'PROCESSING');
          const sizeKb = Math.max(1, Math.round((doc.file_size_bytes || 0) / 1024));
          html +=
            '<div class="doc-item' + (isChecked ? ' selected' : '') + '">' +
              '<label class="doc-select-label">' +
                '<input type="checkbox" data-action="toggle-doc" data-doc-id="' + escapeHtml(doc.document_id) + '"' +
                  (isChecked ? ' checked' : '') + (isReady ? '' : ' disabled') + ' />' +
                '<div class="history-item-main">' +
                  '<div class="history-item-title" title="' + escapeHtml(doc.file_name) + '">' +
                    escapeHtml(doc.file_name) +
                    '<span class="doc-status-badge ' + badgeClass + '">' + escapeHtml(statusLabel) + '</span>' +
                  '</div>' +
                  '<div class="history-item-meta">' +
                    escapeHtml(String(doc.file_type || '').toUpperCase()) + ' · ' + sizeKb + ' KB' +
                    (doc.error_message ? ' · ' + escapeHtml(doc.error_message) : '') +
                  '</div>' +
                '</div>' +
              '</label>' +
              '<button type="button" class="history-delete-btn" data-action="delete-doc" data-doc-id="' + escapeHtml(doc.document_id) + '">Xóa</button>' +
            '</div>';
        }
        docsContent.innerHTML = html;
      }

      function renderComposerMeta() {
        const mode = state.analysisMode || 'AUTO';
        const selectedCount = Array.isArray(state.selectedDocumentIds) ? state.selectedDocumentIds.length : 0;
        const readyCount = Number(state.readyDocsCount || 0);
        modeSummaryBtn.classList.toggle('business', mode === 'BUSINESS_DOCS' || (mode === 'AUTO' && selectedCount > 0));
        if (mode === 'STANDARD') {
          modeSummaryBtn.textContent = 'Chế độ: Code thường';
        } else if (mode === 'BUSINESS_DOCS') {
          const count = selectedCount > 0 ? selectedCount : readyCount;
          modeSummaryBtn.textContent = 'Chế độ: Business Docs (' + count + ' tài liệu)';
        } else if (selectedCount > 0) {
          modeSummaryBtn.textContent = 'Chế độ: Tự động → Business Docs (' + selectedCount + ' đã chọn)';
        } else {
          modeSummaryBtn.textContent = 'Chế độ: Tự động' + (readyCount > 0 ? ' (' + readyCount + ' tài liệu sẵn sàng)' : '');
        }

        const cap = state.terminalCapture;
        if (!cap) {
          terminalCaptureBar.hidden = true;
          terminalCaptureBar.innerHTML = '';
        } else {
          terminalCaptureBar.hidden = false;
          const exitText = typeof cap.exitCode === 'number' ? 'exit ' + cap.exitCode : 'error';
          terminalCaptureBar.innerHTML =
            '<span class="terminal-capture-info" title="' + escapeHtml(cap.commandLine) + '">' +
              'Terminal lỗi (' + escapeHtml(exitText) + '): <strong>' + escapeHtml(cap.commandLine) + '</strong> (' + cap.lineCount + ' dòng)' +
            '</span>' +
            '<div class="terminal-capture-actions">' +
              '<button type="button" class="mini-toggle-btn' + (state.attachCapturedTerminal ? ' active' : '') + '" data-action="toggle-terminal-capture">' +
                (state.attachCapturedTerminal ? '✓ Đang đính kèm' : 'Đính kèm log') +
              '</button>' +
              '<button type="button" class="mini-toggle-btn" data-action="dismiss-terminal-capture" title="Bỏ qua log Terminal này">×</button>' +
            '</div>';
        }

        const strictEnabled = Boolean(state.strictMentorMode);
        strictMentorBtn.classList.toggle('business', strictEnabled);
        strictMentorBtn.textContent = strictEnabled ? 'Luyện tập: Bật' : 'Luyện tập: Tắt';
        strictMentorBtn.disabled = state.isLoading;

        const mCount = Number(state.mistakesCount || 0);
        mistakesBtn.textContent = mCount > 0 ? 'Điểm yếu (' + mCount + ')' : 'Điểm yếu';

        const dCap = state.debugCapture;
        captureDapBtn.classList.toggle('business', Boolean(dCap && state.attachDebugState));
        captureDapBtn.disabled = state.isLoading;
        if (!dCap) {
          debugCaptureBar.hidden = true;
          debugCaptureBar.innerHTML = '';
          return;
        }
        debugCaptureBar.hidden = false;
        const dapTitle = (dCap.filePath || '') + ':' + (dCap.line || '?') + (dCap.variablesPreview ? ' · ' + dCap.variablesPreview : '');
        debugCaptureBar.innerHTML =
          '<span class="terminal-capture-info" title="' + escapeHtml(dapTitle) + '">' +
            'DAP Breakpoint (dòng ' + escapeHtml(dCap.line || '?') + '): <strong>' + escapeHtml(dCap.variableCount) + ' biến cục bộ</strong>' +
          '</span>' +
          '<div class="terminal-capture-actions">' +
            '<button type="button" class="mini-toggle-btn' + (state.attachDebugState ? ' active' : '') + '" data-action="toggle-debug-capture">' +
              (state.attachDebugState ? '✓ Đang đính kèm' : 'Đính kèm biến') +
            '</button>' +
            '<button type="button" class="mini-toggle-btn" data-action="dismiss-debug-capture" title="Bỏ qua trạng thái Breakpoint này">×</button>' +
          '</div>';
      }

      function renderMistakesPanel() {
        docsPanel.hidden = !docsOpen;
        mistakesPanel.hidden = docsOpen || !mistakesOpen;
        historyPanel.hidden = docsOpen || mistakesOpen || !historyOpen;
        chatThread.hidden = docsOpen || mistakesOpen || historyOpen;
        docsBtn.classList.toggle('active-toggle', docsOpen);
        mistakesBtn.classList.toggle('active-toggle', !docsOpen && mistakesOpen);
        historyBtn.classList.toggle('active-toggle', !docsOpen && !mistakesOpen && historyOpen);

        if (!mistakesOpen) {
          return;
        }
        if (mistakesState.loading) {
          mistakesContent.innerHTML =
            '<div class="loading-indicator"><div class="loading-left"><span class="spinner"></span><span>Đang tải hồ sơ điểm yếu...</span></div></div>';
          return;
        }
        let html = '';
        if (mistakesState.error) {
          html += '<div class="msg error"><div class="msg-body">' + escapeHtml(mistakesState.error) + '</div></div>';
        }
        const items = Array.isArray(mistakesState.items) ? mistakesState.items : [];
        if (items.length === 0) {
          html +=
            '<div class="empty-state">Chưa ghi nhận điểm yếu lặp lại nào. Mỗi lượt hỏi-đáp thành công sẽ tự động cập nhật nhóm lỗi theo ngôn ngữ vào đây để AI nhắc khéo ở các phiên sau.</div>';
          mistakesContent.innerHTML = html;
          return;
        }
        for (const item of items) {
          const timeLabel = item.last_seen_at ? new Date(item.last_seen_at).toLocaleString() : '';
          html +=
            '<div class="mistake-item">' +
              '<div class="history-item-main">' +
                '<div class="history-item-title">' +
                  escapeHtml(item.error_category) + ' · ' + escapeHtml(item.language || 'plaintext') +
                '</div>' +
                '<div class="history-item-meta">' +
                  (item.last_error_type ? escapeHtml(item.last_error_type) + ' · ' : '') +
                  escapeHtml(timeLabel) +
                '</div>' +
              '</div>' +
              '<span class="mistake-badge">' + escapeHtml(item.count) + ' lần</span>' +
            '</div>';
        }
        mistakesContent.innerHTML = html;
      }

      function renderHistory() {
        docsPanel.hidden = !docsOpen;
        mistakesPanel.hidden = docsOpen || !mistakesOpen;
        historyPanel.hidden = docsOpen || mistakesOpen || !historyOpen;
        chatThread.hidden = docsOpen || mistakesOpen || historyOpen;
        docsBtn.classList.toggle('active-toggle', docsOpen);
        mistakesBtn.classList.toggle('active-toggle', !docsOpen && mistakesOpen);
        historyBtn.classList.toggle('active-toggle', !docsOpen && !mistakesOpen && historyOpen);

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
        if (!state.messages || state.messages.length === 0) {
          chatThread.innerHTML =
            '<div class="empty-state">' +
              '<h3>AI Coding Mentor</h3>' +
              '<div>Mở file mã nguồn (hoặc bôi đen đoạn code nghi ngờ lỗi), chọn chế độ bên dưới rồi đặt câu hỏi.</div>' +
              '<ul>' +
                '<li><strong>Mức 1 (Giải thích lỗi):</strong> Chỉ rõ vị trí lỗi ở đâu, loại lỗi gì (cú pháp / runtime / logic / nghiệp vụ) và giải thích chi tiết nguyên nhân</li>' +
                '<li><strong>Mức 2 (Giải pháp &amp; Sửa):</strong> Dựa trực tiếp trên kết quả Mức 1 (không chạy lại Mức 1) để đề xuất cách sửa &amp; Code Preview</li>' +
              '</ul>' +
            '</div>';
        } else {
          let html = '';
          for (let msgIdx = 0; msgIdx < state.messages.length; msgIdx++) {
            const msg = state.messages[msgIdx];
            const isLastMessage = msgIdx === state.messages.length - 1;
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
            } else if (msg.role === 'error') {
              const actions = [];
              if (msg.openDocsAction) {
                actions.push('<button type="button" class="escalate-btn" data-action="open-docs-panel">Tải / Chọn tài liệu RAG</button>');
              }
              if (msg.retryable) {
                actions.push('<button type="button" class="retry-btn" data-action="retry-last">Thử lại</button>');
              }
              const retryHtml = actions.length > 0
                ? '<div class="msg-actions">' + actions.join('') + '</div>'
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
                specialBlocks +=
                  '<div class="suggested-fix">' +
                    '<div class="suggested-fix-header">' +
                      '<span>Code Preview</span>' +
                      '<div class="suggested-fix-actions">' +
                        '<button type="button" class="copy-btn" data-copy-target="suggested">Sao chép</button>' +
                        '<button type="button" class="apply-btn" data-action="apply-fix" data-message-id="' + escapeHtml(msg.id) + '">Áp dụng sửa</button>' +
                      '</div>' +
                    '</div>' +
                    '<pre><code>' + escapeHtml(msg.suggestedCode) + '</code></pre>' +
                  '</div>';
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

              if (isLastMessage && !state.isLoading) {
                if (msg.level === 'BASIC_HINT') {
                  specialBlocks +=
                    '<div class="msg-actions">' +
                      '<button type="button" class="escalate-btn" data-action="escalate-level" data-target-level="DETAILED_EXPLANATION">Giải thích lỗi chi tiết →</button>' +
                    '</div>';
                } else if (msg.level === 'DETAILED_EXPLANATION') {
                  specialBlocks +=
                    '<div class="msg-actions">' +
                      '<button type="button" class="escalate-btn" data-action="escalate-level" data-target-level="SOLUTION">Xem giải pháp &amp; sửa code →</button>' +
                    '</div>';
                }
              }

              const usedDocs = Array.isArray(msg.usedUserDocs) ? msg.usedUserDocs : [];
              const modeTag = msg.analysisMode === 'BUSINESS_DOCS'
                ? '<span class="msg-level-tag">Business Docs</span>'
                : '';
              const categoryTag = msg.errorCategory && msg.errorCategory !== 'UNKNOWN'
                ? '<span class="msg-level-tag">' + escapeHtml(msg.errorCategory) + '</span>'
                : '';
              const docsBanner = usedDocs.length > 0
                ? '<div class="used-docs-banner">Đã đối chiếu tài liệu cá nhân: ' + escapeHtml(usedDocs.join(', ')) + '</div>'
                : '';
              const hypothesisFeedbackHtml = msg.hypothesisFeedback
                ? '<div class="hypothesis-feedback-box"><strong>Nhận xét giả thuyết (Learn-Review):</strong><div>' +
                    renderTextBlock(msg.hypothesisFeedback) +
                  '</div></div>'
                : '';
              let traceHtml = '';
              if (msg.agentTrace && typeof msg.agentTrace === 'object') {
                const nodes = Array.isArray(msg.agentTrace.nodes_executed) && msg.agentTrace.nodes_executed.length > 0
                  ? msg.agentTrace.nodes_executed.join(' → ')
                  : (msg.agentTrace.analyzer_mode || 'pipeline');
                const retries = Number(msg.agentTrace.retry_count || 0);
                traceHtml =
                  '<div class="agent-trace-note">LangGraph: ' +
                    escapeHtml(nodes) +
                    (retries > 0 ? ' (tự sửa guardrail ' + retries + ' lần)' : '') +
                  '</div>';
              }

              html +=
                '<article class="msg assistant">' +
                  '<div class="msg-header">' +
                    '<span class="msg-role">Mentor ' + modeTag + ' ' + categoryTag + '</span>' +
                    '<span class="msg-level-tag">' + escapeHtml(LEVEL_LABELS[msg.level] || msg.level) + '</span>' +
                  '</div>' +
                  docsBanner +
                  hypothesisFeedbackHtml +
                  '<div class="msg-body">' + renderMarkdown(msg.answer) + '</div>' +
                  specialBlocks +
                  traceHtml +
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
                '</div>' +
                '<button type="button" class="cancel-btn" data-action="cancel-request">Dừng</button>' +
              '</div>';
          }

          chatThread.innerHTML = html;
        }

        chatThread.scrollTop = chatThread.scrollHeight;
      }

      function renderControls() {
        for (const btn of levelButtons) {
          const isSelected = btn.getAttribute('data-level') === state.selectedLevel;
          btn.classList.toggle('active', isSelected);
          btn.disabled = state.isLoading;
        }
        levelCaption.textContent = LEVEL_DESCRIPTIONS[state.selectedLevel] || '';
        const showHypothesisGate = Boolean(state.strictMentorMode && state.selectedLevel === 'SOLUTION');
        hypothesisGate.hidden = !showHypothesisGate;
        if (!showHypothesisGate) {
          hypothesisWarn.hidden = true;
          pendingEscalationFromM1 = false;
        }
        if (hypothesisInput) {
          hypothesisInput.disabled = state.isLoading;
        }
        if (hypothesisSubmitBtn) {
          hypothesisSubmitBtn.disabled = state.isLoading;
        }
        sendBtn.disabled = state.isLoading;
        sendBtn.textContent = state.isLoading ? 'Đang gửi...' : 'Send';
        newSessionBtn.disabled = state.isLoading;
        renderComposerMeta();
      }

      function renderAll() {
        renderHealth();
        renderContext();
        renderDocsPanel();
        renderMistakesPanel();
        renderHistory();
        renderMessages();
        renderControls();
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
          const hasAssistantReply = Array.isArray(state.messages) && state.messages.some(function (m) {
            return m && m.role === 'assistant';
          });
          const guess = hypothesisInput ? hypothesisInput.value.trim() : '';
          if (state.strictMentorMode && state.selectedLevel === 'SOLUTION' && !guess) {
            hypothesisWarn.hidden = false;
            hypothesisGate.hidden = false;
            hypothesisInput.focus();
            return;
          }
          hypothesisWarn.hidden = true;

          if (!text) {
            if (state.selectedLevel === 'SOLUTION' && hasAssistantReply) {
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
              if (hypothesisInput) {
                hypothesisInput.value = '';
              }
              pendingEscalationFromM1 = false;
              state.messages.push({
                id: 'pending-escalate-' + Date.now(),
                role: 'user',
                text: guess ? 'Xem giải pháp & sửa code (Giả thuyết: ' + guess + ')' : 'Xem giải pháp & sửa code',
                level: 'SOLUTION',
                fileContext: previewCtx,
                errorCount: state.context ? state.context.error_count : 0,
                timestamp: new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })
              });
              state.isLoading = true;
              state.loadingPhase = 'Đang tạo giải pháp từ giải thích trước đó...';
              renderMessages();
              renderControls();
              vscode.postMessage({
                command: 'escalateLevel',
                targetLevel: 'SOLUTION',
                userHypothesis: guess || null
              });
            }
            return;
          }
          if (historyOpen || docsOpen || mistakesOpen) {
            historyOpen = false;
            docsOpen = false;
            mistakesOpen = false;
            renderHistory();
            renderDocsPanel();
            renderMistakesPanel();
          }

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
          if (hypothesisInput && state.selectedLevel === 'SOLUTION') {
            hypothesisInput.value = '';
          }
          pendingEscalationFromM1 = false;
          state.messages = Array.isArray(state.messages) ? state.messages : [];
          state.messages.push({
            id: 'pending-' + Date.now(),
            role: 'user',
            text: guess && state.selectedLevel === 'SOLUTION' ? text + ' (Giả thuyết: ' + guess + ')' : text,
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
            userHypothesis: state.selectedLevel === 'SOLUTION' ? (guess || null) : null
          });
        } catch (err) {
          showWebviewError(err && err.message ? err.message : String(err));
        }
      }

      statusBadge.addEventListener('click', function () {
        if (!state.health || state.health.mode !== 'mock') {
          statusText.textContent = 'Đang kiểm tra...';
        }
        vscode.postMessage({ command: 'checkHealth' });
      });

      if (switchBackendBtn) {
        switchBackendBtn.addEventListener('click', function () {
          statusText.textContent = 'Đang kết nối...';
          vscode.postMessage({ command: 'switchToBackend' });
        });
      }

      docsBtn.addEventListener('click', function () {
        docsOpen = !docsOpen;
        if (docsOpen) {
          historyOpen = false;
          mistakesOpen = false;
          vscode.postMessage({ command: 'listDocuments' });
        }
        renderDocsPanel();
      });

      mistakesBtn.addEventListener('click', function () {
        mistakesOpen = !mistakesOpen;
        if (mistakesOpen) {
          docsOpen = false;
          historyOpen = false;
          vscode.postMessage({ command: 'listMistakes' });
        }
        renderMistakesPanel();
      });

      mistakesRefreshBtn.addEventListener('click', function () {
        vscode.postMessage({ command: 'listMistakes' });
      });

      mistakesResetBtn.addEventListener('click', function () {
        vscode.postMessage({ command: 'resetMistakes' });
      });

      mistakesCloseBtn.addEventListener('click', function () {
        mistakesOpen = false;
        renderMistakesPanel();
      });

      captureDapBtn.addEventListener('click', function () {
        vscode.postMessage({ command: 'captureDebugState' });
      });

      strictMentorBtn.addEventListener('click', function () {
        state.strictMentorMode = !state.strictMentorMode;
        renderControls();
        vscode.postMessage({ command: 'toggleStrictMentor', enabled: state.strictMentorMode });
      });

      debugCaptureBar.addEventListener('click', function (e) {
        const target = e.target;
        if (!(target instanceof HTMLElement)) {
          return;
        }
        if (target.closest('[data-action="toggle-debug-capture"]')) {
          vscode.postMessage({ command: 'toggleAttachDebugState' });
          return;
        }
        if (target.closest('[data-action="dismiss-debug-capture"]')) {
          vscode.postMessage({ command: 'dismissDebugState' });
        }
      });

      function handleHypothesisSubmit(e) {
        if (e && typeof e.preventDefault === 'function') {
          e.preventDefault();
        }
        if (state.isLoading) {
          return;
        }
        const guess = hypothesisInput ? hypothesisInput.value.trim() : '';
        if (!guess) {
          hypothesisWarn.hidden = false;
          hypothesisInput.focus();
          return;
        }
        hypothesisWarn.hidden = true;
        if (pendingEscalationFromM1 || !messageInput.value.trim()) {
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
          hypothesisInput.value = '';
          pendingEscalationFromM1 = false;
          state.selectedLevel = 'SOLUTION';
          state.messages.push({
            id: 'pending-escalate-' + Date.now(),
            role: 'user',
            text: 'Xem giải pháp & sửa code (Giả thuyết: ' + guess + ')',
            level: 'SOLUTION',
            fileContext: previewCtx,
            errorCount: state.context ? state.context.error_count : 0,
            timestamp: new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })
          });
          state.isLoading = true;
          state.loadingPhase = 'Đang chấm giả thuyết & tạo giải pháp...';
          renderMessages();
          renderControls();
          vscode.postMessage({
            command: 'escalateLevel',
            targetLevel: 'SOLUTION',
            userHypothesis: guess
          });
          return;
        }
        submitQuestion(e);
      }

      hypothesisSubmitBtn.addEventListener('click', handleHypothesisSubmit);
      hypothesisInput.addEventListener('keydown', function (e) {
        if (e.key === 'Enter') {
          e.preventDefault();
          handleHypothesisSubmit(e);
        }
      });

      docsUploadBtn.addEventListener('click', function () {
        vscode.postMessage({ command: 'uploadDocument' });
      });

      docsRefreshBtn.addEventListener('click', function () {
        vscode.postMessage({ command: 'listDocuments' });
      });

      docsCloseBtn.addEventListener('click', function () {
        docsOpen = false;
        renderDocsPanel();
      });

      for (const mBtn of docsModeButtons) {
        mBtn.addEventListener('click', function () {
          const mode = mBtn.getAttribute('data-mode');
          if (mode) {
            state.analysisMode = mode;
            renderDocsPanel();
            renderControls();
            vscode.postMessage({ command: 'setAnalysisMode', analysisMode: mode });
          }
        });
      }

      docsContent.addEventListener('change', function (e) {
        const target = e.target;
        if (!(target instanceof HTMLInputElement)) {
          return;
        }
        if (target.getAttribute('data-action') === 'toggle-doc') {
          const docId = target.getAttribute('data-doc-id');
          if (docId) {
            vscode.postMessage({ command: 'toggleDocumentSelection', documentId: docId });
          }
        }
      });

      docsContent.addEventListener('click', function (e) {
        const target = e.target;
        if (!(target instanceof HTMLElement)) {
          return;
        }
        const delBtn = target.closest('[data-action="delete-doc"]');
        if (delBtn) {
          const docId = delBtn.getAttribute('data-doc-id');
          if (docId) {
            vscode.postMessage({ command: 'deleteDocument', documentId: docId });
          }
        }
      });

      modeSummaryBtn.addEventListener('click', function () {
        docsOpen = true;
        historyOpen = false;
        renderDocsPanel();
        vscode.postMessage({ command: 'listDocuments' });
      });

      terminalCaptureBar.addEventListener('click', function (e) {
        const target = e.target;
        if (!(target instanceof HTMLElement)) {
          return;
        }
        if (target.closest('[data-action="toggle-terminal-capture"]')) {
          vscode.postMessage({ command: 'toggleAttachCapturedTerminal' });
          return;
        }
        if (target.closest('[data-action="dismiss-terminal-capture"]')) {
          vscode.postMessage({ command: 'dismissCapturedTerminal' });
        }
      });

      historyBtn.addEventListener('click', function () {
        historyOpen = !historyOpen;
        if (historyOpen) {
          docsOpen = false;
          mistakesOpen = false;
          vscode.postMessage({ command: 'listSessions', limit: 20, offset: 0 });
        }
        renderHistory();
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
        docsOpen = false;
        mistakesOpen = false;
        pendingEscalationFromM1 = false;
        if (hypothesisInput) {
          hypothesisInput.value = '';
        }
        vscode.postMessage({ command: 'newSession' });
      });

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

        const openDocsBtn = target.closest('[data-action="open-docs-panel"]');
        if (openDocsBtn) {
          docsOpen = true;
          historyOpen = false;
          renderDocsPanel();
          vscode.postMessage({ command: 'listDocuments' });
          return;
        }

        const retryBtn = target.closest('[data-action="retry-last"]');
        if (retryBtn) {
          vscode.postMessage({ command: 'retryLast' });
          return;
        }

        const escalateBtn = target.closest('[data-action="escalate-level"]');
        if (escalateBtn) {
          if (state.isLoading) {
            return;
          }
          const targetLevel = escalateBtn.getAttribute('data-target-level');
          if (!targetLevel) {
            return;
          }
          const guess = hypothesisInput ? hypothesisInput.value.trim() : '';
          if (state.strictMentorMode && targetLevel === 'SOLUTION' && !guess) {
            pendingEscalationFromM1 = true;
            state.selectedLevel = 'SOLUTION';
            renderControls();
            hypothesisWarn.hidden = false;
            hypothesisGate.hidden = false;
            hypothesisInput.focus();
            return;
          }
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
          if (hypothesisInput && targetLevel === 'SOLUTION') {
            hypothesisInput.value = '';
          }
          pendingEscalationFromM1 = false;
          state.selectedLevel = targetLevel;
          state.messages = Array.isArray(state.messages) ? state.messages : [];
          state.messages.push({
            id: 'pending-escalate-' + Date.now(),
            role: 'user',
            text: targetLevel === 'SOLUTION'
              ? (guess ? 'Xem giải pháp & sửa code (Giả thuyết: ' + guess + ')' : 'Xem giải pháp & sửa code')
              : 'Giải thích lỗi chi tiết',
            level: targetLevel,
            fileContext: previewCtx,
            errorCount: state.context ? state.context.error_count : 0,
            timestamp: new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })
          });
          state.isLoading = true;
          state.loadingPhase = 'Đang nâng cấp cấp độ hướng dẫn...';
          renderMessages();
          renderControls();
          vscode.postMessage({
            command: 'escalateLevel',
            targetLevel: targetLevel,
            userHypothesis: targetLevel === 'SOLUTION' ? (guess || null) : null
          });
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
          } else if (msg.type === 'healthUpdate') {
            state.health = msg.health;
            renderHealth();
          } else if (msg.type === 'historyUpdate') {
            historyState = msg.history || { sessions: [], loading: false, error: null };
            renderHistory();
          } else if (msg.type === 'docsUpdate') {
            docsState = msg.docs || { documents: [], selectedIds: [], analysisMode: state.analysisMode, loading: false, error: null };
            if (Array.isArray(docsState.selectedIds)) {
              state.selectedDocumentIds = docsState.selectedIds;
            }
            if (docsState.analysisMode) {
              state.analysisMode = docsState.analysisMode;
            }
            if (Array.isArray(docsState.documents)) {
              state.readyDocsCount = docsState.documents.filter(function (d) { return d && d.status === 'SUCCESS'; }).length;
            }
            renderDocsPanel();
            renderControls();
          } else if (msg.type === 'terminalCaptureUpdate') {
            state.terminalCapture = msg.terminalCapture || null;
            state.attachCapturedTerminal = Boolean(msg.attachCapturedTerminal);
            renderControls();
          } else if (msg.type === 'debugCaptureUpdate') {
            state.debugCapture = msg.debugCapture || null;
            state.attachDebugState = Boolean(msg.attachDebugState);
            renderControls();
          } else if (msg.type === 'mistakesUpdate') {
            mistakesState = msg.mistakes || { items: [], totalRecorded: 0, loading: false, error: null };
            state.mistakesCount = Array.isArray(mistakesState.items) ? mistakesState.items.length : 0;
            renderMistakesPanel();
            renderControls();
          } else if (msg.type === 'closeHistory') {
            historyOpen = false;
            renderHistory();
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
