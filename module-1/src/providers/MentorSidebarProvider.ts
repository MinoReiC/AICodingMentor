import { randomBytes, randomUUID } from 'crypto';
import * as vscode from 'vscode';
import {
  isApiClientError,
  MAX_PAYLOAD_BYTES,
  MentorApiClient,
} from '../services/apiClient';
import { ContextCollector } from '../services/contextCollector';
import { SuggestedCodeContentProvider } from '../services/diffProvider';
import { sanitizeTerminalLog, splitMessageAndTerminalLog } from '../services/sanitizer';
import {
  AnalyzeDebugRequest,
  BackendHealthStatus,
  ContextPreview,
  FileContext,
  PedagogicalLevel,
  ReferenceItem,
  SessionSummary,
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
  fileContext?: FileContext | null;
  timestamp: string;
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
    }
  | { command?: 'retryLast'; type?: 'retryLast' }
  | {
      command?: 'escalateLevel';
      type?: 'escalateLevel';
      targetLevel: PedagogicalLevel;
      terminalLog?: string | null;
      includeTerminal?: boolean;
    }
  | { command?: 'cancelRequest'; type?: 'cancelRequest' }
  | { command?: 'selectLevel'; type?: 'selectLevel'; selectedLevel: PedagogicalLevel }
  | { command?: 'setIncludeTerminal'; type?: 'setIncludeTerminal'; includeTerminal: boolean }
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
  private lastFailedRequest: PendingRetryPayload | null = null;
  private lastContextSnapshot: ContextSnapshot | null = null;
  private readonly selectionRanges = new Map<string, vscode.Range>();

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
    }),
    private readonly onRequestSwitchToBackend?: () => Promise<void>
  ) {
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
          this.syncFullState();
          await this.refreshHealth();
          break;

        case 'newSession':
          await this.resetSession();
          break;

        case 'checkHealth':
          if (this.apiClient.isMockMode()) {
            const choice = await vscode.window.showInformationMessage(
              'Đang chạy Mock Mode (giả lập, không gọi Backend). Bạn có muốn tắt Mock Mode để kết nối Backend thật?',
              'Kết nối Backend thật',
              'Mở Settings'
            );
            if (choice === 'Kết nối Backend thật' && this.onRequestSwitchToBackend) {
              await this.onRequestSwitchToBackend();
            } else if (choice === 'Mở Settings') {
              void vscode.commands.executeCommand(
                'workbench.action.openSettings',
                'aiCodingMentor.useMockMode'
              );
            }
          }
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
              msg.includeTerminal ?? this.includeTerminal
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
              retryPayload.includeTerminal
            );
          }
          break;

        case 'escalateLevel':
          if ('targetLevel' in msg && msg.targetLevel && !this.isLoading) {
            await this.handleEscalateLevel(
              msg.targetLevel,
              msg.terminalLog ?? null,
              msg.includeTerminal ?? this.includeTerminal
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
    rawTerminalLog: string | null = null,
    includeTerminal: boolean = true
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

    const extracted =
      rawTerminalLog && rawTerminalLog.trim().length > 0
        ? {
            message: trimmed,
            terminalLog: includeTerminal ? sanitizeTerminalLog(rawTerminalLog) : null,
          }
        : splitMessageAndTerminalLog(trimmed);
    const effectiveApiMessage = extracted.message || trimmed;
    const sanitizedTerminalLog = extracted.terminalLog;
    const effectiveRawLog = rawTerminalLog ?? sanitizedTerminalLog;
    this.includeTerminal = Boolean(sanitizedTerminalLog);

    this.isLoading = true;
    this.loadingPhase = 'Đang thu thập ngữ cảnh...';
    this.syncFullState();

    const { autoCollectDiagnostics } = this.getRuntimeSettings();
    const collected = this.contextCollector.collect({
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

    this.lastContextSnapshot = {
      userMessage: effectiveApiMessage,
      code,
      language,
      diagnostics,
      fileContext,
      selectionRange: capturedSelectionRange,
      rawTerminalLog: effectiveRawLog,
      includeTerminal: Boolean(sanitizedTerminalLog),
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
      restoreTextOnOverflow: trimmed,
    });
  }

  private async handleEscalateLevel(
    targetLevel: PedagogicalLevel,
    rawTerminalLog: string | null,
    includeTerminal: boolean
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
    const collected = this.contextCollector.collect({
      autoCollectDiagnostics,
    });
    const snapshot = this.lastContextSnapshot;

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

    const lastUserMessage = [...this.messages]
      .reverse()
      .find((m): m is UserChatMessage => m.role === 'user');
    const baseQuestion = (
      snapshot?.userMessage ||
      lastUserMessage?.text ||
      'Phân tích lỗi trong đoạn mã hiện tại.'
    ).trim();

    const effectiveRawLog =
      rawTerminalLog && rawTerminalLog.trim().length > 0
        ? rawTerminalLog
        : (snapshot?.rawTerminalLog ?? null);
    const sanitizedTerminalLog = this.includeTerminal
      ? sanitizeTerminalLog(effectiveRawLog)
      : null;

    const displayMessage =
      targetLevel === 'SOLUTION'
        ? 'Xem giải pháp (Level 3)'
        : 'Giải thích sâu hơn (Level 2)';
    const prefix =
      targetLevel === 'SOLUTION'
        ? 'Tiếp tục từ gợi ý và giải thích trước đó, hãy đưa ra hướng sửa và mã nguồn đề xuất tối thiểu cho vấn đề: '
        : 'Tiếp tục từ gợi ý trước đó, hãy giải thích chi tiết nguyên nhân và cách tự kiểm tra cho vấn đề: ';
    const apiMessage = `${prefix}${baseQuestion}`.slice(0, 4000);

    this.lastContextSnapshot = {
      userMessage: baseQuestion,
      code,
      language,
      diagnostics,
      fileContext,
      selectionRange: capturedSelectionRange,
      rawTerminalLog: effectiveRawLog,
      includeTerminal: this.includeTerminal,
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
        fileContext,
        timestamp: this.formatTime(),
      };
      this.messages.push(assistantMessage);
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
      const historyBtn = document.getElementById('historyBtn');
      const newSessionBtn = document.getElementById('newSessionBtn');
      const contextBar = document.getElementById('contextBar');
      const historyPanel = document.getElementById('historyPanel');
      const historyContent = document.getElementById('historyContent');
      const historyRefreshBtn = document.getElementById('historyRefreshBtn');
      const historyCloseBtn = document.getElementById('historyCloseBtn');
      const chatThread = document.getElementById('chatThread');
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
        health: { mode: 'mock', status: 'mock', online: true },
        context: null
      };

      let historyOpen = false;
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
          statusBadge.title = 'Đang chạy Mock Mode cục bộ (nhấn để chuyển sang Backend thật hoặc làm mới)';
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
                      '<button type="button" class="escalate-btn" data-action="escalate-level" data-target-level="DETAILED_EXPLANATION">Giải thích sâu hơn (Level 2) →</button>' +
                    '</div>';
                } else if (msg.level === 'DETAILED_EXPLANATION') {
                  specialBlocks +=
                    '<div class="msg-actions">' +
                      '<button type="button" class="escalate-btn" data-action="escalate-level" data-target-level="SOLUTION">Xem giải pháp (Level 3) →</button>' +
                    '</div>';
                }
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
        sendBtn.disabled = state.isLoading;
        sendBtn.textContent = state.isLoading ? 'Đang gửi...' : 'Send';
        newSessionBtn.disabled = state.isLoading;
      }

      function renderAll() {
        renderHealth();
        renderContext();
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
          if (!text) {
            return;
          }
          if (historyOpen) {
            historyOpen = false;
            renderHistory();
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
            selectedLevel: state.selectedLevel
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
          state.selectedLevel = targetLevel;
          state.messages = Array.isArray(state.messages) ? state.messages : [];
          state.messages.push({
            id: 'pending-escalate-' + Date.now(),
            role: 'user',
            text: targetLevel === 'SOLUTION' ? 'Xem giải pháp (Level 3)' : 'Giải thích sâu hơn (Level 2)',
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
            targetLevel: targetLevel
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
