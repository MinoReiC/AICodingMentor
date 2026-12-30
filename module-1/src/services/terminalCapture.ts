import * as vscode from 'vscode';
import { CapturedTerminalError } from '../types/contract';
import { sanitizeTerminalLog, splitMessageAndTerminalLog } from './sanitizer';

const MAX_RAW_BUFFER_CHARS = 16_000;

interface TerminalShellExecutionLike {
  commandLine?: { value?: string } | string;
  read?: () => AsyncIterable<string>;
}

/**
 * Listens to VS Code Shell Integration events (VS Code >= 1.93) to automatically
 * capture failed terminal command output, sanitize ANSI/secrets, and expose it
 * for one-click attachment in the Mentor Sidebar.
 */
export class TerminalCaptureService implements vscode.Disposable {
  private readonly disposables: vscode.Disposable[] = [];
  private readonly executionBuffers = new Map<object, string[]>();
  private readonly changeEmitter = new vscode.EventEmitter<CapturedTerminalError | null>();
  private latestError: CapturedTerminalError | null = null;

  public readonly onDidChange = this.changeEmitter.event;

  constructor(enableVsCodeListeners: boolean = true) {
    if (enableVsCodeListeners) {
      this.attachListeners();
    }
  }

  public getLatestError(): CapturedTerminalError | null {
    return this.latestError;
  }

  public clear(): void {
    this.latestError = null;
    this.changeEmitter.fire(null);
  }

  public recordExecutionResult(params: {
    commandLine: string;
    exitCode: number | undefined;
    terminalName: string;
    rawOutput: string;
  }): CapturedTerminalError | null {
    const commandLine = (params.commandLine || '').trim() || '(lệnh terminal)';
    const sanitized = sanitizeTerminalLog(params.rawOutput);
    const hasErrorExit =
      typeof params.exitCode === 'number' && params.exitCode !== 0;

    if (params.exitCode === 0) {
      if (this.latestError) {
        this.latestError = null;
        this.changeEmitter.fire(null);
      }
      return null;
    }

    const detectedTraceback =
      sanitized !== null &&
      splitMessageAndTerminalLog(sanitized).terminalLog !== null;

    if (!sanitized || (!hasErrorExit && !detectedTraceback)) {
      return this.latestError;
    }

    const captured: CapturedTerminalError = {
      commandLine: commandLine.slice(0, 120),
      exitCode: params.exitCode,
      terminalName: params.terminalName || 'Terminal',
      sanitizedLog: sanitized,
      lineCount: sanitized.split(/\r?\n/).length,
      capturedAt: new Date().toLocaleTimeString([], {
        hour: '2-digit',
        minute: '2-digit',
      }),
    };
    this.latestError = captured;
    this.changeEmitter.fire(captured);
    return captured;
  }

  public dispose(): void {
    this.executionBuffers.clear();
    this.changeEmitter.dispose();
    for (const item of this.disposables) {
      item.dispose();
    }
    this.disposables.length = 0;
  }

  private attachListeners(): void {
    const win = vscode.window as unknown as {
      onDidStartTerminalShellExecution?: (
        listener: (event: {
          execution: TerminalShellExecutionLike;
        }) => unknown
      ) => vscode.Disposable;
      onDidEndTerminalShellExecution?: (
        listener: (event: {
          terminal?: { name?: string };
          execution: TerminalShellExecutionLike;
          exitCode?: number;
        }) => unknown
      ) => vscode.Disposable;
    };

    if (typeof win.onDidStartTerminalShellExecution === 'function') {
      this.disposables.push(
        win.onDidStartTerminalShellExecution((event) => {
          const execution = event?.execution;
          if (!execution || typeof execution.read !== 'function') {
            return;
          }
          const chunks: string[] = [];
          this.executionBuffers.set(execution, chunks);
          void this.consumeExecutionStream(execution, chunks);
        })
      );
    }

    if (typeof win.onDidEndTerminalShellExecution === 'function') {
      this.disposables.push(
        win.onDidEndTerminalShellExecution(async (event) => {
          const execution = event?.execution;
          if (!execution) {
            return;
          }
          // Wait a microtask so any trailing stream chunk lands before finalizing.
          await new Promise((resolve) => setTimeout(resolve, 40));
          const buffered = this.executionBuffers.get(execution) ?? [];
          this.executionBuffers.delete(execution);

          const rawCommand =
            typeof execution.commandLine === 'string'
              ? execution.commandLine
              : execution.commandLine?.value ?? '';
          const rawOutput = buffered.join('');
          this.recordExecutionResult({
            commandLine: rawCommand,
            exitCode: event.exitCode,
            terminalName: event.terminal?.name ?? 'Terminal',
            rawOutput,
          });
        })
      );
    }
  }

  private async consumeExecutionStream(
    execution: TerminalShellExecutionLike,
    chunks: string[]
  ): Promise<void> {
    if (typeof execution.read !== 'function') {
      return;
    }
    let totalLen = 0;
    try {
      for await (const chunk of execution.read()) {
        if (!chunk) {
          continue;
        }
        chunks.push(chunk);
        totalLen += chunk.length;
        while (totalLen > MAX_RAW_BUFFER_CHARS && chunks.length > 1) {
          const removed = chunks.shift() ?? '';
          totalLen -= removed.length;
        }
      }
    } catch {
      // Ignore stream errors if terminal closed abruptly mid-command.
    }
  }
}
