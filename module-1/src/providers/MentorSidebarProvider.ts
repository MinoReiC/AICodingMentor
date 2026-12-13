import { randomBytes, randomUUID } from 'crypto';
import * as vscode from 'vscode';
import { ApiClientError, MAX_PAYLOAD_BYTES, MentorApiClient } from '../services/apiClient';
import { ContextCollector } from '../services/contextCollector';
import {
  AnalyzeDebugRequest,
  BackendHealthStatus,
  ContextPreview,
  FileContext,
  PedagogicalLevel,
  ReferenceItem,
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
  timestamp: string;
}

interface ErrorChatMessage {
  id: string;
  role: 'error';
  text: string;
  timestamp: string;
}

type ChatMessage = UserChatMessage | AssistantChatMessage | ErrorChatMessage;

type WebviewIncomingMessage =
  | { command?: 'ready'; type?: 'ready' }
  | {
      command?: 'sendMessage';
      type?: 'sendMessage';
      message: string;
      selectedLevel: PedagogicalLevel;
      terminalLog?: string | null;
    }
  | { command?: 'selectLevel'; type?: 'selectLevel'; selectedLevel: PedagogicalLevel }
  | { command?: 'newSession'; type?: 'newSession' }
  | { command?: 'checkHealth'; type?: 'checkHealth' }
  | { command?: 'copyText'; type?: 'copyText'; text: string };

/**
 * Manages the AI Coding Mentor Webview Sidebar, in-memory session state,
 * context preview synchronization, and communication with MentorApiClient.
 */
export class MentorSidebarProvider implements vscode.WebviewViewProvider {
  public static readonly viewType = 'aiCodingMentor.chatView';

  private view?: vscode.WebviewView;
  private sessionId: string | null = null;
  private messages: ChatMessage[] = [];
  private isLoading = false;
  private selectedLevel: PedagogicalLevel = 'BASIC_HINT';
  private healthStatus: BackendHealthStatus = { mode: 'mock', online: true };

  constructor(
    private readonly contextCollector: ContextCollector,
    private readonly apiClient: MentorApiClient
  ) {}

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
    this.sessionId = null;
    this.messages = [];
    this.isLoading = false;
    this.syncFullState();
    if (this.view) {
      void this.view.webview.postMessage({
        type: 'clearTerminalLog',
      });
    }
  }

  public refreshContextPreview(): void {
    if (!this.view) {
      return;
    }
    const preview: ContextPreview | null = this.contextCollector.getPreview();
    void this.view.webview.postMessage({
      type: 'contextUpdate',
      context: preview,
    });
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

  private async handleWebviewMessage(msg: WebviewIncomingMessage): Promise<void> {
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
              msg.terminalLog ?? null
            );
          }
          break;

        case 'selectLevel':
          if ('selectedLevel' in msg && msg.selectedLevel) {
            this.selectedLevel = msg.selectedLevel;
          }
          break;
      }
    } catch (error) {
      console.error('[AI Coding Mentor] Unhandled Webview message error:', error);
      this.isLoading = false;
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

  private async handleSendMessage(
    rawMessage: string,
    level: PedagogicalLevel,
    rawTerminalLog: string | null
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

    const normalizedTerminalLog =
      typeof rawTerminalLog === 'string' && rawTerminalLog.trim().length > 0
        ? rawTerminalLog.trim()
        : null;

    const collected = this.contextCollector.collect();
    let code = '';
    let language = this.inferLanguageFromTerminalLog(normalizedTerminalLog);
    let diagnostics: AnalyzeDebugRequest['diagnostics'] = [];
    let fileContext: FileContext = {
      relative_path: '(chưa mở file)',
      scope_mode: 'FULL_FILE',
      start_line: 1,
      end_line: 1,
    };

    if (collected.ok) {
      code = collected.data.code;
      language = collected.data.language;
      diagnostics = collected.data.diagnostics;
      fileContext = collected.data.file_context;
    } else if (!this.apiClient.isMockMode()) {
      void vscode.window.showWarningMessage(collected.message);
      this.messages.push({
        id: randomUUID(),
        role: 'error',
        text: collected.message,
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

    const payload: AnalyzeDebugRequest = {
      request_id: randomUUID(),
      session_id: this.sessionId,
      message: trimmed,
      code,
      language,
      selected_level: level,
      diagnostics,
      terminal_log: normalizedTerminalLog,
      file_context: fileContext,
      use_user_docs: true,
    };

    const payloadBytes = Buffer.byteLength(JSON.stringify(payload), 'utf8');
    if (payloadBytes > MAX_PAYLOAD_BYTES) {
      const warningText =
        `Cảnh báo kích thước gói tin (${payloadBytes.toLocaleString('en-US')} bytes vượt ngưỡng ${MAX_PAYLOAD_BYTES.toLocaleString('en-US')} bytes, sát giới hạn 100 KB của Backend). ` +
        `Đã dừng gửi: vui lòng bôi đen riêng đoạn code hoặc hàm đang bị lỗi trong Editor thay vì gửi toàn bộ file.`;
      void vscode.window.showWarningMessage(warningText);
      this.messages.push({
        id: randomUUID(),
        role: 'error',
        text: warningText,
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
      errorCount: diagnostics.length,
      timestamp: this.formatTime(),
    };
    this.messages.push(userMessage);
    this.isLoading = true;
    this.syncFullState();

    try {
      const response = await this.apiClient.analyzeDebug(payload);
      this.sessionId = response.session_id;

      const assistantMessage: AssistantChatMessage = {
        id: response.request_id || randomUUID(),
        role: 'assistant',
        level: response.level ?? level,
        answer: response.answer,
        suggestedCode:
          (response.level ?? level) === 'SOLUTION' ? response.suggested_code : null,
        references: Array.isArray(response.references) ? response.references : [],
        timestamp: this.formatTime(),
      };
      this.messages.push(assistantMessage);
      await this.refreshHealth();
    } catch (err) {
      const errorText =
        err instanceof ApiClientError
          ? err.message
          : err instanceof Error
            ? err.message
            : 'Đã xảy ra lỗi không xác định khi phân tích.';

      this.messages.push({
        id: randomUUID(),
        role: 'error',
        text: errorText,
        timestamp: this.formatTime(),
      });
      await this.refreshHealth();
    } finally {
      this.isLoading = false;
      this.syncFullState();
    }
  }

  private syncFullState(): void {
    if (!this.view) {
      return;
    }
    void this.view.webview.postMessage({
      type: 'stateSync',
      state: {
        sessionId: this.sessionId,
        messages: this.messages,
        isLoading: this.isLoading,
        selectedLevel: this.selectedLevel,
        health: this.healthStatus,
        context: this.contextCollector.getPreview(),
      },
    });
  }

  private formatTime(): string {
    return new Date().toLocaleTimeString([], {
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
      background-color: var(--vscode-badge-background);
      color: var(--vscode-badge-foreground);
    }

    .status-badge.mock {
      background-color: var(--vscode-badge-background);
      color: var(--vscode-badge-foreground);
    }

    .status-badge.online {
      background-color: rgba(46, 160, 67, 0.2);
      color: var(--vscode-testing-iconPassed, #3fb950);
      border-color: rgba(46, 160, 67, 0.45);
    }

    .status-badge.offline {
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
      padding: 3px 8px;
      font-size: 11px;
      cursor: pointer;
      white-space: nowrap;
    }

    .btn-secondary:hover {
      background-color: var(--vscode-button-secondaryHoverBackground, rgba(128, 128, 128, 0.35));
    }

    .btn-secondary:disabled {
      opacity: 0.5;
      cursor: not-allowed;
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

    /* 3. Chat Thread */
    .chat-thread {
      flex: 1;
      overflow-y: auto;
      padding: 10px;
      display: flex;
      flex-direction: column;
      gap: 12px;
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

    .msg-body p {
      margin: 0 0 6px 0;
    }

    .msg-body p:last-child {
      margin-bottom: 0;
    }

    .msg-body ul {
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

    .copy-btn {
      background: transparent;
      color: var(--vscode-textLink-foreground, var(--vscode-foreground));
      border: 1px solid var(--vscode-panel-border, rgba(128, 128, 128, 0.35));
      border-radius: 3px;
      padding: 1px 6px;
      font-size: 10.5px;
      cursor: pointer;
    }

    .copy-btn:hover {
      background-color: var(--vscode-toolbar-hoverBackground, rgba(128, 128, 128, 0.2));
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
      padding: 5px 8px;
      font-size: 11px;
      font-weight: 600;
      color: var(--vscode-testing-iconPassed, #3fb950);
      background-color: rgba(46, 160, 67, 0.12);
      border-bottom: 1px solid rgba(46, 160, 67, 0.3);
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
      margin-bottom: 4px;
      display: flex;
      gap: 6px;
      flex-wrap: wrap;
    }

    .ref-snippet {
      font-family: var(--vscode-editor-font-family, monospace);
      font-size: 11px;
      padding: 4px 6px;
      border-radius: 3px;
      background-color: var(--vscode-textCodeBlock-background, rgba(128, 128, 128, 0.14));
      white-space: pre-wrap;
    }

    /* Loading indicator */
    .loading-indicator {
      display: flex;
      align-items: center;
      gap: 8px;
      padding: 8px 10px;
      border-radius: var(--radius);
      border: 1px solid var(--vscode-panel-border, rgba(128, 128, 128, 0.25));
      background-color: var(--vscode-editor-background);
      font-size: 12px;
      color: var(--vscode-descriptionForeground);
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
      <button id="newSessionBtn" type="button" class="btn-secondary" title="Bắt đầu phiên debug mới (reset session_id)">
        New Session
      </button>
    </header>

    <section id="contextBar" class="context-bar" aria-live="polite"></section>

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
          <span id="terminalLogBadge" class="terminal-badge" hidden>Đã nhập</span>
        </summary>
        <textarea
          id="terminalLogInput"
          class="terminal-log-textarea"
          placeholder="Dán traceback hoặc thông báo lỗi từ Terminal tại đây (tùy chọn)..."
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
      const newSessionBtn = document.getElementById('newSessionBtn');
      const contextBar = document.getElementById('contextBar');
      const chatThread = document.getElementById('chatThread');
      const terminalLogDetails = document.getElementById('terminalLogDetails');
      const terminalLogInput = document.getElementById('terminalLogInput');
      const terminalLogBadge = document.getElementById('terminalLogBadge');
      const messageInput = document.getElementById('messageInput');
      const sendBtn = document.getElementById('sendBtn');
      const levelCaption = document.getElementById('levelCaption');
      const levelButtons = Array.from(document.querySelectorAll('.level-btn'));

      const LEVEL_LABELS = {
        BASIC_HINT: 'Level 1: Gợi ý cơ bản',
        DETAILED_EXPLANATION: 'Level 2: Giải thích chi tiết',
        SOLUTION: 'Level 3: Đề xuất giải pháp & Code'
      };

      const LEVEL_DESCRIPTIONS = {
        BASIC_HINT: 'Level 1: Gợi ý cơ bản (câu hỏi dẫn dắt tự debug)',
        DETAILED_EXPLANATION: 'Level 2: Giải thích chi tiết nguyên nhân kỹ thuật & tài liệu',
        SOLUTION: 'Level 3: Đề xuất giải pháp & Suggested Fix code'
      };

      let state = {
        sessionId: null,
        messages: [],
        isLoading: false,
        selectedLevel: 'BASIC_HINT',
        health: { mode: 'mock', online: true },
        context: null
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

        result = result.replace(/@@INLINE_CODE_(\\d+)@@/g, function (_, idx) {
          return inlineCodes[Number(idx)] || '';
        });
        return result;
      }

      function renderTextBlock(rawText) {
        const escaped = escapeHtml(rawText);
        const lines = escaped.split(/\\r?\\n/);
        let html = '';
        let inList = false;
        let paragraphLines = [];

        function flushParagraph() {
          if (paragraphLines.length > 0) {
            html += '<p>' + paragraphLines.map(renderInlineMarkdown).join('<br />') + '</p>';
            paragraphLines = [];
          }
        }

        function closeList() {
          if (inList) {
            html += '</ul>';
            inList = false;
          }
        }

        for (const line of lines) {
          const trimmed = line.trim();
          const listMatch = trimmed.match(/^[-*]\\s+(.*)$/);
          if (listMatch) {
            flushParagraph();
            if (!inList) {
              html += '<ul>';
              inList = true;
            }
            html += '<li>' + renderInlineMarkdown(listMatch[1]) + '</li>';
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
                '<button type="button" class="copy-btn" data-copy-target="code">Copy Code</button>' +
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
        const health = state.health || { mode: 'mock', online: true };
        statusBadge.classList.remove('mock', 'online', 'offline');

        if (health.mode === 'mock') {
          statusBadge.classList.add('mock');
          statusText.textContent = 'MOCK MODE';
          statusBadge.title = 'Đang chạy Mock Mode cục bộ (nhấn để làm mới)';
        } else if (health.online) {
          statusBadge.classList.add('online');
          statusText.textContent = 'BACKEND: ONLINE';
          statusBadge.title = 'Đã kết nối: ' + (health.backendUrl || '') + ' (nhấn để kiểm tra lại)';
        } else {
          statusBadge.classList.add('offline');
          statusText.textContent = 'BACKEND: OFFLINE';
          statusBadge.title =
            'Không kết nối được ' + (health.backendUrl || '') +
            (health.detail ? ' (' + health.detail + ')' : '') +
            ' — nhấn để thử lại';
        }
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
            '<span class="pill ' + errorClass + '">' + ctx.error_count + ' Error(s)</span>' +
          '</div>';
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
                '<li><strong>Level 3:</strong> Đề xuất cách sửa &amp; Suggested Fix</li>' +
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
            } else if (msg.role === 'error') {
              html +=
                '<article class="msg error">' +
                  '<div class="msg-header">' +
                    '<span class="msg-role">Lỗi</span>' +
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
                      '<span>Suggested Fix</span>' +
                      '<button type="button" class="copy-btn" data-copy-target="suggested">Copy</button>' +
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
                      '<div class="ref-snippet">' + escapeHtml(ref.snippet) + '</div>' +
                    '</div>';
                }
                specialBlocks +=
                  '<details class="references-box">' +
                    '<summary>Tài liệu tham chiếu (' + msg.references.length + ')</summary>' +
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
            html +=
              '<div class="loading-indicator">' +
                '<span class="spinner"></span>' +
                '<span>Đang phân tích...</span>' +
              '</div>';
          }

          chatThread.innerHTML = html;
        }

        chatThread.scrollTop = chatThread.scrollHeight;
      }

      function updateTerminalBadge() {
        const hasValue = terminalLogInput.value.trim().length > 0;
        terminalLogBadge.hidden = !hasValue;
      }

      function clearTerminalLog() {
        terminalLogInput.value = '';
        terminalLogDetails.open = false;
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
      }

      function renderAll() {
        renderHealth();
        renderContext();
        renderMessages();
        renderControls();
        updateTerminalBadge();
      }

      function showWebviewError(errText) {
        state.isLoading = false;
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
          const rawLog = terminalLogInput.value;
          const terminalLog = rawLog.trim().length > 0 ? rawLog.trim() : null;
          const previewCtx = state.context
            ? {
                relative_path: state.context.relative_path,
                scope_mode: state.context.scope_mode,
                start_line: state.context.start_line,
                end_line: state.context.end_line
              }
            : {
                relative_path: '(chưa mở file)',
                scope_mode: 'FULL_FILE',
                start_line: 1,
                end_line: 1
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
          renderMessages();
          renderControls();

          vscode.postMessage({
            command: 'sendMessage',
            message: text,
            selectedLevel: state.selectedLevel,
            terminalLog: terminalLog
          });
        } catch (err) {
          showWebviewError(err && err.message ? err.message : String(err));
        }
      }

      statusBadge.addEventListener('click', function () {
        vscode.postMessage({ command: 'checkHealth' });
      });

      newSessionBtn.addEventListener('click', function () {
        clearTerminalLog();
        vscode.postMessage({ command: 'newSession' });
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
        btn.textContent = 'Copied!';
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
          } else if (msg.type === 'clearTerminalLog') {
            clearTerminalLog();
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
