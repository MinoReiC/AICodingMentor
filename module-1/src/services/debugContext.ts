import * as vscode from 'vscode';
import {
  capDebugRuntimeState,
  CompactDebugRuntimeState,
  DapVariableInput,
  formatDapVariables,
} from './dapFormatter';
import { redactSecrets } from './sanitizer';

export type CapturedDebugState = CompactDebugRuntimeState;

export class DebugContextService implements vscode.Disposable {
  private readonly disposables: vscode.Disposable[] = [];
  private readonly onDidChangeStateEmitter = new vscode.EventEmitter<void>();
  public readonly onDidChangeState = this.onDidChangeStateEmitter.event;

  private latestState: CapturedDebugState | null = null;
  private lastThreadId: number | null = null;

  public register(): void {
    const trackerDisposable = vscode.debug.registerDebugAdapterTrackerFactory('*', {
      createDebugAdapterTracker: (session: vscode.DebugSession) => {
        return {
          onDidSendMessage: (message: unknown) => {
            if (!message || typeof message !== 'object') {
              return;
            }
            const msg = message as {
              type?: string;
              event?: string;
              body?: Record<string, unknown>;
            };
            if (msg.type !== 'event') {
              return;
            }
            if (msg.event === 'stopped') {
              const body = msg.body ?? {};
              const threadId =
                typeof body.threadId === 'number' ? body.threadId : 1;
              const reason =
                typeof body.reason === 'string' && body.reason.trim()
                  ? body.reason.trim()
                  : 'breakpoint';
              this.lastThreadId = threadId;
              void this.captureFromSession(session, threadId, reason);
            } else if (msg.event === 'continued' || msg.event === 'terminated') {
              this.clear();
            }
          },
          onWillStopSession: () => {
            this.clear();
          },
        };
      },
    });

    this.disposables.push(
      trackerDisposable,
      vscode.debug.onDidTerminateDebugSession(() => {
        this.clear();
      }),
      vscode.debug.onDidChangeActiveDebugSession((session) => {
        if (!session) {
          this.clear();
        }
      })
    );
  }

  public getLatestState(): CapturedDebugState | null {
    return this.latestState;
  }

  public clear(): void {
    if (this.latestState === null && this.lastThreadId === null) {
      return;
    }
    this.latestState = null;
    this.lastThreadId = null;
    this.onDidChangeStateEmitter.fire();
  }

  public async captureActiveSession(): Promise<CapturedDebugState | null> {
    const session = vscode.debug.activeDebugSession;
    if (!session) {
      return null;
    }

    let threadId = this.lastThreadId;
    if (threadId === null) {
      try {
        const threadsRes = (await session.customRequest('threads')) as {
          threads?: Array<{ id?: number }>;
        };
        const firstThread = Array.isArray(threadsRes?.threads)
          ? threadsRes.threads[0]
          : undefined;
        threadId = typeof firstThread?.id === 'number' ? firstThread.id : 1;
      } catch {
        threadId = 1;
      }
    }

    return this.captureFromSession(session, threadId, 'breakpoint');
  }

  private async captureFromSession(
    session: vscode.DebugSession,
    threadId: number,
    stoppedReason: string
  ): Promise<CapturedDebugState | null> {
    try {
      const stackRes = (await session.customRequest('stackTrace', {
        threadId,
        startFrame: 0,
        levels: 5,
      })) as {
        stackFrames?: Array<{
          id?: number;
          name?: string;
          line?: number;
          source?: { path?: string; name?: string };
        }>;
      };

      const frames = Array.isArray(stackRes?.stackFrames) ? stackRes.stackFrames : [];
      if (frames.length === 0 || typeof frames[0]?.id !== 'number') {
        return null;
      }

      const topFrame = frames[0];
      const topFrameId = topFrame.id as number;
      const scopesRes = (await session.customRequest('scopes', {
        frameId: topFrameId,
      })) as {
        scopes?: Array<{
          name?: string;
          variablesReference?: number;
          expensive?: boolean;
        }>;
      };

      const scopes = Array.isArray(scopesRes?.scopes) ? scopesRes.scopes : [];
      const localScope =
        scopes.find((s) => /local/i.test(String(s?.name ?? '')) && (s.variablesReference ?? 0) > 0) ??
        scopes.find((s) => !s?.expensive && (s.variablesReference ?? 0) > 0) ??
        scopes.find((s) => (s.variablesReference ?? 0) > 0);

      let variables: Record<string, string> = {};
      if (localScope && typeof localScope.variablesReference === 'number') {
        const varsRes = (await session.customRequest('variables', {
          variablesReference: localScope.variablesReference,
          count: 25,
        })) as { variables?: DapVariableInput[] };
        variables = formatDapVariables(varsRes?.variables ?? [], redactSecrets, 20);
      }

      const normalizeFramePath = (rawPath?: string, fallbackName?: string): string => {
        if (!rawPath) {
          return fallbackName || '(unknown)';
        }
        try {
          return vscode.workspace.asRelativePath(rawPath, false).replace(/\\/g, '/');
        } catch {
          return fallbackName || rawPath;
        }
      };

      const compact = capDebugRuntimeState({
        session_name: session.name,
        session_type: session.type,
        stopped_reason: stoppedReason,
        file_path: normalizeFramePath(topFrame.source?.path, topFrame.source?.name),
        line: typeof topFrame.line === 'number' ? topFrame.line : undefined,
        frame_name: topFrame.name,
        stack_frames: frames.slice(0, 5).map((frame) => ({
          name: String(frame.name ?? '<frame>').slice(0, 80),
          file: normalizeFramePath(frame.source?.path, frame.source?.name),
          line: typeof frame.line === 'number' ? frame.line : 0,
        })),
        variables,
        captured_at: new Date().toISOString(),
      });

      this.latestState = compact;
      this.onDidChangeStateEmitter.fire();
      return compact;
    } catch {
      return null;
    }
  }

  public dispose(): void {
    this.clear();
    for (const item of this.disposables) {
      item.dispose();
    }
    this.disposables.length = 0;
    this.onDidChangeStateEmitter.dispose();
  }
}
