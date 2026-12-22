import assert from 'node:assert/strict';
import http from 'node:http';
import { createRequire } from 'node:module';
import test from 'node:test';
import { promisify } from 'node:util';
import vm from 'node:vm';
import esbuild from 'esbuild';

const require = createRequire(import.meta.url);

function loadTsModule(entryPoint, mocks = {}) {
  const result = esbuild.buildSync({
    entryPoints: [entryPoint],
    bundle: true,
    write: false,
    format: 'cjs',
    platform: 'node',
    external: ['vscode'],
  });
  const code = result.outputFiles[0].text;
  const mod = { exports: {} };
  const customRequire = (id) => {
    if (id in mocks) {
      return mocks[id];
    }
    return require(id);
  };
  const fn = new Function('exports', 'require', 'module', code);
  fn(mod.exports, customRequire, mod);
  return mod.exports;
}

const { ClientIdentityService, CLIENT_ID_STORAGE_KEY } = loadTsModule(
  'src/services/clientIdentity.ts'
);
const { sanitizeTerminalLog } = loadTsModule('src/services/sanitizer.ts');
const { isSafeDiagnosticCommand } = loadTsModule('src/services/terminalCommands.ts');
const { MockMentorService } = loadTsModule('src/services/mockMentorService.ts');
const { MentorApiClient, ApiClientError } = loadTsModule('src/services/apiClient.ts');

test('terminal command allowlist rejects shell composition and arbitrary commands', () => {
  assert.equal(isSafeDiagnosticCommand('npm test'), true);
  assert.equal(isSafeDiagnosticCommand('pytest -q tests/test_api.py'), true);
  assert.equal(isSafeDiagnosticCommand('npm test && whoami'), false);
  assert.equal(isSafeDiagnosticCommand('python -c "print(1)"'), false);
});

function createVscodeMock(overrides = {}) {
  class MockRange {
    constructor(startLine, startChar, endLine, endChar) {
      if (typeof startLine === 'object') {
        this.start = startLine;
        this.end = startChar;
      } else {
        this.start = { line: startLine, character: startChar };
        this.end = { line: endLine, character: endChar };
      }
    }
  }
  class MockEventEmitter {
    constructor() {
      this.event = () => ({ dispose: () => {} });
    }
    fire() {}
    dispose() {}
  }
  class MockWorkspaceEdit {
    constructor() {
      this.edits = [];
    }
    replace(uri, range, newText) {
      this.edits.push({ uri, range, newText });
    }
  }
  return {
    Range: MockRange,
    EventEmitter: MockEventEmitter,
    WorkspaceEdit: MockWorkspaceEdit,
    Uri: {
      from: ({ scheme, path, query }) => ({
        scheme,
        path,
        query,
        toString: () => `${scheme}:${path}?${query}`,
      }),
    },
    window: {
      visibleTextEditors: [],
      tabGroups: { all: [] },
      showInformationMessage: async () => undefined,
      showWarningMessage: async () => undefined,
      showTextDocument: async () => undefined,
    },
    workspace: {
      textDocuments: [],
      asRelativePath: (uri) => uri.fsPath || uri.path || '',
      applyEdit: async () => true,
      findFiles: async () => [],
    },
    commands: {
      executeCommand: async () => undefined,
    },
    env: {
      clipboard: { writeText: async () => undefined },
    },
    ...overrides,
  };
}

test('workspace context collector only accepts safe, small UTF-8 project files', async () => {
  const vscodeMock = createVscodeMock({
    DiagnosticSeverity: {
      Error: 0,
      Warning: 1,
      Information: 2,
      Hint: 3,
    },
    languages: {
      getDiagnostics: () => [],
    },
    workspace: {
      asRelativePath: (uri) => uri.path,
      fs: {
        readFile: async (uri) => uri.bytes,
      },
    },
  });
  const {
    WorkspaceContextCollector,
    WorkspaceContextError,
    isSafeProjectContextPath,
  } = loadTsModule('src/services/workspaceContextCollector.ts', {
    vscode: vscodeMock,
  });

  assert.equal(isSafeProjectContextPath('src/helper.py'), true);
  assert.equal(isSafeProjectContextPath('../.env'), false);
  assert.equal(isSafeProjectContextPath('src/secrets.ts'), false);
  assert.equal(isSafeProjectContextPath('secrets/config.ts'), false);
  assert.equal(isSafeProjectContextPath('node_modules/pkg/index.js'), false);

  const collector = new WorkspaceContextCollector();
  const files = await collector.collect([
    {
      path: 'src/helper.py',
      bytes: Buffer.from(
        'def add(a, b): return a + b\nAPI_KEY="sk-1234567890abcdef1234567890"'
      ),
    },
  ]);
  assert.deepEqual(files, [
    {
      relative_path: 'src/helper.py',
      content: 'def add(a, b): return a + b\nAPI_KEY=[REDACTED]',
      diagnostics: [],
    },
  ]);

  await assert.rejects(
    collector.collect([
      { path: 'src/large.py', bytes: new Uint8Array(8 * 1024 + 1) },
    ]),
    WorkspaceContextError
  );
  await assert.rejects(
    collector.collect([
      { path: 'src/image.py', bytes: new Uint8Array([0, 1, 2]) },
    ]),
    WorkspaceContextError
  );
});

test('workspace project map sends only bounded safe paths without reading file contents', async () => {
  let fileReads = 0;
  const vscodeMock = createVscodeMock({
    workspace: {
      asRelativePath: (uri) => uri.path,
      findFiles: async () =>
        Array.from({ length: 120 }, (_, index) => ({
          path: `src/file-${String(index).padStart(3, '0')}.py`,
        })),
      fs: {
        readFile: async () => {
          fileReads += 1;
          return Buffer.from('should not be read');
        },
      },
    },
  });
  const { WorkspaceContextCollector } = loadTsModule(
    'src/services/workspaceContextCollector.ts',
    { vscode: vscodeMock }
  );

  const paths = await new WorkspaceContextCollector().collectWorkspaceMap([
    'src/file-119.py',
  ]);

  assert.equal(paths.length, 80);
  assert.equal(paths[0], 'src/file-119.py');
  assert.equal(fileReads, 0);
  assert.ok(paths.every((path) => path.startsWith('src/')));
});

test('workspace context collector automatically reads imported files, a matching test, and manifest within budget', async () => {
  const fileContents = new Map([
    ['src/main.ts', Buffer.from("import { helper } from './helper';")],
    ['src/helper.ts', Buffer.from('export function helper() { return 42; }')],
    ['src/main.test.ts', Buffer.from("test('main', () => helper());")],
    ['package.json', Buffer.from('{"scripts":{"test":"vitest"}}')],
  ]);
  const vscodeMock = createVscodeMock({
    DiagnosticSeverity: {
      Error: 0,
      Warning: 1,
      Information: 2,
      Hint: 3,
    },
    languages: { getDiagnostics: () => [] },
    workspace: {
      asRelativePath: (uri) => uri.path,
      findFiles: async () => [
        { path: 'src/main.ts' },
        { path: 'src/helper.ts' },
        { path: 'src/main.test.ts' },
        { path: 'package.json' },
      ],
      fs: {
        readFile: async (uri) => fileContents.get(uri.path),
      },
    },
  });
  const { WorkspaceContextCollector } = loadTsModule(
    'src/services/workspaceContextCollector.ts',
    { vscode: vscodeMock }
  );
  const files = await new WorkspaceContextCollector().findRelatedFiles(
    { path: 'src/main.ts' },
    "import { helper } from './helper';",
    [{ path: 'src/main.ts' }],
    3,
    4096
  );

  assert.deepEqual(
    files.map((file) => file.relative_path),
    ['src/helper.ts', 'src/main.test.ts', 'package.json']
  );
});

test('workspace context collector reads only explicitly approved paths', async () => {
  const reads = [];
  const fileContents = new Map([
    ['src/helper.ts', Buffer.from('export const answer = 42;')],
    ['src/other.ts', Buffer.from('export const hidden = true;')],
  ]);
  const fakeExecFile = () => {};
  fakeExecFile[promisify.custom] = async () => {
    reads.push('src/helper.ts');
    return {
      stdout: fileContents.get('src/helper.ts').toString('base64'),
      stderr: '',
    };
  };
  const vscodeMock = createVscodeMock({
    DiagnosticSeverity: { Error: 0, Warning: 1, Information: 2, Hint: 3 },
    languages: { getDiagnostics: () => [] },
    workspace: {
      asRelativePath: (uri) => uri.path,
      findFiles: async () => [
        {
          path: 'src/helper.ts',
          scheme: 'file',
          fsPath: 'C:\\project\\src\\helper.ts',
        },
        {
          path: 'src/other.ts',
          scheme: 'file',
          fsPath: 'C:\\project\\src\\other.ts',
        },
      ],
      fs: {
        stat: async () => ({ size: 25 }),
      },
    },
  });
  const {
    WorkspaceContextCollector,
    WorkspaceContextError,
  } = loadTsModule('src/services/workspaceContextCollector.ts', {
    vscode: vscodeMock,
    'child_process': { execFile: fakeExecFile },
  });
  const collector = new WorkspaceContextCollector();

  const files = await collector.collectRequestedFiles(
    ['src/helper.ts'],
    [],
    2,
    1024
  );

  assert.deepEqual(reads, ['src/helper.ts']);
  assert.deepEqual(files.map((file) => file.relative_path), ['src/helper.ts']);
  await assert.rejects(
    collector.collectRequestedFiles(['../../secret.py'], [], 2, 1024),
    WorkspaceContextError
  );
});

test('workspace context collector safely quotes approved paths in PowerShell previews', async () => {
  const vscodeMock = createVscodeMock({
    workspace: {
      asRelativePath: (uri) => uri.path,
      findFiles: async () => [
        {
          path: "src/it's.ts",
          scheme: 'file',
          fsPath: "C:\\project\\src\\it's.ts",
        },
      ],
    },
  });
  const { WorkspaceContextCollector } = loadTsModule(
    'src/services/workspaceContextCollector.ts',
    { vscode: vscodeMock }
  );
  const commands = await new WorkspaceContextCollector()
    .buildPowerShellReadCommands(["src/it's.ts"]);

  assert.deepEqual(commands, [
    "Get-Content -Raw -LiteralPath 'C:\\project\\src\\it''s.ts' -Encoding UTF8",
  ]);
});

test('MentorSidebarProvider sends only the project files selected in the workspace picker', async () => {
  const fileUri = {
    path: 'src/Helper.java',
    bytes: Buffer.from('def helper():\n    return 42'),
  };
  const vscodeMock = createVscodeMock({
    window: {
      activeTextEditor: undefined,
      showQuickPick: async (items) => items,
      showWarningMessage: async () => undefined,
    },
    workspace: {
      asRelativePath: (uri) => uri.path,
      findFiles: async () => [fileUri],
      fs: {
        readFile: async (uri) => uri.bytes,
      },
    },
    DiagnosticSeverity: { Error: 0, Warning: 1, Information: 2, Hint: 3 },
    languages: {
      getDiagnostics: () => [
        {
          message: 'Undefined name',
          severity: 0,
          range: {
            start: { line: 4, character: 2 },
            end: { line: 4, character: 8 },
          },
          code: 'E001',
          source: 'Pylance',
        },
      ],
    },
  });
  const { MentorSidebarProvider } = loadTsModule(
    'src/providers/MentorSidebarProvider.ts',
    { vscode: vscodeMock }
  );
  let sentPayload;
  const apiClient = {
    isMockMode: () => false,
    getMaxCodeLines: () => 300,
    analyzeDebug: async (payload) => {
      sentPayload = payload;
      return {
        request_id: 'response-1',
        session_id: 'session-1',
        level: 'BASIC_HINT',
        answer: 'Check the helper implementation.',
        suggested_code: null,
        references: [],
      };
    },
    checkHealth: async () => ({ mode: 'backend', status: 'healthy', online: true }),
  };
  const provider = new MentorSidebarProvider(
    {
      collect: () => ({
        ok: false,
        reason: 'NO_ACTIVE_EDITOR',
        message: 'No editor open.',
      }),
      getPreview: () => null,
    },
    apiClient
  );

  await provider.handleWebviewMessage({ command: 'selectProjectFiles' });
  await provider.handleWebviewMessage({
    command: 'sendMessage',
    message: 'Why is this result wrong?',
    selectedLevel: 'BASIC_HINT',
    includeTerminal: false,
  });

  assert.equal(sentPayload.project_files.length, 1);
  assert.equal(sentPayload.project_files[0].relative_path, 'src/Helper.java');
  assert.match(sentPayload.project_files[0].content, /return 42/);
  assert.equal(sentPayload.language, 'java');
  assert.equal(sentPayload.project_files[0].diagnostics[0].start_line, 5);
  assert.equal(sentPayload.project_files[0].diagnostics[0].source, 'Pylance');
});

test('MentorSidebarProvider combines the project map and related-file toggles', async () => {
  const projectSettings = { autoCollectRelatedFiles: true };
  const vscodeMock = createVscodeMock({
    workspace: {
      asRelativePath: (uri) => uri.path,
      findFiles: async () => [{ path: 'src/main.py' }],
      getConfiguration: () => ({
        update: async (key, value) => {
          projectSettings[key] = value;
        },
      }),
    },
    ConfigurationTarget: { Global: 1 },
  });
  const { MentorSidebarProvider } = loadTsModule(
    'src/providers/MentorSidebarProvider.ts',
    { vscode: vscodeMock }
  );
  const postedMessages = [];
  const provider = new MentorSidebarProvider(
    { collect: () => ({ ok: false }), getPreview: () => null },
    new MentorApiClient(() => ({ useMockMode: true, backendBaseUrl: 'http://localhost:8000' })),
    undefined,
    () => ({
      includeTerminalByDefault: false,
      autoCollectDiagnostics: true,
      autoCollectRelatedFiles: projectSettings.autoCollectRelatedFiles,
    })
  );
  provider.view = {
    webview: {
      postMessage: (message) => postedMessages.push(message),
    },
  };

  await provider.handleWebviewMessage({
    command: 'setProjectContext',
    enabled: false,
  });
  let stateSync = postedMessages.find((message) => message.type === 'stateSync');
  assert.equal(stateSync.state.workspaceMapEnabled, false);
  assert.equal(stateSync.state.projectContextEnabled, false);
  assert.deepEqual(stateSync.state.workspaceFiles, []);
  assert.equal(projectSettings.autoCollectRelatedFiles, false);

  postedMessages.length = 0;
  await provider.handleWebviewMessage({
    command: 'setProjectContext',
    enabled: true,
  });
  stateSync = postedMessages.find((message) => message.type === 'stateSync');
  assert.equal(stateSync.state.workspaceMapEnabled, true);
  assert.equal(stateSync.state.projectContextEnabled, true);
  assert.deepEqual(stateSync.state.workspaceFiles, ['src/main.py']);
  assert.equal(projectSettings.autoCollectRelatedFiles, true);
});

test('MentorSidebarProvider reads AI-requested project files only after sidebar approval', async () => {
  const fileReads = [];
  const submittedPayloads = [];
  const fileContents = new Map([
    ['src/helper.py', Buffer.from('def helper():\n    return 42')],
  ]);
  const fileUri = {
    path: 'src/helper.py',
    scheme: 'file',
    fsPath: 'C:\\project\\src\\helper.py',
  };
  const fakeExecFile = () => {};
  fakeExecFile[promisify.custom] = async () => {
    fileReads.push(fileUri.path);
    return {
      stdout: fileContents.get(fileUri.path).toString('base64'),
      stderr: '',
    };
  };
  const vscodeMock = createVscodeMock({
    window: { activeTextEditor: undefined },
    workspace: {
      asRelativePath: (uri) => uri.path,
      findFiles: async () => [fileUri],
      fs: {
        stat: async () => ({ size: fileContents.get(fileUri.path).length }),
      },
    },
    DiagnosticSeverity: { Error: 0, Warning: 1, Information: 2, Hint: 3 },
    languages: { getDiagnostics: () => [] },
  });
  const { MentorSidebarProvider } = loadTsModule(
    'src/providers/MentorSidebarProvider.ts',
    {
      vscode: vscodeMock,
      'child_process': { execFile: fakeExecFile },
    }
  );
  const apiClient = {
    isMockMode: () => false,
    getMaxCodeLines: () => 300,
    analyzeDebug: async (payload) => {
      submittedPayloads.push(payload);
      if (submittedPayloads.length === 1) {
        return {
          request_id: 'context-request-1',
          session_id: 'session-1',
          status: 'need_more_context',
          level: 'BASIC_HINT',
          answer: 'Cần xem phần triển khai helper.',
          suggested_code: null,
          references: [],
          required_context: ['src/helper.py'],
        };
      }
      return {
        request_id: 'final-answer-1',
        session_id: 'session-1',
        status: 'success',
        level: 'BASIC_HINT',
        answer: 'Helper trả về giá trị 42.',
        suggested_code: null,
        references: [],
      };
    },
    checkHealth: async () => ({
      mode: 'backend',
      status: 'healthy',
      online: true,
    }),
  };
  const provider = new MentorSidebarProvider(
    {
      collect: () => ({
        ok: true,
        data: {
          code: 'print(helper())',
          language: 'python',
          diagnostics: [],
          file_context: {
            relative_path: 'src/main.py',
            scope_mode: 'ACTIVE_FILE',
            start_line: 1,
            end_line: 1,
            document_version: 1,
          },
          selectionRange: null,
        },
      }),
      getPreview: () => null,
    },
    apiClient
  );

  await provider.handleWebviewMessage({
    command: 'sendMessage',
    message: 'Why is this result wrong?',
    selectedLevel: 'BASIC_HINT',
    includeTerminal: false,
  });

  const contextRequest = provider.messages.find(
    (message) => message.role === 'contextRequest'
  );
  assert.ok(contextRequest);
  assert.match(contextRequest.powershellCommand, /Get-Content -Raw/);
  assert.deepEqual(fileReads, []);
  assert.deepEqual(submittedPayloads[0].workspace_files, ['src/helper.py']);

  await provider.handleWebviewMessage({
    command: 'allowContextRequest',
    requestId: contextRequest.id,
  });

  assert.deepEqual(fileReads, ['src/helper.py']);
  assert.equal(submittedPayloads.length, 2);
  assert.equal(
    submittedPayloads[1].project_files[0].relative_path,
    'src/helper.py'
  );
  assert.match(submittedPayloads[1].project_files[0].content, /return 42/);
  assert.ok(
    provider.messages.some(
      (message) =>
        message.role === 'assistant' &&
        message.answer.includes('Helper trả về giá trị 42')
    )
  );
});

test('MentorSidebarProvider never runs an AI terminal command without approval', async () => {
  let terminalCreationCount = 0;
  const vscodeMock = createVscodeMock({
    window: {
      createTerminal: () => {
        terminalCreationCount += 1;
        throw new Error('Terminal should not be created before approval.');
      },
    },
  });
  const { MentorSidebarProvider } = loadTsModule(
    'src/providers/MentorSidebarProvider.ts',
    { vscode: vscodeMock }
  );
  let sentPayload;
  const provider = new MentorSidebarProvider(
    {
      collect: () => ({
        ok: true,
        data: {
          code: 'print(value)',
          language: 'python',
          diagnostics: [],
          file_context: {
            relative_path: 'main.py',
            scope_mode: 'ACTIVE_FILE',
            start_line: 1,
            end_line: 1,
            document_version: 1,
          },
          selectionRange: null,
        },
      }),
      getPreview: () => null,
    },
    {
      isMockMode: () => false,
      getMaxCodeLines: () => 300,
      analyzeDebug: async (payload) => {
        sentPayload = payload;
        return {
          request_id: 'terminal-request-1',
          session_id: 'session-1',
          status: 'need_terminal',
          level: 'BASIC_HINT',
          answer: 'Run the unit tests to confirm the issue.',
          terminal_command: 'pytest -q',
          suggested_code: null,
          references: [],
        };
      },
      checkHealth: async () => ({
        mode: 'backend',
        status: 'healthy',
        online: true,
      }),
    },
    undefined,
    () => ({
      includeTerminalByDefault: false,
      autoCollectDiagnostics: false,
      autoCollectRelatedFiles: false,
    })
  );

  await provider.handleWebviewMessage({
    command: 'sendMessage',
    message: 'Why does this fail?',
    selectedLevel: 'BASIC_HINT',
    includeTerminal: false,
  });

  assert.equal(sentPayload.terminal_round, 0);
  assert.equal(terminalCreationCount, 0);
  const terminalRequest = provider.messages.find(
    (message) => message.role === 'terminalRequest'
  );
  assert.ok(terminalRequest);
  assert.equal(terminalRequest.status, 'pending');

  await provider.handleWebviewMessage({
    command: 'denyTerminalRequest',
    requestId: terminalRequest.id,
  });
  assert.equal(terminalCreationCount, 0);
  assert.equal(terminalRequest.status, 'denied');
});

test('approved terminal diagnostics are captured, sanitized, and sent back to the AI', async () => {
  const submittedPayloads = [];
  const executedCommands = [];
  let shellIntegrationListener;
  let executionEndListener;
  const terminal = {
    shellIntegration: undefined,
    show: () => undefined,
    sendText: () => undefined,
  };
  const shellIntegration = {
    executeCommand: (command) => {
      executedCommands.push(command);
      const execution = {
        read: async function* () {
          yield '\u001b[31mTest failed: expected 1\u001b[0m';
        },
      };
      setTimeout(
        () => executionEndListener({ execution, exitCode: 1 }),
        0
      );
      return execution;
    },
  };
  const workspaceFolder = { uri: { fsPath: 'C:\\project' } };
  const vscodeMock = createVscodeMock({
    window: {
      createTerminal: () => {
        setTimeout(
          () =>
            shellIntegrationListener({ terminal, shellIntegration }),
          0
        );
        return terminal;
      },
      onDidChangeTerminalShellIntegration: (listener) => {
        shellIntegrationListener = listener;
        return { dispose: () => undefined };
      },
      onDidEndTerminalShellExecution: (listener) => {
        executionEndListener = listener;
        return { dispose: () => undefined };
      },
    },
    workspace: {
      workspaceFolders: [workspaceFolder],
      getWorkspaceFolder: () => workspaceFolder,
    },
  });
  const { MentorSidebarProvider } = loadTsModule(
    'src/providers/MentorSidebarProvider.ts',
    { vscode: vscodeMock }
  );
  const provider = new MentorSidebarProvider(
    {
      collect: () => ({
        ok: true,
        data: {
          code: 'print(value)',
          language: 'python',
          diagnostics: [],
          file_context: {
            relative_path: 'main.py',
            scope_mode: 'ACTIVE_FILE',
            start_line: 1,
            end_line: 1,
            document_version: 1,
          },
          selectionRange: null,
        },
      }),
      getPreview: () => null,
    },
    {
      isMockMode: () => false,
      getMaxCodeLines: () => 300,
      analyzeDebug: async (payload) => {
        submittedPayloads.push(payload);
        if (submittedPayloads.length === 1) {
          return {
            request_id: 'terminal-request-approved',
            session_id: 'session-1',
            status: 'need_terminal',
            level: 'BASIC_HINT',
            answer: 'Run the test to confirm the issue.',
            terminal_command: 'pytest -q',
            suggested_code: null,
            references: [],
          };
        }
        return {
          request_id: 'final-answer',
          session_id: 'session-1',
          status: 'success',
          level: 'BASIC_HINT',
          answer: 'The test output confirms the failure.',
          suggested_code: null,
          references: [],
        };
      },
      checkHealth: async () => ({
        mode: 'backend',
        status: 'healthy',
        online: true,
      }),
    },
    undefined,
    () => ({
      includeTerminalByDefault: false,
      autoCollectDiagnostics: false,
      autoCollectRelatedFiles: false,
    })
  );

  await provider.handleWebviewMessage({
    command: 'sendMessage',
    message: 'Why does this fail?',
    selectedLevel: 'BASIC_HINT',
    includeTerminal: false,
  });
  assert.deepEqual(executedCommands, []);
  await provider.handleWebviewMessage({
    command: 'allowTerminalRequest',
    requestId: 'terminal-request-approved',
  });

  assert.deepEqual(executedCommands, ['pytest -q']);
  assert.equal(submittedPayloads.length, 2);
  assert.equal(submittedPayloads[1].terminal_round, 1);
  assert.match(submittedPayloads[1].terminal_log, /Test failed: expected 1/);
  assert.doesNotMatch(submittedPayloads[1].terminal_log, /\u001b/);
  assert.ok(
    provider.messages.some(
      (message) =>
        message.role === 'assistant' &&
        message.answer === 'The test output confirms the failure.'
    )
  );
});

function createSampleRequest(overrides = {}) {
  return {
    request_id: '11111111-1111-4111-8111-111111111111',
    session_id: null,
    message: 'Tại sao dòng này bị lỗi?',
    code: 'items = [1, 2, 3]\nprint(items[5])',
    language: 'plaintext',
    selected_level: 'BASIC_HINT',
    diagnostics: [
      {
        message: 'List index out of range',
        severity: 'Error',
        file: 'main.py',
        start_line: 2,
        start_column: 7,
        end_line: 2,
        end_column: 15,
        code: 'E001',
        source: 'Pylance',
      },
    ],
    terminal_log: null,
    file_context: {
      relative_path: 'main.py',
      scope_mode: 'ACTIVE_FILE',
      start_line: 1,
      end_line: 2,
      document_version: 1,
    },
    ...overrides,
  };
}

test('ClientIdentityService generates, persists, and updates UUID v4 in store', async () => {
  const backing = new Map();
  const store = {
    get: (k) => backing.get(k),
    update: async (k, v) => {
      backing.set(k, v);
    },
  };

  const identity = new ClientIdentityService(store);
  const firstId = await identity.ensureInitialized();
  assert.match(firstId, /^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i);
  assert.equal(backing.get(CLIENT_ID_STORAGE_KEY), firstId);

  const identity2 = new ClientIdentityService(store);
  assert.equal(await identity2.ensureInitialized(), firstId);

  const custom = await identity2.setClientId('custom-client-123');
  assert.equal(custom, 'custom-client-123');
  assert.equal(backing.get(CLIENT_ID_STORAGE_KEY), 'custom-client-123');
});

test('sanitizeTerminalLog strips ANSI codes, redacts secrets/DB URIs, and caps to 50 lines / 4000 chars', () => {
  const rawLines = [];
  for (let i = 1; i <= 70; i++) {
    rawLines.push(`line ${i}`);
  }
  rawLines.push('\u001b[31mError:\u001b[0m Authorization: Bearer eyJhbGciOiJIUzI1NiJ9.secret.sig');
  rawLines.push('API_KEY="sk-1234567890abcdef1234567890" PASSWORD=my_super_secret');
  rawLines.push('Connected to postgres://admin:p4ssw0rd@db.example.com:5432/prod');

  const cleaned = sanitizeTerminalLog(rawLines.join('\n'));
  assert.ok(cleaned);
  assert.ok(!cleaned.includes('\u001b['));
  assert.ok(!cleaned.includes('eyJhbGciOiJIUzI1NiJ9'));
  assert.ok(!cleaned.includes('sk-1234567890abcdef1234567890'));
  assert.ok(!cleaned.includes('my_super_secret'));
  assert.ok(!cleaned.includes('p4ssw0rd'));
  assert.ok(cleaned.includes('[REDACTED]'));
  assert.ok(!cleaned.includes('line 1\n'));
  assert.ok(cleaned.split('\n').length <= 50);

  const longLine = 'A'.repeat(5000);
  const capped = sanitizeTerminalLog(longLine);
  assert.equal(capped.length, 4000);
});

test('MockMentorService enforces Contract 1 (3 levels, 3-field references, AbortSignal, and session history)', async () => {
  const mock = new MockMentorService(20);

  const hintRes = await mock.analyze(createSampleRequest({ selected_level: 'BASIC_HINT' }));
  assert.equal(hintRes.status, 'success');
  assert.equal(hintRes.level, 'BASIC_HINT');
  assert.ok(hintRes.session_id && hintRes.session_id.length > 10);
  assert.equal(hintRes.suggested_code, null);
  assert.deepEqual(hintRes.references, []);

  const detailRes = await mock.analyze(
    createSampleRequest({
      session_id: hintRes.session_id,
      selected_level: 'DETAILED_EXPLANATION',
    })
  );
  assert.equal(detailRes.session_id, hintRes.session_id);
  assert.equal(detailRes.suggested_code, null);
  assert.ok(detailRes.references.length >= 1);
  assert.deepEqual(Object.keys(detailRes.references[0]).sort(), [
    'programming_language',
    'source',
    'title',
  ]);

  const solutionRes = await mock.analyze(
    createSampleRequest({
      session_id: hintRes.session_id,
      selected_level: 'SOLUTION',
    })
  );
  assert.equal(typeof solutionRes.suggested_code, 'string');
  assert.ok(solutionRes.suggested_code.length > 0);

  // In-memory session history
  const list = await mock.listSessions(20, 0);
  assert.equal(list.sessions.length, 1);
  assert.equal(list.sessions[0].session_id, hintRes.session_id);

  const detail = await mock.getSessionDetail(hintRes.session_id);
  assert.ok(detail);
  assert.equal(detail.messages.length, 6);

  assert.equal(await mock.deleteSession(hintRes.session_id), true);
  assert.equal((await mock.listSessions()).sessions.length, 0);

  // AbortSignal cancels sleep immediately
  const slowMock = new MockMentorService(2000);
  const controller = new AbortController();
  setTimeout(() => controller.abort(), 15);
  await assert.rejects(
    () => slowMock.analyze(createSampleRequest(), controller.signal),
    (err) => err.name === 'AbortError'
  );
});

test('MockMentorService simulates ~800ms default delay', async () => {
  const mock = new MockMentorService();
  const start = Date.now();
  await mock.analyze(createSampleRequest());
  const elapsed = Date.now() - start;
  assert.ok(elapsed >= 750, `Expected >=750ms delay, got ${elapsed}ms`);
});

test('MentorApiClient attaches X-Client-Id, handles 3-tier health, sessions, and HTTP errors', async () => {
  const seenHeaders = [];
  let lastPayload = null;
  let healthMode = 'healthy';
  let analyzeMode = 'ok';
  const expectedClientId = 'client-uuid-9999';

  const server = http.createServer((req, res) => {
    seenHeaders.push({
      url: req.url,
      method: req.method,
      clientId: req.headers['x-client-id'],
      contentType: req.headers['content-type'],
    });

    if (req.method === 'GET' && req.url === '/api/v1/health') {
      if (healthMode === 'healthy') {
        res.writeHead(200, { 'Content-Type': 'application/json' });
        res.end(
          JSON.stringify({
            status: 'healthy',
            version: '1.0.0',
            timestamp: '2026-12-14T12:00:00Z',
            components: { backend: 'up', postgres: 'up', ai_engine: 'up' },
          })
        );
      } else if (healthMode === 'degraded') {
        res.writeHead(200, { 'Content-Type': 'application/json' });
        res.end(
          JSON.stringify({
            status: 'degraded',
            version: '1.0.0',
            components: { backend: 'up', postgres: 'up', ai_engine: 'down' },
          })
        );
      } else {
        res.writeHead(503, { 'Content-Type': 'application/json' });
        res.end(
          JSON.stringify({
            status: 'unhealthy',
            components: { backend: 'up', postgres: 'down', ai_engine: 'down' },
          })
        );
      }
      return;
    }

    if (req.method === 'GET' && req.url.startsWith('/api/v1/sessions?')) {
      res.writeHead(200, { 'Content-Type': 'application/json' });
      res.end(
        JSON.stringify({
          sessions: [
            {
              session_id: 'sess-123',
              title: 'IndexError main.py',
              language: 'python',
              created_at: '2026-12-14T10:00:00Z',
              updated_at: '2026-12-14T10:05:00Z',
            },
          ],
        })
      );
      return;
    }

    if (req.method === 'GET' && req.url === '/api/v1/sessions/sess-123') {
      res.writeHead(200, { 'Content-Type': 'application/json' });
      res.end(
        JSON.stringify({
          session_id: 'sess-123',
          title: 'IndexError main.py',
          language: 'python',
          created_at: '2026-12-14T10:00:00Z',
          updated_at: '2026-12-14T10:05:00Z',
          messages: [
            { role: 'user', level: 'BASIC_HINT', content: 'Lỗi gì vậy?' },
            { role: 'assistant', level: 'BASIC_HINT', content: 'Kiểm tra index.' },
          ],
        })
      );
      return;
    }

    if (req.method === 'DELETE' && req.url === '/api/v1/sessions/sess-123') {
      res.writeHead(200, { 'Content-Type': 'application/json' });
      res.end(JSON.stringify({ deleted: true }));
      return;
    }

    if (req.method === 'POST' && req.url === '/api/v1/debug/analyze') {
      let body = '';
      req.on('data', (chunk) => {
        body += chunk;
      });
      req.on('end', () => {
        lastPayload = JSON.parse(body);
        if (analyzeMode === 'notFound') {
          res.writeHead(404, { 'Content-Type': 'application/json' });
          res.end(
            JSON.stringify({
              error: { code: 'SESSION_NOT_FOUND', message: 'Session not found' },
            })
          );
          return;
        }
        if (analyzeMode === 'http502') {
          res.writeHead(502, { 'Content-Type': 'application/json' });
          res.end(JSON.stringify({ detail: 'AI Engine upstream failed' }));
          return;
        }
        res.writeHead(200, { 'Content-Type': 'application/json' });
        res.end(
          JSON.stringify({
            request_id: lastPayload.request_id,
            session_id: '22222222-2222-4222-8222-222222222222',
            status: 'success',
            level: 'BASIC_HINT',
            answer: 'Gợi ý từ backend',
            suggested_code: 'should be stripped at BASIC_HINT',
            findings: [
              {
                category: 'RUNTIME',
                error_type: 'IndexError',
                error_location: { relative_path: 'main.py', line: 4 },
                root_cause: 'Traceback confirms the index access.',
                finding_status: 'CONFIRMED',
                confidence: 0.96,
                evidence: ['IndexError: list index out of range'],
                sources: ['terminal_traceback'],
              },
            ],
            references: [
              {
                title: 'Python Docs',
                source: 'docs.python.org',
                programming_language: 'python',
                snippet: 'extra field stripped',
              },
            ],
            error: null,
          })
        );
      });
      return;
    }

    if (
      req.method === 'POST' &&
      req.url === '/api/v1/debug/cancel/11111111-1111-4111-8111-111111111111'
    ) {
      res.writeHead(200, { 'Content-Type': 'application/json' });
      res.end(JSON.stringify({ request_id: '11111111-1111-4111-8111-111111111111', cancelled: true }));
      return;
    }

    res.writeHead(404);
    res.end();
  });

  await new Promise((resolve) => server.listen(0, '127.0.0.1', resolve));
  const addr = server.address();
  const baseUrl = `http://127.0.0.1:${addr.port}`;

  try {
    const client = new MentorApiClient(
      () => ({
        useMockMode: false,
        backendBaseUrl: `${baseUrl}/`,
        requestTimeoutMs: 5000,
        maxCodeLines: 300,
      }),
      new MockMentorService(10),
      () => expectedClientId
    );

    const h1 = await client.checkHealth();
    assert.equal(h1.status, 'healthy');
    assert.equal(h1.online, true);

    healthMode = 'degraded';
    const h2 = await client.checkHealth();
    assert.equal(h2.status, 'degraded');
    assert.equal(h2.online, true);
    assert.deepEqual(h2.downComponents, ['ai_engine']);

    healthMode = 'unhealthy';
    const h3 = await client.checkHealth();
    assert.equal(h3.status, 'unhealthy');
    assert.equal(h3.online, false);

    const okRes = await client.analyzeDebug(createSampleRequest());
    assert.equal(okRes.answer, 'Gợi ý từ backend');
    assert.equal(okRes.suggested_code, null);
    assert.equal(okRes.findings[0].category, 'RUNTIME');
    assert.equal(okRes.findings[0].error_location.line, 4);
    assert.equal('use_user_docs' in lastPayload, false);
    assert.equal(lastPayload.file_context.scope_mode, 'ACTIVE_FILE');
    assert.equal(lastPayload.file_context.document_version, 1);
    assert.deepEqual(Object.keys(okRes.references[0]).sort(), [
      'programming_language',
      'source',
      'title',
    ]);

    analyzeMode = 'notFound';
    await assert.rejects(
      () => client.analyzeDebug(createSampleRequest({ session_id: 'old-session' })),
      (err) => err instanceof ApiClientError && err.code === 'SESSION_NOT_FOUND' && err.statusCode === 404
    );

    analyzeMode = 'http502';
    await assert.rejects(
      () => client.analyzeDebug(createSampleRequest()),
      (err) => err instanceof ApiClientError && err.code === 'HTTP_ERROR' && err.statusCode === 502
    );

    const sessions = await client.listSessions(20, 0);
    assert.equal(sessions.sessions.length, 1);
    const detail = await client.getSessionDetail('sess-123');
    assert.equal(detail.messages.length, 2);
    await client.deleteSession('sess-123');
    await client.cancelAnalysis('11111111-1111-4111-8111-111111111111');

    assert.ok(seenHeaders.length >= 8);
    for (const h of seenHeaders) {
      assert.equal(h.clientId, expectedClientId);
      assert.equal(h.contentType, 'application/json');
    }
  } finally {
    await new Promise((resolve) => server.close(resolve));
  }
});

test('MentorApiClient preserves only valid suggested-code target ranges', () => {
  const client = new MentorApiClient(() => ({
    useMockMode: false,
    backendBaseUrl: 'http://localhost:8000',
  }));
  const response = {
    request_id: 'request-1',
    session_id: 'session-1',
    status: 'success',
    level: 'SOLUTION',
    answer: 'Sửa hàm trong file phụ thuộc.',
    suggested_code: 'def helper():\n    return 15',
    target_range: {
      relative_path: 'src/average_utils.py',
      start_line: 2,
      end_line: 5,
    },
    confidence: 0.83,
    analysis_limitations: ['Chưa chạy chương trình với dữ liệu kiểm thử.'],
    validation: { status: 'passed', retries: 1 },
    references: [],
    error: null,
  };

  const normalized = client.normalizeAnalyzeResponse(response, 'SOLUTION');
  assert.deepEqual(
    normalized.target_range,
    {
      relative_path: 'src/average_utils.py',
      start_line: 2,
      end_line: 5,
    }
  );
  assert.equal(normalized.confidence, 0.83);
  assert.deepEqual(normalized.analysis_limitations, [
    'Chưa chạy chương trình với dữ liệu kiểm thử.',
  ]);
  assert.deepEqual(normalized.validation, {
    status: 'passed',
    retries: 1,
  });
  const invalidMetadata = client.normalizeAnalyzeResponse(
    {
      ...response,
      confidence: 1.2,
      analysis_limitations: [null, '   '],
      validation: { status: 'passed', retries: -1 },
    },
    'SOLUTION'
  );
  assert.equal(invalidMetadata.confidence, null);
  assert.deepEqual(invalidMetadata.analysis_limitations, []);
  assert.equal(invalidMetadata.validation, null);
  const invalid = client.normalizeAnalyzeResponse(
    {
      ...response,
      target_range: {
        relative_path: '../outside.py',
        start_line: 5,
        end_line: 2,
      },
    },
    'SOLUTION'
  );
  assert.equal(invalid.target_range, null);
  assert.equal(invalid.target_range_invalid, true);
  assert.equal(invalid.suggested_code, null);
});

test('MentorApiClient blocks code > maxCodeLines and payloads > 100 KB (102,400 bytes)', async () => {
  const client = new MentorApiClient(() => ({
    useMockMode: false,
    backendBaseUrl: 'http://127.0.0.1:9999',
    maxCodeLines: 300,
  }));

  const tooManyLines = Array(301).fill('x = 1').join('\n');
  await assert.rejects(
    () => client.analyzeDebug(createSampleRequest({ code: tooManyLines })),
    (err) => err instanceof ApiClientError && err.code === 'PAYLOAD_TOO_LARGE'
  );

  const oversizedCode = 'x'.repeat(103_000);
  await assert.rejects(
    () => client.analyzeDebug(createSampleRequest({ code: oversizedCode })),
    (err) => err instanceof ApiClientError && err.code === 'PAYLOAD_TOO_LARGE'
  );
});

test('MentorSidebarProvider Webview renders XSS-safe markdown, Code Preview, Cancel/Retry, and History cleanly', () => {
  const vscodeMock = createVscodeMock();
  const { MentorSidebarProvider } = loadTsModule('src/providers/MentorSidebarProvider.ts', {
    vscode: vscodeMock,
  });

  const provider = new MentorSidebarProvider(
    { collect: () => ({ ok: false, reason: 'NO_ACTIVE_EDITOR', message: 'none' }), getPreview: () => null },
    new MentorApiClient(() => ({ useMockMode: true, backendBaseUrl: 'http://localhost:8000' }))
  );

  const html = provider.getHtmlForWebview({ cspSource: 'vscode-webview:' });
  assert.ok(html.includes('Content-Security-Policy'));
  assert.ok(html.includes('Lịch sử'));
  assert.ok(html.includes('Gửi kèm Terminal Log'));
  assert.ok(html.includes('projectContextEnabledCheckbox'));
  assert.ok(html.includes('Phân tích nhiều file/project'));
  assert.ok(!html.includes('includeWorkspaceMapCheckbox'));
  assert.ok(!html.includes('autoCollectRelatedFilesCheckbox'));

  const cspNonceMatch = html.match(/script-src 'nonce-([a-f0-9]+)'/);
  const scriptNonceMatch = html.match(/<script nonce="([a-f0-9]+)">/);
  assert.ok(cspNonceMatch && scriptNonceMatch);
  assert.equal(cspNonceMatch[1], scriptNonceMatch[1]);

  const match = html.match(/<script[^>]*>([\s\S]*?)<\/script>/);
  assert.ok(match);

  function makeElement(id, extra = {}) {
    const listeners = {};
    const classSet = new Set();
    return {
      id,
      value: '',
      checked: false,
      innerHTML: '',
      textContent: '',
      disabled: false,
      hidden: false,
      open: false,
      scrollTop: 0,
      scrollHeight: 100,
      title: '',
      attrs: extra.attrs || {},
      classList: {
        add: (...cls) => cls.forEach((c) => classSet.add(c)),
        remove: (...cls) => cls.forEach((c) => classSet.delete(c)),
        toggle: (c, force) => (force ? classSet.add(c) : classSet.delete(c)),
        contains: (c) => classSet.has(c),
      },
      getAttribute: function (name) {
        return this.attrs[name] ?? null;
      },
      addEventListener: (evt, fn) => {
        listeners[evt] = listeners[evt] || [];
        listeners[evt].push(fn);
      },
      dispatch: (evt, eventObj = {}) => {
        for (const fn of listeners[evt] || []) {
          fn(eventObj);
        }
      },
      focus: () => {},
      closest: () => null,
      querySelector: () => null,
    };
  }

  const elements = {
    statusBadge: makeElement('statusBadge'),
    statusText: makeElement('statusText'),
    historyBtn: makeElement('historyBtn'),
    newSessionBtn: makeElement('newSessionBtn'),
    contextBar: makeElement('contextBar'),
    selectProjectFilesBtn: makeElement('selectProjectFilesBtn'),
    clearProjectFilesBtn: makeElement('clearProjectFilesBtn'),
    projectContextSummary: makeElement('projectContextSummary'),
    projectContextEnabledCheckbox: makeElement('projectContextEnabledCheckbox'),
    historyPanel: makeElement('historyPanel'),
    historyContent: makeElement('historyContent'),
    historyRefreshBtn: makeElement('historyRefreshBtn'),
    historyCloseBtn: makeElement('historyCloseBtn'),
    chatThread: makeElement('chatThread'),
    terminalLogDetails: makeElement('terminalLogDetails'),
    includeTerminalCheckbox: makeElement('includeTerminalCheckbox'),
    terminalLogInput: makeElement('terminalLogInput'),
    terminalLogBadge: makeElement('terminalLogBadge'),
    messageInput: makeElement('messageInput'),
    sendBtn: makeElement('sendBtn'),
    levelCaption: makeElement('levelCaption'),
    'analysis-elapsed': makeElement('analysis-elapsed'),
  };
  const levelBtns = [
    makeElement('lvl1', { attrs: { 'data-level': 'BASIC_HINT' } }),
    makeElement('lvl2', { attrs: { 'data-level': 'DETAILED_EXPLANATION' } }),
    makeElement('lvl3', { attrs: { 'data-level': 'SOLUTION' } }),
  ];

  const postedMessages = [];
  const windowListeners = {};

  const sandbox = {
    acquireVsCodeApi: () => ({
      postMessage: (m) => postedMessages.push(JSON.parse(JSON.stringify(m))),
    }),
    document: {
      getElementById: (id) => elements[id],
      querySelectorAll: () => levelBtns,
    },
    window: {
      addEventListener: (evt, fn) => {
        windowListeners[evt] = windowListeners[evt] || [];
        windowListeners[evt].push(fn);
      },
    },
    HTMLElement: function () {},
    setTimeout,
    setInterval: () => 1,
    clearInterval: () => {},
    Date,
    Array,
    String,
    Number,
    Object,
    console,
  };

  vm.runInNewContext(match[1], sandbox);
  assert.deepEqual(postedMessages[0], { command: 'ready' });

  // Send message with includeTerminal enabled
  elements.includeTerminalCheckbox.checked = true;
  elements.terminalLogInput.value = 'KeyError: "id"';
  elements.messageInput.value = 'Fix lỗi giúp mình';
  elements.sendBtn.dispatch('click', { preventDefault: () => {} });

  assert.equal(postedMessages[1].command, 'sendMessage');
  assert.equal(postedMessages[1].includeTerminal, true);
  assert.ok(elements.chatThread.innerHTML.includes('Dừng'));
  assert.ok(elements['analysis-elapsed'].textContent.includes('Đã chờ'));

  // Simulate stateSync with XSS payload + Level 3 Code Preview + empty references
  for (const fn of windowListeners.message || []) {
    fn({
      data: {
        type: 'stateSync',
        state: {
          sessionId: 'sess-1',
          messages: [
            {
              id: 'a1',
              role: 'assistant',
              level: 'SOLUTION',
              answer: 'Kiểm tra <script>alert("xss")</script> và **điều kiện**.',
              suggestedCode: 'if x == 5:\n    pass',
              confidence: 0.82,
              analysisLimitations: ['Chưa chạy chương trình với dữ liệu kiểm thử.'],
              validation: { status: 'passed', retries: 1 },
              targetRange: {
                relative_path: 'main.py',
                start_line: 1,
                end_line: 2,
              },
              targetApplicable: true,
              findings: [
                {
                  category: 'RUNTIME',
                  error_type: 'IndexError',
                  error_location: { relative_path: 'main.py', line: 4 },
                  root_cause: '<script>alert("finding")</script>',
                  finding_status: 'CONFIRMED',
                  confidence: 0.96,
                  evidence: ['IndexError: list index out of range'],
                  sources: ['terminal_traceback'],
                },
              ],
              references: [],
              fileContext: {
                relative_path: 'main.py',
                scope_mode: 'SELECTION',
                start_line: 1,
                end_line: 2,
                document_version: 3,
              },
              timestamp: '19:45',
            },
            {
              id: 'e1',
              role: 'error',
              text: 'HTTP 503',
              retryable: true,
              timestamp: '19:46',
            },
            {
              id: 'ctx1',
              role: 'contextRequest',
              answer: 'Cần xem file liên quan.',
              requiredContext: ['src/<helper>.py'],
              powershellCommand:
                "Get-Content -Raw -LiteralPath 'C:\\project\\src\\helper.py'",
              status: 'pending',
              timestamp: '19:47',
            },
          ],
          isLoading: false,
          loadingPhase: '',
          selectedLevel: 'SOLUTION',
          includeTerminal: false,
          health: { mode: 'backend', status: 'degraded', online: true, downComponents: ['ai_engine'] },
          context: null,
        },
      },
    });
  }

  assert.ok(!elements.chatThread.innerHTML.includes('<script>alert'));
  assert.ok(elements.chatThread.innerHTML.includes('&lt;script&gt;alert'));
  assert.ok(elements.chatThread.innerHTML.includes('Code Preview'));
  assert.ok(elements.chatThread.innerHTML.includes('82%'));
  assert.ok(elements.chatThread.innerHTML.includes('Đầu ra đã qua kiểm tra schema/guardrail'));
  assert.ok(elements.chatThread.innerHTML.includes('không xác nhận code đã chạy thành công'));
  assert.ok(elements.chatThread.innerHTML.includes('Chưa chạy chương trình với dữ liệu kiểm thử.'));
  assert.ok(elements.chatThread.innerHTML.includes('Mở Diff đúng file'));
  assert.ok(elements.chatThread.innerHTML.includes('File đích: main.py (dòng 1-2)'));
  assert.ok(elements.chatThread.innerHTML.includes('Phát hiện sơ bộ (1)'));
  assert.ok(elements.chatThread.innerHTML.includes('&lt;script&gt;alert'));
  assert.ok(elements.chatThread.innerHTML.includes('IndexError'));
  assert.ok(elements.chatThread.innerHTML.includes('Thử lại'));
  assert.ok(elements.chatThread.innerHTML.includes('Cho phép một lần'));
  assert.ok(elements.chatThread.innerHTML.includes('Bỏ qua'));
  assert.ok(elements.chatThread.innerHTML.includes('src/&lt;helper&gt;.py'));
  assert.ok(elements.chatThread.innerHTML.includes('Get-Content -Raw'));
  assert.ok(!elements.chatThread.innerHTML.includes('Nguồn tham chiếu RAG'));
  assert.equal(elements.statusText.textContent, 'Cảnh báo: ai_engine');
  assert.ok(elements.statusBadge.classList.contains('degraded'));
});

test('MentorSidebarProvider applies WorkspaceEdit directly on matching version SELECTION, else opens vscode.diff', async () => {
  const appliedEdits = [];
  const executedCommands = [];
  let currentVersion = 5;

  const mockUri = { fsPath: 'd:/proj/app.py', path: '/app.py', toString: () => 'file:///d:/proj/app.py' };
  const mockDoc = {
    uri: mockUri,
    isClosed: false,
    lineCount: 10,
    get version() {
      return currentVersion;
    },
    lineAt: () => ({ text: 'print(items[5])' }),
  };

  const vscodeMock = createVscodeMock({
    window: {
      visibleTextEditors: [{ document: mockDoc }],
      tabGroups: { all: [] },
      showInformationMessage: async () => undefined,
      showWarningMessage: async () => undefined,
      showTextDocument: async () => undefined,
    },
    workspace: {
      textDocuments: [mockDoc],
      asRelativePath: () => 'app.py',
      applyEdit: async (edit) => {
        appliedEdits.push(edit);
        return true;
      },
      findFiles: async () => [mockUri],
    },
    commands: {
      executeCommand: async (...args) => {
        executedCommands.push(args);
      },
    },
  });

  const { MentorSidebarProvider } = loadTsModule('src/providers/MentorSidebarProvider.ts', {
    vscode: vscodeMock,
  });
  const { SuggestedCodeContentProvider } = loadTsModule('src/services/diffProvider.ts', {
    vscode: vscodeMock,
  });

  const provider = new MentorSidebarProvider(
    { collect: () => ({ ok: false, reason: 'NO_ACTIVE_EDITOR', message: 'none' }), getPreview: () => null },
    new MentorApiClient(() => ({ useMockMode: true, backendBaseUrl: 'http://localhost:8000' })),
    new SuggestedCodeContentProvider()
  );

  // 1. Matching version + SELECTION -> direct WorkspaceEdit
  await provider.handleWebviewMessage({
    command: 'applySuggestedCode',
    messageId: 'm1',
    suggestedCode: 'print(items[0])',
    fileContext: {
      relative_path: 'app.py',
      scope_mode: 'SELECTION',
      start_line: 2,
      end_line: 2,
      document_version: 5,
    },
  });
  assert.equal(appliedEdits.length, 1);
  assert.equal(executedCommands.length, 0);

  // 2. Version mismatch -> opens vscode.diff
  currentVersion = 6;
  await provider.handleWebviewMessage({
    command: 'applySuggestedCode',
    messageId: 'm2',
    suggestedCode: 'print(items[0])',
    fileContext: {
      relative_path: 'app.py',
      scope_mode: 'SELECTION',
      start_line: 2,
      end_line: 2,
      document_version: 5,
    },
  });
  assert.equal(appliedEdits.length, 1);
  assert.equal(executedCommands.length, 1);
  assert.equal(executedCommands[0][0], 'vscode.diff');

  // 3. ACTIVE_FILE -> opens vscode.diff
  currentVersion = 5;
  await provider.handleWebviewMessage({
    command: 'applySuggestedCode',
    messageId: 'm3',
    suggestedCode: 'print(items[0])',
    fileContext: {
      relative_path: 'app.py',
      scope_mode: 'ACTIVE_FILE',
      start_line: 1,
      end_line: 10,
      document_version: 5,
    },
  });
  assert.equal(executedCommands.length, 2);
  assert.equal(executedCommands[1][0], 'vscode.diff');
});

test('MentorSidebarProvider opens a range-aware Diff for an included cross-file target only', async () => {
  const executedCommands = [];
  const warnings = [];
  const activeUri = {
    fsPath: 'd:/proj/main.py',
    path: '/main.py',
    toString: () => 'file:///d:/proj/main.py',
  };
  const targetUri = {
    fsPath: 'd:/proj/src/average_utils.py',
    path: '/src/average_utils.py',
    toString: () => 'file:///d:/proj/src/average_utils.py',
  };
  const targetText = 'def average_positive(numbers):\n    return 10\n';
  const targetDoc = {
    uri: targetUri,
    isClosed: false,
    lineCount: 3,
    version: 1,
    eol: 1,
    getText: () => targetText,
    lineAt: () => ({ text: 'print(average_positive(numbers))' }),
  };
  const vscodeMock = createVscodeMock({
    window: {
      visibleTextEditors: [
        {
          document: {
            uri: activeUri,
            isClosed: false,
            version: 1,
            lineCount: 1,
            lineAt: () => ({ text: 'print(average_positive(numbers))' }),
          },
        },
      ],
      tabGroups: { all: [] },
      showWarningMessage: async (message) => warnings.push(message),
      showInformationMessage: async () => undefined,
      showTextDocument: async () => undefined,
    },
    workspace: {
      asRelativePath: (uri) => uri.path.replace(/^\//, ''),
      findFiles: async (path) =>
        path === 'src/average_utils.py' ? [targetUri] : [],
      openTextDocument: async () => targetDoc,
    },
    commands: {
      executeCommand: async (...args) => executedCommands.push(args),
    },
  });
  const { MentorSidebarProvider } = loadTsModule(
    'src/providers/MentorSidebarProvider.ts',
    { vscode: vscodeMock }
  );
  const { SuggestedCodeContentProvider } = loadTsModule(
    'src/services/diffProvider.ts',
    { vscode: vscodeMock }
  );
  const provider = new MentorSidebarProvider(
    { collect: () => ({ ok: false, reason: 'NO_ACTIVE_EDITOR', message: 'none' }), getPreview: () => null },
    new MentorApiClient(() => ({ useMockMode: true, backendBaseUrl: 'http://localhost:8000' })),
    new SuggestedCodeContentProvider()
  );
  provider.messages.push({
    id: 'cross',
    role: 'assistant',
    level: 'SOLUTION',
    answer: 'Sửa hàm tính trung bình.',
    suggestedCode: 'def average_positive(numbers):\n    return 15',
    findings: [],
    references: [],
    fileContext: {
      relative_path: 'main.py',
      scope_mode: 'ACTIVE_FILE',
      start_line: 1,
      end_line: 1,
      document_version: 1,
    },
    targetRange: {
      relative_path: 'src/average_utils.py',
      start_line: 1,
      end_line: 2,
    },
    targetApplicable: true,
    timestamp: 'now',
  });
  provider.suggestionTargets.set('cross', {
    range: {
      relative_path: 'src/average_utils.py',
      start_line: 1,
      end_line: 2,
    },
    allowedFiles: ['main.py', 'src/average_utils.py'],
    originalText: 'def average_positive(numbers):\n    return 10',
  });

  await provider.handleWebviewMessage({
    command: 'applySuggestedCode',
    messageId: 'cross',
    suggestedCode: 'def average_positive(numbers):\n    return 15',
  });

  assert.equal(executedCommands.length, 1);
  assert.equal(executedCommands[0][0], 'vscode.diff');
  assert.equal(executedCommands[0][1], targetUri);
  assert.ok(executedCommands[0][2].path.includes('src/average_utils.py'));
  assert.ok(executedCommands[0][3].includes('src/average_utils.py (dòng 1-2)'));
  assert.deepEqual(warnings, []);

  provider.suggestionTargets.get('cross').allowedFiles = ['main.py'];
  await provider.handleWebviewMessage({
    command: 'applySuggestedCode',
    messageId: 'cross',
    suggestedCode: 'def average_positive(numbers):\n    return 99',
  });
  assert.equal(executedCommands.length, 1);
  assert.ok(warnings[0].includes('không nằm trong các file đã gửi'));
});

test('MentorSidebarProvider resets sessionId on 404 SESSION_NOT_FOUND and cancels active request cleanly', async () => {
  const posted = [];
  const vscodeMock = createVscodeMock();
  const { MentorSidebarProvider } = loadTsModule('src/providers/MentorSidebarProvider.ts', {
    vscode: vscodeMock,
  });

  // Cancel test in Mock Mode
  const mockClient = new MentorApiClient(
    () => ({ useMockMode: true, backendBaseUrl: 'http://localhost:8000' }),
    new MockMentorService(500)
  );
  const provider = new MentorSidebarProvider(
    {
      collect: () => ({
        ok: true,
        data: {
          code: 'x = 1',
          language: 'python',
          diagnostics: [],
          file_context: {
            relative_path: 'a.py',
            scope_mode: 'SELECTION',
            start_line: 1,
            end_line: 1,
            document_version: 1,
          },
          selectionRange: null,
        },
      }),
      getPreview: () => null,
    },
    mockClient
  );
  provider.view = {
    webview: {
      postMessage: async (msg) => {
        posted.push(msg);
        return true;
      },
    },
  };

  const pendingSend = provider.handleWebviewMessage({
    command: 'sendMessage',
    message: 'Check this',
    selectedLevel: 'BASIC_HINT',
    includeTerminal: false,
  });
  await new Promise((r) => setTimeout(r, 20));
  await provider.handleWebviewMessage({ command: 'cancelRequest' });
  await pendingSend;

  const lastSync = [...posted].reverse().find((m) => m.type === 'stateSync');
  assert.equal(lastSync.state.isLoading, false);
  assert.ok(lastSync.state.messages.some((m) => m.role === 'info' && m.text.includes('Đã dừng')));

  // 404 SESSION_NOT_FOUND auto-resets sessionId
  const failingClient = new MentorApiClient(() => ({
    useMockMode: false,
    backendBaseUrl: 'http://127.0.0.1:1',
  }));
  failingClient.analyzeDebug = async () => {
    throw new ApiClientError('Session missing', 'SESSION_NOT_FOUND', 404, 'SESSION_NOT_FOUND', true);
  };
  failingClient.checkHealth = async () => ({
    mode: 'backend',
    status: 'healthy',
    online: true,
  });

  const provider2 = new MentorSidebarProvider(
    {
      collect: () => ({
        ok: true,
        data: {
          code: 'x = 1',
          language: 'python',
          diagnostics: [],
          file_context: {
            relative_path: 'a.py',
            scope_mode: 'ACTIVE_FILE',
            start_line: 1,
            end_line: 1,
            document_version: 1,
          },
          selectionRange: null,
        },
      }),
      getPreview: () => null,
    },
    failingClient
  );
  const posted2 = [];
  provider2.view = {
    webview: {
      postMessage: async (msg) => {
        posted2.push(msg);
        return true;
      },
    },
  };
  provider2.sessionId = 'expired-session-uuid';
  await provider2.handleWebviewMessage({
    command: 'sendMessage',
    message: 'Retry me',
    selectedLevel: 'BASIC_HINT',
    includeTerminal: false,
  });

  const sync2 = [...posted2].reverse().find((m) => m.type === 'stateSync');
  assert.equal(sync2.state.sessionId, null);
  const errMsg = sync2.state.messages.find((m) => m.role === 'error');
  assert.ok(errMsg && errMsg.retryable === true);
});

test('ContextCollector collects 1-indexed diagnostics with code/severity and respects autoCollectDiagnostics', () => {
  let selectionEmpty = true;
  const mockDoc = {
    uri: { fsPath: 'd:/proj/demo.py', path: '/demo.py' },
    languageId: 'python',
    version: 12,
    lineCount: 4,
    getText: (range) => (range ? 'print(x)' : 'a = 1\nb = 2\nprint(x)\nreturn a'),
  };
  const vscodeMock = createVscodeMock({
    DiagnosticSeverity: { Error: 0, Warning: 1, Information: 2, Hint: 3 },
    window: {
      activeTextEditor: {
        document: mockDoc,
        get selection() {
          return selectionEmpty
            ? { isEmpty: true }
            : {
                isEmpty: false,
                start: { line: 2, character: 0 },
                end: { line: 2, character: 8 },
              };
        },
      },
    },
    workspace: {
      asRelativePath: () => 'src/demo.py',
    },
    languages: {
      getDiagnostics: () => [
        {
          message: 'Undefined variable "x"',
          severity: 0,
          range: { start: { line: 2, character: 6 }, end: { line: 2, character: 7 } },
          code: { value: 'reportUndefinedVariable', target: {} },
          source: 'Pylance',
        },
      ],
    },
  });

  const { ContextCollector } = loadTsModule('src/services/contextCollector.ts', {
    vscode: vscodeMock,
  });
  const collector = new ContextCollector();

  const fullRes = collector.collect({ autoCollectDiagnostics: true });
  assert.equal(fullRes.ok, true);
  assert.equal(fullRes.data.file_context.scope_mode, 'ACTIVE_FILE');
  assert.equal(fullRes.data.file_context.document_version, 12);
  assert.equal(fullRes.data.diagnostics.length, 1);
  assert.deepEqual(fullRes.data.diagnostics[0], {
    message: 'Undefined variable "x"',
    severity: 'Error',
    file: 'src/demo.py',
    start_line: 3,
    start_column: 7,
    end_line: 3,
    end_column: 8,
    code: 'reportUndefinedVariable',
    source: 'Pylance',
  });

  selectionEmpty = false;
  const selRes = collector.collect({ autoCollectDiagnostics: false });
  assert.equal(selRes.ok, true);
  assert.equal(selRes.data.file_context.scope_mode, 'SELECTION');
  assert.equal(selRes.data.file_context.start_line, 3);
  assert.equal(selRes.data.file_context.end_line, 3);
  assert.deepEqual(selRes.data.diagnostics, []);
});

test('MentorSidebarProvider manages Mock Mode session history (list, load, delete) and retryLast', async () => {
  const vscodeMock = createVscodeMock();
  const { MentorSidebarProvider } = loadTsModule('src/providers/MentorSidebarProvider.ts', {
    vscode: vscodeMock,
  });

  const mockService = new MockMentorService(5);
  const client = new MentorApiClient(
    () => ({ useMockMode: true, backendBaseUrl: 'http://localhost:8000' }),
    mockService
  );
  const provider = new MentorSidebarProvider(
    {
      collect: () => ({
        ok: true,
        data: {
          code: 'items = []\nprint(items[0])',
          language: 'python',
          diagnostics: [],
          file_context: {
            relative_path: 'main.py',
            scope_mode: 'ACTIVE_FILE',
            start_line: 1,
            end_line: 2,
            document_version: 2,
          },
          selectionRange: null,
        },
      }),
      getPreview: () => null,
    },
    client
  );

  const posted = [];
  provider.view = {
    webview: {
      postMessage: async (m) => {
        posted.push(m);
        return true;
      },
    },
  };

  await provider.handleWebviewMessage({
    command: 'sendMessage',
    message: 'Tại sao IndexError?',
    selectedLevel: 'SOLUTION',
    includeTerminal: false,
  });

  await provider.handleWebviewMessage({ command: 'listSessions', limit: 20, offset: 0 });
  const histSync = [...posted].reverse().find((m) => m.type === 'historyUpdate');
  assert.equal(histSync.history.sessions.length, 1);
  const savedId = histSync.history.sessions[0].session_id;

  await provider.resetSession();
  assert.equal(provider.sessionId, null);

  await provider.handleWebviewMessage({ command: 'loadSession', sessionId: savedId });
  assert.equal(provider.sessionId, savedId);
  assert.equal(provider.messages.length, 2);
  assert.ok(provider.messages[1].suggestedCode);

  await provider.handleWebviewMessage({ command: 'deleteSession', sessionId: savedId });
  assert.equal(provider.sessionId, null);
  const histAfterDel = [...posted].reverse().find((m) => m.type === 'historyUpdate');
  assert.equal(histAfterDel.history.sessions.length, 0);
});
