import * as vscode from 'vscode';
import {
  MentorSidebarProvider,
  SidebarRuntimeSettings,
} from './providers/MentorSidebarProvider';
import {
  DEFAULT_ANALYZE_TIMEOUT_MS,
  DEFAULT_MAX_CODE_LINES,
  MentorApiClient,
  MentorClientConfig,
} from './services/apiClient';
import { ClientIdentityService } from './services/clientIdentity';
import { ContextCollector } from './services/contextCollector';
import { DebugContextService } from './services/debugContext';
import { DIFF_SCHEME, SuggestedCodeContentProvider } from './services/diffProvider';
import { MockMentorService } from './services/mockMentorService';
import { TerminalCaptureService } from './services/terminalCapture';

function readExtensionConfig(clientId?: string): MentorClientConfig {
  const config = vscode.workspace.getConfiguration('aiCodingMentor');
  return {
    useMockMode: config.get<boolean>('useMockMode', false),
    backendBaseUrl: config.get<string>('backendBaseUrl', 'http://localhost:8000'),
    requestTimeoutMs: config.get<number>(
      'requestTimeoutMs',
      DEFAULT_ANALYZE_TIMEOUT_MS
    ),
    maxCodeLines: config.get<number>('maxCodeLines', DEFAULT_MAX_CODE_LINES),
    includeTerminalByDefault: config.get<boolean>(
      'includeTerminalByDefault',
      false
    ),
    autoCollectDiagnostics: config.get<boolean>(
      'autoCollectDiagnostics',
      true
    ),
    clientId,
  };
}

function readSidebarRuntimeSettings(): SidebarRuntimeSettings {
  const config = vscode.workspace.getConfiguration('aiCodingMentor');
  return {
    includeTerminalByDefault: config.get<boolean>(
      'includeTerminalByDefault',
      false
    ),
    autoCollectDiagnostics: config.get<boolean>(
      'autoCollectDiagnostics',
      true
    ),
  };
}

export async function activate(context: vscode.ExtensionContext): Promise<void> {
  const clientIdentity = new ClientIdentityService(context.globalState);
  await clientIdentity.ensureInitialized();
  console.info('[AI Coding Mentor] Extension activated cleanly.');

  const contextCollector = new ContextCollector();
  const mockService = new MockMentorService();
  const apiClient = new MentorApiClient(
    () => readExtensionConfig(clientIdentity.getClientId()),
    mockService,
    () => clientIdentity.getClientId()
  );
  const diffProvider = new SuggestedCodeContentProvider();
  const terminalCapture = new TerminalCaptureService(true);
  const debugContext = new DebugContextService();
  debugContext.register();
  const setUseMockMode = async (enabled: boolean): Promise<void> => {
    const cfg = vscode.workspace.getConfiguration('aiCodingMentor');
    const inspected = cfg.inspect<boolean>('useMockMode');
    try {
      await cfg.update('useMockMode', enabled, vscode.ConfigurationTarget.Global);
    } catch {
      // Ignore if global settings are read-only in this environment.
    }
    if (vscode.workspace.workspaceFolders && vscode.workspace.workspaceFolders.length > 0) {
      if (inspected?.workspaceValue !== undefined) {
        try {
          await cfg.update('useMockMode', enabled, vscode.ConfigurationTarget.Workspace);
        } catch {
          // Ignore if workspace configuration is read-only.
        }
      }
      for (const folder of vscode.workspace.workspaceFolders) {
        const folderCfg = vscode.workspace.getConfiguration('aiCodingMentor', folder.uri);
        const folderInspected = folderCfg.inspect<boolean>('useMockMode');
        if (folderInspected?.workspaceFolderValue !== undefined || folderInspected?.workspaceValue !== undefined) {
          try {
            await folderCfg.update(
              'useMockMode',
              enabled,
              vscode.ConfigurationTarget.WorkspaceFolder
            );
          } catch {
            // Ignore if folder .vscode/settings.json is read-only or unavailable.
          }
        }
      }
    }
  };

  const setBackendBaseUrl = async (nextUrl: string): Promise<void> => {
    const normalized = nextUrl.trim().replace(/\/+$/, '');
    if (!normalized) {
      return;
    }
    const cfg = vscode.workspace.getConfiguration('aiCodingMentor');
    const inspected = cfg.inspect<string>('backendBaseUrl');
    try {
      await cfg.update('backendBaseUrl', normalized, vscode.ConfigurationTarget.Global);
    } catch {
      // Ignore if global settings are read-only in this environment.
    }
    if (vscode.workspace.workspaceFolders && vscode.workspace.workspaceFolders.length > 0) {
      if (inspected?.workspaceValue !== undefined) {
        try {
          await cfg.update('backendBaseUrl', normalized, vscode.ConfigurationTarget.Workspace);
        } catch {
          // Ignore if workspace configuration is read-only.
        }
      }
      for (const folder of vscode.workspace.workspaceFolders) {
        const folderCfg = vscode.workspace.getConfiguration('aiCodingMentor', folder.uri);
        const folderInspected = folderCfg.inspect<string>('backendBaseUrl');
        if (
          folderInspected?.workspaceFolderValue !== undefined ||
          folderInspected?.workspaceValue !== undefined
        ) {
          try {
            await folderCfg.update(
              'backendBaseUrl',
              normalized,
              vscode.ConfigurationTarget.WorkspaceFolder
            );
          } catch {
            // Ignore if folder .vscode/settings.json is read-only or unavailable.
          }
        }
      }
    }
  };

  const sidebarProvider = new MentorSidebarProvider(
    contextCollector,
    apiClient,
    diffProvider,
    readSidebarRuntimeSettings,
    async () => {
      await setUseMockMode(false);
    },
    terminalCapture,
    setBackendBaseUrl,
    debugContext
  );
  void sidebarProvider.refreshHealth();

  context.subscriptions.push(
    diffProvider,
    terminalCapture,
    terminalCapture.onDidChange(() => {
      sidebarProvider.refreshTerminalCapture();
    }),
    debugContext,
    debugContext.onDidChangeState(() => {
      sidebarProvider.refreshDebugContext();
    }),
    vscode.workspace.registerTextDocumentContentProvider(
      DIFF_SCHEME,
      diffProvider
    ),
    vscode.window.registerWebviewViewProvider(
      MentorSidebarProvider.viewType,
      sidebarProvider,
      {
        webviewOptions: {
          retainContextWhenHidden: true,
        },
      }
    ),
    vscode.commands.registerCommand('aiCodingMentor.newSession', () => {
      void sidebarProvider.resetSession();
    }),
    vscode.commands.registerCommand('aiCodingMentor.askMentor', async () => {
      await vscode.commands.executeCommand('aiCodingMentor.chatView.focus');
      sidebarProvider.openFromEditorContext();
    }),
    vscode.commands.registerCommand('aiCodingMentor.showClientId', async () => {
      const currentId = clientIdentity.getClientId();
      const choice = await vscode.window.showInformationMessage(
        `AI Coding Mentor Client ID (X-Client-Id): ${currentId}`,
        'Sao chép Client ID',
        'Đặt lại Client ID'
      );
      if (choice === 'Sao chép Client ID') {
        await vscode.env.clipboard.writeText(currentId);
        void vscode.window.showInformationMessage(
          'Đã sao chép Client ID vào clipboard.'
        );
      } else if (choice === 'Đặt lại Client ID') {
        await vscode.commands.executeCommand('aiCodingMentor.resetClientId');
      }
    }),
    vscode.commands.registerCommand('aiCodingMentor.resetClientId', async () => {
      const currentId = clientIdentity.getClientId();
      const action = await vscode.window.showWarningMessage(
        `Đổi Client ID (hiện tại: ${currentId}) sẽ làm mất quyền truy cập lịch sử phiên cũ trên Backend. Bạn có chắc muốn tiếp tục?`,
        { modal: true },
        'Sinh UUID mới',
        'Nhập ID thủ công'
      );

      if (action === 'Sinh UUID mới') {
        const nextId = await clientIdentity.setClientId();
        await sidebarProvider.resetSession();
        void vscode.window.showInformationMessage(
          `Đã tạo Client ID mới: ${nextId}`
        );
      } else if (action === 'Nhập ID thủ công') {
        const entered = await vscode.window.showInputBox({
          title: 'Nhập Client ID mới (X-Client-Id)',
          value: currentId,
          prompt:
            'Nhập UUID hoặc mã định danh Client ID để khôi phục/chuyển đổi danh tính.',
          validateInput: (val) =>
            val.trim().length === 0 ? 'Client ID không được để trống.' : null,
        });
        if (entered && entered.trim().length > 0) {
          const nextId = await clientIdentity.setClientId(entered.trim());
          await sidebarProvider.resetSession();
          void vscode.window.showInformationMessage(
            `Đã cập nhật Client ID: ${nextId}`
          );
        }
      }
    }),
    vscode.commands.registerCommand('aiCodingMentor.toggleMockMode', async () => {
      const cfg = vscode.workspace.getConfiguration('aiCodingMentor');
      const nextMockMode = !cfg.get<boolean>('useMockMode', false);
      await setUseMockMode(nextMockMode);
      sidebarProvider.syncConfigurationChanges();
      await sidebarProvider.refreshHealth();
      void vscode.window.showInformationMessage(
        nextMockMode
          ? 'AI Coding Mentor đã chuyển sang Mock Mode (giả lập cục bộ).'
          : 'AI Coding Mentor đã tắt Mock Mode và chuyển sang kết nối Backend thật.'
      );
    }),
    vscode.window.onDidChangeActiveTextEditor(() => {
      sidebarProvider.refreshContextPreview();
    }),
    vscode.window.onDidChangeTextEditorSelection(() => {
      sidebarProvider.refreshContextPreview();
    }),
    vscode.workspace.onDidChangeTextDocument((event) => {
      if (event.document === vscode.window.activeTextEditor?.document) {
        sidebarProvider.refreshContextPreview();
      }
    }),
    vscode.languages.onDidChangeDiagnostics(() => {
      sidebarProvider.refreshContextPreview();
    }),
    vscode.workspace.onDidChangeConfiguration((event) => {
      if (event.affectsConfiguration('aiCodingMentor')) {
        sidebarProvider.syncConfigurationChanges();
      }
    })
  );
}

export function deactivate(): void {
  // No persistent background resources to clean up.
}
