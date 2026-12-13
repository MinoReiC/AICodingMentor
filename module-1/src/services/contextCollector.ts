import * as vscode from 'vscode';
import {
  ContextPreview,
  DiagnosticItem,
  FileContext,
  ScopeMode,
} from '../types/contract';

export interface CollectedCodeContext {
  code: string;
  language: string;
  diagnostics: DiagnosticItem[];
  file_context: FileContext;
}

export type CollectContextResult =
  | { ok: true; data: CollectedCodeContext }
  | { ok: false; reason: 'NO_ACTIVE_EDITOR'; message: string };

/**
 * Collects active editor code (selection or full file) and Error-level IDE diagnostics.
 * Never collects workspace-wide files or terminal logs.
 */
export class ContextCollector {
  public collect(): CollectContextResult {
    const editor = vscode.window.activeTextEditor;
    if (!editor) {
      return {
        ok: false,
        reason: 'NO_ACTIVE_EDITOR',
        message: 'Vui lòng mở một file mã nguồn trong Editor trước khi gửi câu hỏi.',
      };
    }

    const document = editor.document;
    const relativePath = vscode.workspace.asRelativePath(document.uri);
    const { code, scopeMode, startLine, endLine } = this.extractCodeScope(editor);
    const diagnostics = this.collectErrorDiagnostics(document.uri, relativePath);

    return {
      ok: true,
      data: {
        code,
        language: document.languageId,
        diagnostics,
        file_context: {
          relative_path: relativePath,
          scope_mode: scopeMode,
          start_line: startLine,
          end_line: endLine,
        },
      },
    };
  }

  public getPreview(): ContextPreview | null {
    const editor = vscode.window.activeTextEditor;
    if (!editor) {
      return null;
    }

    const document = editor.document;
    const relativePath = vscode.workspace.asRelativePath(document.uri);
    const { scopeMode, startLine, endLine } = this.extractCodeScope(editor);
    const errorCount = vscode.languages
      .getDiagnostics(document.uri)
      .filter((d) => d.severity === vscode.DiagnosticSeverity.Error).length;

    return {
      relative_path: relativePath,
      scope_mode: scopeMode,
      start_line: startLine,
      end_line: endLine,
      language: document.languageId,
      error_count: errorCount,
    };
  }

  private extractCodeScope(editor: vscode.TextEditor): {
    code: string;
    scopeMode: ScopeMode;
    startLine: number;
    endLine: number;
  } {
    const document = editor.document;
    const selection = editor.selection;

    if (!selection.isEmpty) {
      return {
        code: document.getText(selection),
        scopeMode: 'SELECTION',
        startLine: selection.start.line + 1,
        endLine: selection.end.line + 1,
      };
    }

    return {
      code: document.getText(),
      scopeMode: 'FULL_FILE',
      startLine: 1,
      endLine: document.lineCount,
    };
  }

  private collectErrorDiagnostics(
    uri: vscode.Uri,
    relativePath: string
  ): DiagnosticItem[] {
    return vscode.languages
      .getDiagnostics(uri)
      .filter((diag) => diag.severity === vscode.DiagnosticSeverity.Error)
      .map((diag) => ({
        message: diag.message,
        severity: 'Error' as const,
        file: relativePath,
        start_line: diag.range.start.line + 1,
        start_column: diag.range.start.character + 1,
        end_line: diag.range.end.line + 1,
        end_column: diag.range.end.character + 1,
        source: diag.source ?? 'IDE',
      }));
  }
}
