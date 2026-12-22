import * as vscode from 'vscode';
import * as path from 'path';
import { execFile } from 'child_process';
import { promisify } from 'util';
import { DiagnosticItem, ProjectFileContext } from '../types/contract';
import { redactSensitiveText } from './sanitizer';

export interface WorkspaceFileCandidate extends vscode.QuickPickItem {
  uri: vscode.Uri;
}

export const MAX_PROJECT_CONTEXT_FILES = 6;
export const MAX_PROJECT_FILE_BYTES = 8 * 1024;
export const MAX_PROJECT_CONTEXT_BYTES = 12 * 1024;
export const MAX_WORKSPACE_MAP_PATHS = 80;
export const MAX_WORKSPACE_MAP_BYTES = 4 * 1024;
export const MAX_ANALYSIS_CONTEXT_BYTES = 12 * 1024;

const PROJECT_FILE_GLOB =
  '**/*.{py,pyi,java,c,cc,cpp,h,hpp,js,jsx,ts,tsx,json,jsonc,toml,yaml,yml,md,txt,xml,gradle,kts,properties,cs,go,rs,php,rb,sql,sh,bat,ps1}';
const EXCLUDED_GLOBS =
  '**/{.git,node_modules,vendor,.venv,venv,dist,build,target,coverage,.next,.nuxt}/**';
const SENSITIVE_NAME = /(^|[._-])(env|secret|secrets|credential|credentials|token|private)([._-]|$)/i;
const SENSITIVE_EXTENSIONS = new Set([
  '.pem',
  '.key',
  '.p12',
  '.pfx',
  '.keystore',
]);
const ALLOWED_EXTENSIONS = new Set([
  '.py',
  '.pyi',
  '.java',
  '.c',
  '.cc',
  '.cpp',
  '.h',
  '.hpp',
  '.js',
  '.jsx',
  '.ts',
  '.tsx',
  '.json',
  '.jsonc',
  '.toml',
  '.yaml',
  '.yml',
  '.md',
  '.txt',
  '.xml',
  '.gradle',
  '.kts',
  '.properties',
  '.cs',
  '.go',
  '.rs',
  '.php',
  '.rb',
  '.sql',
  '.sh',
  '.bat',
  '.ps1',
]);
const PROJECT_MANIFESTS = new Set([
  'package.json',
  'pyproject.toml',
  'requirements.txt',
  'pom.xml',
  'build.gradle',
  'build.gradle.kts',
  'cargo.toml',
  'go.mod',
  'cmakelists.txt',
  'tsconfig.json',
]);
const execFileAsync = promisify(execFile);

export class WorkspaceContextError extends Error {
  constructor(message: string) {
    super(message);
    this.name = 'WorkspaceContextError';
  }
}

export function isSafeProjectContextPath(relativePath: string): boolean {
  const normalizedPath = relativePath.replace(/\\/g, '/');
  const segments = normalizedPath.split('/');
  const basename = segments[segments.length - 1] ?? '';
  const extension = basename.includes('.')
    ? basename.slice(basename.lastIndexOf('.')).toLowerCase()
    : '';

  return (
    normalizedPath.length > 0 &&
    !normalizedPath.startsWith('/') &&
    !/^[a-z]:/i.test(normalizedPath) &&
    !segments.some((segment) => segment === '..' || segment === '.') &&
    !segments.some((segment) =>
      ['.git', 'node_modules', 'vendor', '.venv', 'venv'].includes(
        segment.toLowerCase()
      )
    ) &&
    !segments.some((segment) => SENSITIVE_NAME.test(segment)) &&
    !SENSITIVE_EXTENSIONS.has(extension) &&
    ALLOWED_EXTENSIONS.has(extension)
  );
}

export class WorkspaceContextCollector {
  public async listCandidates(
    excludedRelativePath?: string
  ): Promise<WorkspaceFileCandidate[]> {
    const workspaceFiles = await vscode.workspace.findFiles(
      PROJECT_FILE_GLOB,
      EXCLUDED_GLOBS,
      2000
    );
    const excludedPath = excludedRelativePath?.replace(/\\/g, '/');

    return workspaceFiles
      .map((uri) => ({
        uri,
        label: vscode.workspace.asRelativePath(uri, true),
      }))
      .filter(
        (candidate) =>
          isSafeProjectContextPath(candidate.label) &&
          candidate.label.replace(/\\/g, '/') !== excludedPath
      )
      .sort((a, b) => a.label.localeCompare(b.label));
  }

  public async collect(
    files: readonly vscode.Uri[],
    options: { autoCollectDiagnostics?: boolean } = {}
  ): Promise<ProjectFileContext[]> {
    if (files.length > MAX_PROJECT_CONTEXT_FILES) {
      throw new WorkspaceContextError(
        `Chỉ có thể gửi tối đa ${MAX_PROJECT_CONTEXT_FILES} file ngữ cảnh.`
      );
    }

    const projectFiles: ProjectFileContext[] = [];
    let totalBytes = 0;
    const decoder = new TextDecoder('utf-8', { fatal: true });

    for (const uri of files) {
      const relativePath = vscode.workspace.asRelativePath(uri, true);
      if (!isSafeProjectContextPath(relativePath)) {
        throw new WorkspaceContextError(
          `File không được phép gửi làm ngữ cảnh project: ${relativePath}`
        );
      }

      let bytes: Uint8Array;
      try {
        bytes = await vscode.workspace.fs.readFile(uri);
      } catch (error) {
        const detail =
          error instanceof Error ? ` (${error.message})` : '';
        throw new WorkspaceContextError(
          `Không đọc được file ${relativePath}${detail}`
        );
      }

      if (bytes.length > MAX_PROJECT_FILE_BYTES) {
        throw new WorkspaceContextError(
          `${relativePath} vượt giới hạn ${MAX_PROJECT_FILE_BYTES / 1024} KB. Hãy bỏ chọn file này hoặc chọn phần code nhỏ hơn.`
        );
      }
      if (bytes.includes(0)) {
        throw new WorkspaceContextError(
          `${relativePath} có vẻ là file nhị phân, không thể gửi làm ngữ cảnh code.`
        );
      }

      let content: string;
      try {
        content = decoder.decode(bytes);
      } catch {
        throw new WorkspaceContextError(
          `${relativePath} không phải file văn bản UTF-8 hợp lệ.`
        );
      }

      totalBytes += bytes.length;
      if (totalBytes > MAX_PROJECT_CONTEXT_BYTES) {
        throw new WorkspaceContextError(
          `Tổng ngữ cảnh project vượt ${MAX_PROJECT_CONTEXT_BYTES / 1024} KB. Hãy bỏ bớt file trước khi gửi.`
        );
      }

      projectFiles.push({
        relative_path: relativePath,
        content: redactSensitiveText(content),
        diagnostics:
          options.autoCollectDiagnostics === false
            ? []
            : this.collectDiagnostics(uri, relativePath),
      });
    }

    return projectFiles;
  }

  public async collectWorkspaceMap(
    priorityPaths: readonly string[] = []
  ): Promise<string[]> {
    const candidates = await this.listCandidates();
    const candidatesByPath = new Map(
      candidates.map((candidate) => [
        candidate.label.replace(/\\/g, '/'),
        candidate,
      ])
    );
    const orderedCandidates = [
      ...new Set(
        priorityPaths
          .map((path) => path.replace(/\\/g, '/'))
          .map((path) => candidatesByPath.get(path))
          .filter(
            (candidate): candidate is WorkspaceFileCandidate =>
              candidate !== undefined
          )
      ),
      ...candidates,
    ];
    const workspaceFiles: string[] = [];
    let totalBytes = 0;

    for (const candidate of orderedCandidates) {
      const path = candidate.label.replace(/\\/g, '/');
      const pathBytes = Buffer.byteLength(path, 'utf8') + 1;
      if (workspaceFiles.length >= MAX_WORKSPACE_MAP_PATHS) {
        break;
      }
      if (totalBytes + pathBytes > MAX_WORKSPACE_MAP_BYTES) {
        break;
      }
      workspaceFiles.push(path);
      totalBytes += pathBytes;
    }

    return workspaceFiles;
  }

  public async findRelatedFiles(
    primaryUri: vscode.Uri,
    source: string,
    excludedUris: readonly vscode.Uri[],
    maxFiles: number,
    maxBytes: number,
    options: { autoCollectDiagnostics?: boolean } = {}
  ): Promise<ProjectFileContext[]> {
    if (maxFiles <= 0 || maxBytes <= 0) {
      return [];
    }

    const primaryPath = vscode.workspace
      .asRelativePath(primaryUri, true)
      .replace(/\\/g, '/');
    const excluded = new Set(
      excludedUris.map((uri) =>
        vscode.workspace.asRelativePath(uri, true).replace(/\\/g, '/')
      )
    );
    const candidates = (await this.listCandidates(primaryPath)).filter(
      (candidate) => !excluded.has(candidate.label.replace(/\\/g, '/'))
    );
    const importReferences = this.extractImportReferences(source, primaryPath);
    const imported = candidates.filter((candidate) =>
      importReferences.some((reference) =>
        this.matchesImport(candidate.label, primaryPath, reference)
      )
    );
    const tests = candidates.filter((candidate) =>
      this.isRelatedTest(candidate.label, primaryPath)
    );
    const manifests = candidates.filter((candidate) =>
      PROJECT_MANIFESTS.has(path.posix.basename(candidate.label).toLowerCase())
    );
    const ordered = [...new Set([...imported, ...tests, ...manifests])];
    const related: ProjectFileContext[] = [];
    let remainingBytes = maxBytes;

    for (const candidate of ordered) {
      if (related.length >= maxFiles || remainingBytes <= 0) {
        break;
      }

      const file = await this.tryCollectRelatedFile(candidate.uri, options);
      if (!file) {
        continue;
      }

      const size = Buffer.byteLength(file.content, 'utf8');
      if (size > remainingBytes) {
        continue;
      }
      related.push(file);
      remainingBytes -= size;
    }

    return related;
  }

  public async collectRequestedFiles(
    relativePaths: readonly string[],
    excludedRelativePaths: readonly string[],
    maxFiles: number,
    maxBytes: number,
    options: { autoCollectDiagnostics?: boolean } = {}
  ): Promise<ProjectFileContext[]> {
    const paths = [...new Set(relativePaths)];
    if (paths.length > maxFiles) {
      throw new WorkspaceContextError(
        `AI yêu cầu ${paths.length} file nhưng chỉ còn đủ giới hạn cho ${maxFiles} file.`
      );
    }

    const excluded = new Set(
      excludedRelativePaths.map((path) => path.replace(/\\/g, '/'))
    );
    const candidates = await this.listCandidates();
    const candidatesByPath = new Map(
      candidates.map((candidate) => [
        candidate.label.replace(/\\/g, '/'),
        candidate,
      ])
    );
    const requested: WorkspaceFileCandidate[] = [];

    for (const path of paths) {
      const normalizedPath = path.replace(/\\/g, '/');
      if (excluded.has(normalizedPath)) {
        continue;
      }

      const candidate = candidatesByPath.get(normalizedPath);
      if (!candidate) {
        throw new WorkspaceContextError(
          `File ${path} không còn trong danh sách an toàn của workspace.`
        );
      }
      requested.push(candidate);
    }

    if (requested.length > maxFiles) {
      throw new WorkspaceContextError(
        `AI yêu cầu quá số file còn được phép gửi (${maxFiles}).`
      );
    }

    const files: ProjectFileContext[] = [];
    let remainingBytes = maxBytes;
    for (const candidate of requested) {
      const file = await this.collectPowerShellFile(candidate.uri, options);
      const size = Buffer.byteLength(file.content, 'utf8');
      if (size > remainingBytes) {
        throw new WorkspaceContextError(
          `File ${file.relative_path} vượt ngân sách ngữ cảnh còn lại.`
        );
      }
      files.push(file);
      remainingBytes -= size;
    }

    return files;
  }

  private async collectPowerShellFile(
    uri: vscode.Uri,
    options: { autoCollectDiagnostics?: boolean }
  ): Promise<ProjectFileContext> {
    const relativePath = vscode.workspace.asRelativePath(uri, true);
    if (!isSafeProjectContextPath(relativePath)) {
      throw new WorkspaceContextError(
        `File không được phép gửi làm ngữ cảnh project: ${relativePath}`
      );
    }
    if (uri.scheme !== 'file' || !uri.fsPath) {
      throw new WorkspaceContextError(
        'Không thể dùng PowerShell để đọc file này trên môi trường hiện tại.'
      );
    }

    let stat: vscode.FileStat;
    try {
      stat = await vscode.workspace.fs.stat(uri);
    } catch (error) {
      const detail = error instanceof Error ? ` (${error.message})` : '';
      throw new WorkspaceContextError(
        `Không kiểm tra được file ${relativePath}${detail}`
      );
    }
    if (stat.size > MAX_PROJECT_FILE_BYTES) {
      throw new WorkspaceContextError(
        `${relativePath} vượt giới hạn ${MAX_PROJECT_FILE_BYTES / 1024} KB.`
      );
    }

    const escapedPath = uri.fsPath.replace(/'/g, "''");
    const script = [
      "$ErrorActionPreference = 'Stop'",
      '$ProgressPreference = "SilentlyContinue"',
      `[string]$content = Get-Content -Raw -LiteralPath '${escapedPath}' -Encoding UTF8`,
      '[Console]::Out.Write([Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes($content)))',
    ].join('; ');
    const encodedScript = Buffer.from(script, 'utf16le').toString('base64');

    let stdout: string | Buffer;
    try {
      const result = await execFileAsync(
        process.platform === 'win32' ? 'powershell.exe' : 'pwsh',
        ['-NoLogo', '-NoProfile', '-NonInteractive', '-EncodedCommand', encodedScript],
        {
          encoding: 'utf8',
          maxBuffer: 128 * 1024,
          timeout: 10_000,
          windowsHide: process.platform === 'win32',
        }
      );
      stdout = result.stdout;
    } catch (error) {
      const detail = error instanceof Error ? ` (${error.message})` : '';
      throw new WorkspaceContextError(
        `PowerShell không đọc được file ${relativePath}${detail}`
      );
    }

    const base64 = Buffer.isBuffer(stdout) ? stdout.toString('utf8').trim() : stdout.trim();
    const bytes = Buffer.from(base64, 'base64');
    let content: string;
    try {
      content = new TextDecoder('utf-8', { fatal: true }).decode(bytes);
    } catch {
      throw new WorkspaceContextError(
        `${relativePath} không phải file văn bản UTF-8 hợp lệ.`
      );
    }
    if (bytes.length > MAX_PROJECT_FILE_BYTES) {
      throw new WorkspaceContextError(
        `${relativePath} vượt giới hạn ${MAX_PROJECT_FILE_BYTES / 1024} KB.`
      );
    }
    if (bytes.includes(0)) {
      throw new WorkspaceContextError(
        `${relativePath} có vẻ là file nhị phân, không thể gửi làm ngữ cảnh code.`
      );
    }

    return {
      relative_path: relativePath,
      content: redactSensitiveText(content),
      diagnostics:
        options.autoCollectDiagnostics === false
          ? []
          : this.collectDiagnostics(uri, relativePath),
    };
  }

  public async buildPowerShellReadCommands(
    relativePaths: readonly string[]
  ): Promise<string[]> {
    const candidates = await this.listCandidates();
    const candidatesByPath = new Map(
      candidates.map((candidate) => [
        candidate.label.replace(/\\/g, '/'),
        candidate,
      ])
    );
    return [...new Set(relativePaths)].map((path) => {
      const candidate = candidatesByPath.get(path.replace(/\\/g, '/'));
      if (!candidate?.uri.fsPath || candidate.uri.scheme !== 'file') {
        throw new WorkspaceContextError(
          `Không thể tạo lệnh đọc an toàn cho file ${path}.`
        );
      }
      const escapedPath = candidate.uri.fsPath.replace(/'/g, "''");
      return `Get-Content -Raw -LiteralPath '${escapedPath}' -Encoding UTF8`;
    });
  }

  private extractImportReferences(
    source: string,
    primaryPath: string
  ): string[] {
    const references = new Set<string>();
    const extension = path.posix.extname(primaryPath).toLowerCase();

    if (['.js', '.jsx', '.ts', '.tsx'].includes(extension)) {
      const expression =
        /(?:\bfrom\s*|\bimport\s*\(\s*|\brequire\s*\(\s*)['"]([^'"]+)['"]/g;
      for (const match of source.matchAll(expression)) {
        if (match[1].startsWith('.')) {
          references.add(
            path.posix.normalize(
              path.posix.join(path.posix.dirname(primaryPath), match[1])
            )
          );
        }
      }
    } else if (extension === '.py' || extension === '.pyi') {
      const expression =
        /^\s*(?:from\s+([.\w]+)\s+import\b|import\s+([.\w]+))/gm;
      for (const match of source.matchAll(expression)) {
        const module = match[1] ?? match[2];
        if (!module) {
          continue;
        }
        const relativeDots = module.match(/^\.+/)?.[0].length ?? 0;
        const modulePath = module.replace(/^\.+/, '').replace(/\./g, '/');
        const base = path.posix.dirname(primaryPath);
        const directory =
          relativeDots > 0
            ? path.posix.normalize(
                path.posix.join(
                  base,
                  ...Array(Math.max(relativeDots - 1, 0)).fill('..')
                )
              )
            : '';
        references.add(
          path.posix.normalize(path.posix.join(directory, modulePath))
        );
      }
    } else if (extension === '.java') {
      const expression = /^\s*import\s+(?:static\s+)?([\w.]+)(?:\.\*)?;/gm;
      for (const match of source.matchAll(expression)) {
        references.add(match[1].replace(/\./g, '/'));
      }
    } else if (['.c', '.cc', '.cpp', '.h', '.hpp'].includes(extension)) {
      const expression = /^\s*#include\s+"([^"]+)"/gm;
      for (const match of source.matchAll(expression)) {
        references.add(
          path.posix.normalize(
            path.posix.join(path.posix.dirname(primaryPath), match[1])
          )
        );
      }
    }

    return [...references].filter(Boolean);
  }

  private matchesImport(
    candidatePath: string,
    primaryPath: string,
    reference: string
  ): boolean {
    const candidate = candidatePath.replace(/\\/g, '/').toLowerCase();
    const base = reference
      .replace(/\\/g, '/')
      .replace(/\.[a-z0-9]+$/i, '')
      .toLowerCase();
    const candidateWithoutExtension = candidate.replace(/\.[a-z0-9]+$/i, '');

    if (
      candidateWithoutExtension === base ||
      candidateWithoutExtension === `${base}/index` ||
      candidateWithoutExtension === `${base}/__init__`
    ) {
      return true;
    }

    const primaryDirectory = path.posix.dirname(primaryPath).toLowerCase();
    const suffix = `/${path.posix.basename(base)}`;
    return (
      !base.startsWith('.') &&
      candidateWithoutExtension.endsWith(suffix) &&
      candidate.includes(primaryDirectory)
    );
  }

  private isRelatedTest(candidatePath: string, primaryPath: string): boolean {
    const candidate = candidatePath.toLowerCase();
    const stem = path.posix
      .basename(primaryPath, path.posix.extname(primaryPath))
      .toLowerCase();
    const testPatterns = [
      `${stem}.test.`,
      `${stem}.spec.`,
      `test_${stem}.`,
      `${stem}_test.`,
      `/tests/${stem}.`,
    ];
    return testPatterns.some((pattern) => candidate.includes(pattern));
  }

  private async tryCollectRelatedFile(
    uri: vscode.Uri,
    options: { autoCollectDiagnostics?: boolean }
  ): Promise<ProjectFileContext | null> {
    try {
      return (await this.collect([uri], options))[0] ?? null;
    } catch (error) {
      if (
        error instanceof WorkspaceContextError &&
        (error.message.includes('vượt giới hạn') ||
          error.message.includes('file nhị phân') ||
          error.message.includes('UTF-8 hợp lệ'))
      ) {
        return null;
      }
      throw error;
    }
  }

  public inferLanguage(files: readonly ProjectFileContext[]): string | null {
    for (const file of files) {
      const filename = file.relative_path.toLowerCase().split('/').pop() ?? '';
      const extension = filename.includes('.')
        ? filename.slice(filename.lastIndexOf('.') + 1)
        : '';
      switch (extension) {
        case 'py':
        case 'pyi':
          return 'python';
        case 'java':
          return 'java';
        case 'c':
        case 'cc':
        case 'cpp':
        case 'h':
        case 'hpp':
          return 'cpp';
        case 'js':
        case 'jsx':
          return 'javascript';
        case 'ts':
        case 'tsx':
          return 'typescript';
        case 'cs':
          return 'csharp';
        case 'go':
          return 'go';
        case 'rs':
          return 'rust';
        case 'php':
          return 'php';
        case 'rb':
          return 'ruby';
      }
    }

    return null;
  }

  private collectDiagnostics(
    uri: vscode.Uri,
    relativePath: string
  ): DiagnosticItem[] {
    return vscode.languages
      .getDiagnostics(uri)
      .slice(0, 10)
      .map((diagnostic) => ({
        message: diagnostic.message,
        severity: this.mapSeverity(diagnostic.severity),
        file: relativePath,
        start_line: diagnostic.range.start.line + 1,
        start_column: diagnostic.range.start.character + 1,
        end_line: diagnostic.range.end.line + 1,
        end_column: diagnostic.range.end.character + 1,
        code:
          typeof diagnostic.code === 'string' ||
          typeof diagnostic.code === 'number'
            ? diagnostic.code
            : diagnostic.code?.value ?? null,
        source: diagnostic.source ?? 'IDE',
      }));
  }

  private mapSeverity(
    severity: vscode.DiagnosticSeverity
  ): DiagnosticItem['severity'] {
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
}
