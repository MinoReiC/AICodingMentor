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

const IGNORED_DIAGNOSTIC_SOURCES = new Set([
  'cspell',
  'spellright',
  'typos',
  'streetsidesoftware',
]);
const MENTIONED_FILE_REGEX =
  /(?:^|[\s"'`(\[])((?:[A-Za-z0-9_.\-/\\]+[/\\])?[A-Za-z0-9_.\-]+\.(?:py|java|cpp|cc|cxx|c|h|hpp|js|jsx|mjs|cjs|ts|rb))(?:$|[\s"'`),.:;?!\]])/gi;

/**
 * Collects active editor code (SELECTION or ACTIVE_FILE), document version,
 * and 1-indexed IDE diagnostics. Never collects workspace-wide files.
 */
export class ContextCollector {
  private isRelevantDiagnostic(
    diag: vscode.Diagnostic,
    scopeMode: ScopeMode,
    startLine: number,
    endLine: number
  ): boolean {
    const source = String(diag.source ?? '').trim().toLowerCase();
    if (IGNORED_DIAGNOSTIC_SOURCES.has(source)) {
      return false;
    }
    const relevantSeverity =
      diag.severity === vscode.DiagnosticSeverity.Error ||
      diag.severity === vscode.DiagnosticSeverity.Warning;
    if (!relevantSeverity) {
      return false;
    }
    if (scopeMode === 'SELECTION') {
      const diagStart = diag.range.start.line + 1;
      const diagEnd = Math.max(diagStart, diag.range.end.line + 1);
      if (diagEnd < startLine || diagStart > endLine) {
        return false;
      }
    }
    return true;
  }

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
    const { code, scopeMode, startLine, endLine, selectionRange, cursorLine } =
      this.extractCodeScope(editor);
    const collectDiags = options.autoCollectDiagnostics !== false;
    const diagnostics = collectDiags
      ? this.collectDiagnostics(document.uri, relativePath, scopeMode, startLine, endLine)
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
          ...(cursorLine !== undefined ? { cursor_line: cursorLine } : {}),
        },
        selectionRange,
      },
    };
  }

  public extractMentionedFileCandidates(message: string): string[] {
    if (!message || !message.trim()) {
      return [];
    }
    const candidates: string[] = [];
    const seen = new Set<string>();
    MENTIONED_FILE_REGEX.lastIndex = 0;
    let match: RegExpExecArray | null;
    while ((match = MENTIONED_FILE_REGEX.exec(message)) !== null) {
      const normalized = match[1].replace(/\\/g, '/').replace(/^\.\//, '').trim();
      if (normalized && !seen.has(normalized.toLowerCase())) {
        seen.add(normalized.toLowerCase());
        candidates.push(normalized);
      }
    }
    return candidates;
  }

  public async collectForMessage(
    userMessage: string,
    options: CollectOptions = {}
  ): Promise<CollectContextResult> {
    const activeEditor = vscode.window.activeTextEditor;
    if (activeEditor && !activeEditor.selection.isEmpty) {
      return this.collect(options);
    }

    const candidates = this.extractMentionedFileCandidates(userMessage);
    if (
      candidates.length > 0 &&
      typeof vscode.workspace.findFiles === 'function' &&
      typeof vscode.workspace.openTextDocument === 'function'
    ) {
      const activeRel = activeEditor
        ? this.normalizeRelativePath(
            vscode.workspace.asRelativePath(activeEditor.document.uri, false),
            activeEditor.document.uri
          ).toLowerCase()
        : '';

      for (const candidate of candidates) {
        const lowerCandidate = candidate.toLowerCase();
        if (activeEditor && (activeRel === lowerCandidate || activeRel.endsWith(`/${lowerCandidate}`))) {
          return this.collect(options);
        }
        const basename = path.posix.basename(candidate);
        if (!basename) {
          continue;
        }
        try {
          const matches = await vscode.workspace.findFiles(
            `**/${basename}`,
            '**/{node_modules,.venv,.git,dist,__pycache__}/**',
            10
          );
          const pickedUri =
            matches.find((uri) => {
              const rel = this.normalizeRelativePath(
                vscode.workspace.asRelativePath(uri, false),
                uri
              ).toLowerCase();
              return rel === lowerCandidate || rel.endsWith(`/${lowerCandidate}`);
            }) ?? (matches.length === 1 ? matches[0] : undefined);

          if (pickedUri) {
            const doc = await vscode.workspace.openTextDocument(pickedUri);
            const relativePath = this.normalizeRelativePath(
              vscode.workspace.asRelativePath(doc.uri, false),
              doc.uri
            );
            const collectDiags = options.autoCollectDiagnostics !== false;
            const diagnostics = collectDiags
              ? this.collectDiagnostics(
                  doc.uri,
                  relativePath,
                  'ACTIVE_FILE',
                  1,
                  doc.lineCount
                )
              : [];
            const activeCursorLine =
              activeEditor && activeEditor.document.uri.toString() === doc.uri.toString()
                ? (activeEditor.selection.active?.line ??
                    activeEditor.selection.end?.line ??
                    activeEditor.selection.start?.line)
                : undefined;
            const activeCursorLine1Based =
              activeCursorLine !== undefined ? activeCursorLine + 1 : undefined;
            return {
              ok: true,
              data: {
                code: doc.getText(),
                language: doc.languageId,
                diagnostics,
                file_context: {
                  relative_path: relativePath,
                  scope_mode: 'ACTIVE_FILE',
                  start_line: 1,
                  end_line: doc.lineCount,
                  document_version: doc.version,
                  ...(activeCursorLine1Based !== undefined
                    ? { cursor_line: activeCursorLine1Based }
                    : {}),
                },
                selectionRange: null,
              },
            };
          }
        } catch {
          // Ignore workspace search failure and fall back to active editor collection.
        }
      }
    }

    return this.collect(options);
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
    const { code, scopeMode, startLine, endLine, cursorLine } = this.extractCodeScope(editor);
    const collectDiags = options.autoCollectDiagnostics !== false;
    const errorCount = collectDiags
      ? vscode.languages
          .getDiagnostics(document.uri)
          .filter(
            (d) =>
              this.isRelevantDiagnostic(d, scopeMode, startLine, endLine) &&
              d.severity === vscode.DiagnosticSeverity.Error
          ).length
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
      ...(cursorLine !== undefined ? { cursor_line: cursorLine } : {}),
    };
  }

  private extractCodeScope(editor: vscode.TextEditor): {
    code: string;
    scopeMode: ScopeMode;
    startLine: number;
    endLine: number;
    selectionRange: vscode.Range | null;
    cursorLine: number | undefined;
  } {
    const document = editor.document;
    const selection = editor.selection;
    const activeLine = selection.active?.line ?? selection.end?.line ?? selection.start?.line;
    const cursorLine = activeLine !== undefined ? activeLine + 1 : undefined;

    if (!selection.isEmpty) {
      const range = new vscode.Range(selection.start, selection.end);
      return {
        code: document.getText(range),
        scopeMode: 'SELECTION',
        startLine: selection.start.line + 1,
        endLine: selection.end.line + 1,
        selectionRange: range,
        cursorLine,
      };
    }

    return {
      code: document.getText(),
      scopeMode: 'ACTIVE_FILE',
      startLine: 1,
      endLine: document.lineCount,
      selectionRange: null,
      cursorLine,
    };
  }

  private collectDiagnostics(
    uri: vscode.Uri,
    relativePath: string,
    scopeMode: ScopeMode,
    startLine: number,
    endLine: number
  ): DiagnosticItem[] {
    return vscode.languages
      .getDiagnostics(uri)
      .filter((diag) => this.isRelevantDiagnostic(diag, scopeMode, startLine, endLine))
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
