import * as vscode from 'vscode';

export const DIFF_SCHEME = 'ai-coding-mentor-diff';

/**
 * Provides read-only virtual document contents for vscode.diff previews
 * without creating temporary files inside the user's workspace.
 */
export class SuggestedCodeContentProvider
  implements vscode.TextDocumentContentProvider
{
  private readonly contents = new Map<string, string>();
  private readonly onDidChangeEmitter = new vscode.EventEmitter<vscode.Uri>();

  public readonly onDidChange = this.onDidChangeEmitter.event;

  public registerSuggestedContent(key: string, relativePath: string, code: string): vscode.Uri {
    const safePath = relativePath.replace(/^\/+/, '') || 'suggested-fix.txt';
    const uri = vscode.Uri.from({
      scheme: DIFF_SCHEME,
      path: `/${safePath}`,
      query: `id=${encodeURIComponent(key)}`,
    });
    this.contents.set(uri.toString(), code);
    this.onDidChangeEmitter.fire(uri);
    return uri;
  }

  public provideTextDocumentContent(uri: vscode.Uri): string {
    return this.contents.get(uri.toString()) ?? '';
  }

  public dispose(): void {
    this.contents.clear();
    this.onDidChangeEmitter.dispose();
  }
}
