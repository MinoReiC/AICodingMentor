import * as path from 'path';
import * as vscode from 'vscode';
import {
  ContextPreview,
  DiagnosticItem,
  DiagnosticSeverityLabel,
  FileContext,
  ScopeMode,
} from '../types/contract';

export interface CollectedCodeContext {
  code: string;
  language: string;
  diagnostics: DiagnosticItem[];
  file_context: FileContext;
  selectionRange: vscode.Range | null;
}

export type CollectContextResult =
  | { ok: true; data: CollectedCodeContext }
  | { ok: false; reason: 'NO_ACTIVE_EDITOR'; message: string };

export interface CollectOptions {
  autoCollectDiagnostics?: boolean;
}

/**
 * Collects active editor code (SELECTION or ACTIVE_FILE), document version,
 * and 1-indexed IDE diagnostics. Never collects workspace-wide files.
 */
export class ContextCollector {
  public collect(options: CollectOptions = {}): CollectContextResult {
    const editor = vscode.window.activeTextEditor;
    if (!editor) {
      return {
        ok: false,
        reason: 'NO_ACTIVE_EDITOR',
        message: 'Vui lòng mở một file mã nguồn trong Editor trước khi gửi câu hỏi.',
      };
    }

    const document = editor.document;
    const relativePath = this.normalizeRelativePath(
      vscode.workspace.asRelativePath(document.uri, false),
      document.uri
    );
    const { code, scopeMode, startLine, endLine, selectionRange } =
      this.extractCodeScope(editor);
    const collectDiags = options.autoCollectDiagnostics !== false;
    const diagnostics = collectDiags
      ? this.collectDiagnostics(document.uri, relativePath)
      : [];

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
          document_version: document.version,
        },
        selectionRange,
      },
    };
  }

  public getPreview(options: CollectOptions = {}): ContextPreview | null {
    const editor = vscode.window.activeTextEditor;
    if (!editor) {
      return null;
    }

    const document = editor.document;
    const relativePath = this.normalizeRelativePath(
      vscode.workspace.asRelativePath(document.uri, false),
      document.uri
    );
    const { code, scopeMode, startLine, endLine } = this.extractCodeScope(editor);
    const collectDiags = options.autoCollectDiagnostics !== false;
    const errorCount = collectDiags
      ? vscode.languages
          .getDiagnostics(document.uri)
          .filter((d) => d.severity === vscode.DiagnosticSeverity.Error).length
      : 0;

    return {
      relative_path: relativePath,
      scope_mode: scopeMode,
      start_line: startLine,
      end_line: endLine,
      document_version: document.version,
      language: document.languageId,
      error_count: errorCount,
      line_count: code.split(/\r?\n/).length,
    };
  }

  private extractCodeScope(editor: vscode.TextEditor): {
    code: string;
    scopeMode: ScopeMode;
    startLine: number;
    endLine: number;
    selectionRange: vscode.Range | null;
  } {
    const document = editor.document;
    const selection = editor.selection;

    if (!selection.isEmpty) {
      const range = new vscode.Range(selection.start, selection.end);
      return {
        code: document.getText(range),
        scopeMode: 'SELECTION',
        startLine: selection.start.line + 1,
        endLine: selection.end.line + 1,
        selectionRange: range,
      };
    }

    return {
      code: document.getText(),
      scopeMode: 'ACTIVE_FILE',
      startLine: 1,
      endLine: document.lineCount,
      selectionRange: null,
    };
  }

  private collectDiagnostics(
    uri: vscode.Uri,
    relativePath: string
  ): DiagnosticItem[] {
    return vscode.languages
      .getDiagnostics(uri)
      .slice()
      .sort((a, b) => a.severity - b.severity || a.range.start.line - b.range.start.line)
      .slice(0, 50)
      .map((diag) => ({
        message: diag.message,
        severity: this.mapSeverity(diag.severity),
        file: relativePath,
        start_line: diag.range.start.line + 1,
        start_column: diag.range.start.character + 1,
        end_line: diag.range.end.line + 1,
        end_column: diag.range.end.character + 1,
        code: this.extractDiagnosticCode(diag.code),
        source: diag.source ?? 'IDE',
      }));
  }

  private mapSeverity(severity: vscode.DiagnosticSeverity): DiagnosticSeverityLabel {
    switch (severity) {
      case vscode.DiagnosticSeverity.Error:
        return 'Error';
      case vscode.DiagnosticSeverity.Warning:
        return 'Warning';
      case vscode.DiagnosticSeverity.Information:
        return 'Information';
      case vscode.DiagnosticSeverity.Hint:
        return 'Hint';
      default:
        return 'Error';
    }
  }

  private extractDiagnosticCode(
    code: vscode.Diagnostic['code']
  ): string | number | null {
    if (code === undefined || code === null) {
      return null;
    }
    if (typeof code === 'string' || typeof code === 'number') {
      return code;
    }
    if (typeof code === 'object' && 'value' in code) {
      return code.value;
    }
    return null;
  }

  private normalizeRelativePath(rawPath: string, uri: vscode.Uri): string {
    const trimmed = (rawPath || '').trim();
    const isAbsolute =
      path.isAbsolute(trimmed) ||
      path.win32.isAbsolute(trimmed) ||
      /^[A-Za-z]:[/\\]/.test(trimmed);
    if (!trimmed || isAbsolute || trimmed.split(/[/\\]/).includes('..')) {
      const fallback = path.basename(uri.fsPath || uri.path || trimmed || 'untitled.txt');
      return fallback || 'untitled.txt';
    }
    return trimmed.replace(/\\/g, '/');
  }
}
