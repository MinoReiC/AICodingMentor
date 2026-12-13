import * as vscode from 'vscode';
import { MentorSidebarProvider } from './providers/MentorSidebarProvider';
import { MentorApiClient, MentorClientConfig } from './services/apiClient';
import { ContextCollector } from './services/contextCollector';

function readExtensionConfig(): MentorClientConfig {
  const config = vscode.workspace.getConfiguration('aiCodingMentor');
  return {
    useMockMode: config.get<boolean>('useMockMode', true),
    backendBaseUrl: config.get<string>('backendBaseUrl', 'http://localhost:8000'),
  };
}

export function activate(context: vscode.ExtensionContext): void {
  const contextCollector = new ContextCollector();
  const apiClient = new MentorApiClient(readExtensionConfig);
  const sidebarProvider = new MentorSidebarProvider(contextCollector, apiClient);

  context.subscriptions.push(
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
        void sidebarProvider.refreshHealth();
      }
    })
  );
}

export function deactivate(): void {
  // No persistent background resources to clean up.
}
