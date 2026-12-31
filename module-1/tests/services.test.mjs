import assert from 'node:assert/strict';
import http from 'node:http';
import { createRequire } from 'node:module';
import test from 'node:test';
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
const { sanitizeTerminalLog, splitMessageAndTerminalLog } = loadTsModule('src/services/sanitizer.ts');
const { MockMentorService } = loadTsModule('src/services/mockMentorService.ts');
const { MentorApiClient, ApiClientError } = loadTsModule('src/services/apiClient.ts');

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

function createSampleRequest(overrides = {}) {
  return {
    request_id: '11111111-1111-4111-8111-111111111111',
    session_id: null,
    message: 'Tại sao dòng này bị lỗi?',
    code: 'items = [1, 2, 3]\nprint(items[5])',
    language: 'python',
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

  // Single-box auto-detection tests
  const pureQuestion = splitMessageAndTerminalLog('Tại sao vòng lặp bị lỗi?');
  assert.equal(pureQuestion.message, 'Tại sao vòng lặp bị lỗi?');
  assert.equal(pureQuestion.terminalLog, null);

  const pureTraceback = splitMessageAndTerminalLog(
    'Traceback (most recent call last):\n  File "a.py", line 2, in <module>\nIndexError: list index out of range'
  );
  assert.equal(pureTraceback.message, 'Phân tích lỗi từ terminal log và đoạn mã hiện tại.');
  assert.ok(pureTraceback.terminalLog && pureTraceback.terminalLog.includes('IndexError: list index out of range'));

  const mixed = splitMessageAndTerminalLog(
    'Giải thích lỗi này giúp mình\nTraceback (most recent call last):\n  File "a.py", line 2\nKeyError: "id" API_KEY=sk-1234567890abcdef1234567890'
  );
  assert.equal(mixed.message, 'Giải thích lỗi này giúp mình');
  assert.ok(mixed.terminalLog && mixed.terminalLog.includes('KeyError: "id"'));
  assert.ok(!mixed.terminalLog.includes('sk-1234567890abcdef1234567890'));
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

    assert.ok(seenHeaders.length >= 7);
    for (const h of seenHeaders) {
      assert.equal(h.clientId, expectedClientId);
      assert.equal(h.contentType, 'application/json');
    }
  } finally {
    await new Promise((resolve) => server.close(resolve));
  }
});

test('MentorApiClient enforces per-scope line limits and 512 KB payload guard', async () => {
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

  const defaultClient = new MentorApiClient(() => ({
    useMockMode: false,
    backendBaseUrl: 'http://127.0.0.1:9999',
  }));
  assert.equal(defaultClient.getMaxCodeLines(), 2000);

  // SELECTION scope keeps the 300-line cap even with the larger ACTIVE_FILE limit.
  const selectionTooLong = Array(301).fill('x = 1').join('\n');
  await assert.rejects(
    () =>
      defaultClient.analyzeDebug(
        createSampleRequest({
          code: selectionTooLong,
          file_context: {
            relative_path: 'main.py',
            scope_mode: 'SELECTION',
            start_line: 1,
            end_line: 301,
            document_version: 1,
          },
        })
      ),
    (err) =>
      err instanceof ApiClientError &&
      err.code === 'PAYLOAD_TOO_LARGE' &&
      err.message.includes('SELECTION')
  );

  const oversizedCode = 'x'.repeat(513 * 1024);
  await assert.rejects(
    () => defaultClient.analyzeDebug(createSampleRequest({ code: oversizedCode })),
    (err) =>
      err instanceof ApiClientError &&
      err.code === 'PAYLOAD_TOO_LARGE' &&
      err.message.includes('512 KB')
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
  assert.ok(!html.includes('Gửi kèm Terminal Log'));
  assert.ok(!html.includes('terminalLogDetails'));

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
    historyPanel: makeElement('historyPanel'),
    historyContent: makeElement('historyContent'),
    historyRefreshBtn: makeElement('historyRefreshBtn'),
    historyCloseBtn: makeElement('historyCloseBtn'),
    chatThread: makeElement('chatThread'),
    messageInput: makeElement('messageInput'),
    sendBtn: makeElement('sendBtn'),
    levelCaption: makeElement('levelCaption'),
  };
  const levelBtns = [
    makeElement('lvl1', { attrs: { 'data-level': 'DETAILED_EXPLANATION' } }),
    makeElement('lvl2', { attrs: { 'data-level': 'SOLUTION' } }),
  ];
  const modeBtns = [
    makeElement('mAuto', { attrs: { 'data-mode': 'AUTO' } }),
    makeElement('mStd', { attrs: { 'data-mode': 'STANDARD' } }),
    makeElement('mBiz', { attrs: { 'data-mode': 'BUSINESS_DOCS' } }),
  ];

  const postedMessages = [];
  const windowListeners = {};

  const sandbox = {
    acquireVsCodeApi: () => ({
      postMessage: (m) => postedMessages.push(JSON.parse(JSON.stringify(m))),
    }),
    document: {
      getElementById: (id) => elements[id] || (elements[id] = makeElement(id)),
      querySelectorAll: (selector) => (selector === '.mode-btn' ? modeBtns : levelBtns),
    },
    window: {
      addEventListener: (evt, fn) => {
        windowListeners[evt] = windowListeners[evt] || [];
        windowListeners[evt].push(fn);
      },
    },
    HTMLElement: function () {},
    HTMLInputElement: function () {},
    setTimeout,
    Date,
    Array,
    String,
    Number,
    Object,
    Set,
    console,
  };

  vm.runInNewContext(match[1], sandbox);
  assert.deepEqual(postedMessages[0], { command: 'ready' });

  // Send message + traceback via the single bottom input box
  elements.messageInput.value = 'Fix lỗi giúp mình\nKeyError: "id"';
  elements.sendBtn.dispatch('click', { preventDefault: () => {} });

  assert.equal(postedMessages[1].command, 'sendMessage');
  assert.equal(postedMessages[1].message, 'Fix lỗi giúp mình\nKeyError: "id"');
  assert.ok(elements.chatThread.innerHTML.includes('Dừng'));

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
  assert.ok(elements.chatThread.innerHTML.includes('Áp dụng sửa'));
  assert.ok(elements.chatThread.innerHTML.includes('Thử lại'));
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
        {
          message: '"Kiểm": Unknown word.',
          severity: 3,
          range: { start: { line: 1, character: 2 }, end: { line: 1, character: 6 } },
          source: 'cSpell',
        },
        {
          message: 'Hint noise',
          severity: 3,
          range: { start: { line: 0, character: 0 }, end: { line: 0, character: 3 } },
          source: 'IDE',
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
  const selWithOutOfRange = collector.collect({ autoCollectDiagnostics: true });
  assert.equal(selWithOutOfRange.ok, true);
  assert.equal(selWithOutOfRange.data.file_context.scope_mode, 'SELECTION');
  assert.equal(selWithOutOfRange.data.diagnostics.length, 1);

  // When SELECTION only covers lines 1-2, diagnostic at line 3 must be excluded
  const tightRangeCollector = new ContextCollector();
  const prevEditor = vscodeMock.window.activeTextEditor;
  vscodeMock.window.activeTextEditor = {
    document: mockDoc,
    selection: { isEmpty: false, start: { line: 0, character: 0 }, end: { line: 1, character: 5 } },
  };
  const tightRes = tightRangeCollector.collect({ autoCollectDiagnostics: true });
  assert.equal(tightRes.data.diagnostics.length, 0);
  assert.equal(tightRangeCollector.getPreview({ autoCollectDiagnostics: true }).error_count, 0);
  vscodeMock.window.activeTextEditor = prevEditor;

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

test('ContextCollector normalizes absolute paths from outside-workspace files to basename', () => {
  const mockDoc = {
    uri: { fsPath: 'C:\\temp\\standalone_bug.py', path: '/C:/temp/standalone_bug.py' },
    languageId: 'python',
    version: 1,
    lineCount: 1,
    getText: () => 'print(1/0)',
  };
  const vscodeMock = createVscodeMock({
    DiagnosticSeverity: { Error: 0, Warning: 1, Information: 2, Hint: 3 },
    window: {
      activeTextEditor: {
        document: mockDoc,
        selection: { isEmpty: true },
      },
    },
    workspace: {
      asRelativePath: () => 'C:\\temp\\standalone_bug.py',
    },
    languages: {
      getDiagnostics: () => [],
    },
  });

  const { ContextCollector } = loadTsModule('src/services/contextCollector.ts', {
    vscode: vscodeMock,
  });
  const collector = new ContextCollector();
  const res = collector.collect();
  assert.equal(res.ok, true);
  assert.equal(res.data.file_context.relative_path, 'standalone_bug.py');
});

test('MentorSidebarProvider defaults to Mức 1 (Giải thích lỗi) and escalates cleanly to Mức 2 (Giải pháp & Sửa) without re-running Mức 1', async () => {
  const vscodeMock = createVscodeMock();
  const { MentorSidebarProvider } = loadTsModule('src/providers/MentorSidebarProvider.ts', {
    vscode: vscodeMock,
  });

  const sentRequests = [];
  const mockClient = new MentorApiClient(() => ({
    useMockMode: true,
    backendBaseUrl: 'http://localhost:8000',
  }));
  mockClient.checkHealth = async () => ({
    mode: 'mock',
    status: 'mock',
    online: true,
  });
  mockClient.analyzeDebug = async (req) => {
    sentRequests.push(req);
    return {
      request_id: req.request_id,
      session_id: req.session_id || 'sess-escalate-2level',
      status: 'success',
      level: req.selected_level,
      answer: `Answer for ${req.selected_level}`,
      suggested_code: req.selected_level === 'SOLUTION' ? 'for i in range(len(arr)):' : null,
      references: [],
      error: null,
    };
  };

  let editorOpen = true;
  const provider = new MentorSidebarProvider(
    {
      collect: () =>
        editorOpen
          ? {
              ok: true,
              data: {
                code: 'for i in range(len(arr) + 1):\n    total += arr[i]',
                language: 'python',
                diagnostics: [],
                file_context: {
                  relative_path: 'test_loop.py',
                  scope_mode: 'SELECTION',
                  start_line: 3,
                  end_line: 4,
                  document_version: 2,
                },
                selectionRange: null,
              },
            }
          : { ok: false, reason: 'NO_ACTIVE_EDITOR', message: 'No editor' },
      getPreview: () => null,
    },
    mockClient
  );
  provider.view = {
    webview: {
      postMessage: async () => true,
    },
  };

  // Step 1: initial question + traceback sent using default Mức 1 (DETAILED_EXPLANATION)
  await provider.handleWebviewMessage({
    command: 'sendMessage',
    message: 'Tại sao vòng lặp bị IndexError?\nTraceback (most recent call last):\n  File "test_loop.py", line 4\nIndexError: list index out of range',
  });
  assert.equal(sentRequests.length, 1);
  assert.equal(sentRequests[0].selected_level, 'DETAILED_EXPLANATION');
  assert.equal(sentRequests[0].message, 'Tại sao vòng lặp bị IndexError?');
  assert.ok(sentRequests[0].terminal_log && sentRequests[0].terminal_log.includes('IndexError: list index out of range'));
  assert.equal(provider.sessionId, 'sess-escalate-2level');

  // Step 2: user closes editor / switches tab, then clicks inline SOLUTION button -> ONLY 1 request sent (no re-run of Mức 1)
  editorOpen = false;
  await provider.handleWebviewMessage({
    command: 'escalateLevel',
    targetLevel: 'SOLUTION',
    includeTerminal: false,
  });
  assert.equal(sentRequests.length, 2);
  assert.equal(sentRequests[1].session_id, 'sess-escalate-2level');
  assert.equal(sentRequests[1].selected_level, 'SOLUTION');
  assert.ok(sentRequests[1].message.includes('Tại sao vòng lặp bị IndexError?'));
  assert.equal(sentRequests[1].file_context.relative_path, 'test_loop.py');
  assert.equal(sentRequests[1].file_context.scope_mode, 'SELECTION');
  assert.equal(provider.messages.at(-1).suggestedCode, 'for i in range(len(arr)):');

  // Step 3: selecting SOLUTION tab and clicking Send with empty message after Mức 1 also escalates directly
  await provider.handleWebviewMessage({
    command: 'sendMessage',
    message: '   ',
    selectedLevel: 'SOLUTION',
    includeTerminal: false,
  });
  assert.equal(sentRequests.length, 3);
  assert.equal(sentRequests[2].selected_level, 'SOLUTION');

  // Verify HTML renders ONLY the 2 streamlined buttons (no redundant 3-level BASIC_HINT button)
  const html = provider.getHtmlForWebview({ cspSource: 'vscode-webview:' });
  assert.ok(html.includes('Mức 1<br />Giải thích lỗi'));
  assert.ok(html.includes('Mức 2<br />Giải pháp &amp; Sửa'));
  assert.ok(!html.includes('data-level="BASIC_HINT"'));
  assert.ok(html.includes('Xem giải pháp &amp; sửa code →'));
  assert.ok(html.includes('data-action="escalate-level"'));
});

test('MentorSidebarProvider allows switching from Mock Mode to live Backend when clicking status badge', async () => {
  const baseMock = createVscodeMock();
  const vscodeMock = {
    ...baseMock,
    window: {
      ...baseMock.window,
      showInformationMessage: async () => 'Kết nối Backend thật',
    },
  };
  const { MentorSidebarProvider } = loadTsModule('src/providers/MentorSidebarProvider.ts', {
    vscode: vscodeMock,
  });

  let useMockMode = true;
  const client = new MentorApiClient(() => ({
    useMockMode,
    backendBaseUrl: 'http://127.0.0.1:8000',
  }));
  client.checkHealth = async () =>
    useMockMode
      ? { mode: 'mock', status: 'mock', online: true }
      : { mode: 'backend', status: 'healthy', online: true, backendUrl: 'http://127.0.0.1:8000' };

  const postedMessages = [];
  const provider = new MentorSidebarProvider(
    { collect: () => ({ ok: false, reason: 'NO_ACTIVE_EDITOR', message: 'none' }), getPreview: () => null },
    client,
    undefined,
    undefined,
    async () => {
      useMockMode = false;
    }
  );
  provider.view = {
    webview: {
      postMessage: async (msg) => {
        postedMessages.push(msg);
        return true;
      },
    },
  };

  await provider.handleWebviewMessage({ command: 'checkHealth' });
  assert.equal(useMockMode, false);
  const lastHealthMsg = postedMessages.filter((m) => m.type === 'healthUpdate').at(-1);
  assert.ok(lastHealthMsg);
  assert.equal(lastHealthMsg.health.mode, 'backend');
  assert.equal(lastHealthMsg.health.status, 'healthy');
});

test('TerminalCaptureService records failed command output with ANSI/secret sanitization and clears on exit 0', () => {
  const { TerminalCaptureService } = loadTsModule('src/services/terminalCapture.ts', {
    vscode: createVscodeMock(),
  });
  const service = new TerminalCaptureService(false);

  const captured = service.recordExecutionResult({
    commandLine: 'python order.py',
    exitCode: 1,
    terminalName: 'PowerShell',
    rawOutput:
      '\u001b[31mTraceback (most recent call last):\u001b[0m\n' +
      '  File "order.py", line 4, in <module>\n' +
      'IndexError: list index out of range\n' +
      'API_KEY="sk-secret1234567890abcdef"',
  });
  assert.ok(captured);
  assert.equal(captured.commandLine, 'python order.py');
  assert.equal(captured.exitCode, 1);
  assert.ok(!captured.sanitizedLog.includes('\u001b'));
  assert.ok(captured.sanitizedLog.includes('[REDACTED]'));
  assert.ok(!captured.sanitizedLog.includes('sk-secret1234567890abcdef'));

  const cleared = service.recordExecutionResult({
    commandLine: 'python order.py',
    exitCode: 0,
    terminalName: 'PowerShell',
    rawOutput: 'OK',
  });
  assert.equal(cleared, null);
  assert.equal(service.getLatestError(), null);
  service.dispose();
});

test('Module 1 uploads user business docs, blocks BUSINESS_DOCS precheck without docs, and attaches TerminalCapture output', async () => {
  const vscodeMock = createVscodeMock();
  const { MentorSidebarProvider } = loadTsModule('src/providers/MentorSidebarProvider.ts', {
    vscode: vscodeMock,
  });
  const { TerminalCaptureService } = loadTsModule('src/services/terminalCapture.ts', {
    vscode: vscodeMock,
  });

  const mockService = new MockMentorService(5);
  const client = new MentorApiClient(
    () => ({ useMockMode: true, backendBaseUrl: 'http://127.0.0.1:8000' }),
    mockService
  );
  const terminalCapture = new TerminalCaptureService(false);
  terminalCapture.recordExecutionResult({
    commandLine: 'python 01_index_error.py',
    exitCode: 1,
    terminalName: 'pwsh',
    rawOutput: 'Traceback (most recent call last):\nIndexError: list index out of range',
  });

  const spyRequests = [];
  const origAnalyze = client.analyzeDebug.bind(client);
  client.analyzeDebug = async (req, signal) => {
    spyRequests.push(req);
    return origAnalyze(req, signal);
  };

  const provider = new MentorSidebarProvider(
    {
      collect: () => ({
        ok: true,
        data: {
          code: 'def calc(total):\n    return total * 0.85',
          language: 'python',
          diagnostics: [],
          file_context: {
            relative_path: 'orders.py',
            scope_mode: 'SELECTION',
            start_line: 1,
            end_line: 2,
            document_version: 1,
          },
          selectionRange: null,
        },
      }),
      getPreview: () => null,
    },
    client,
    undefined,
    undefined,
    undefined,
    terminalCapture
  );
  provider.view = {
    webview: { postMessage: async () => true },
  };
  provider.refreshTerminalCapture();

  // 1. BUSINESS_DOCS without docs -> blocked with openDocsAction=true
  await provider.handleWebviewMessage({ command: 'setAnalysisMode', analysisMode: 'BUSINESS_DOCS' });
  await provider.handleWebviewMessage({
    command: 'sendMessage',
    message: 'Kiểm tra giúp tôi',
    selectedLevel: 'BASIC_HINT',
  });
  assert.equal(provider.messages.at(-1).role, 'error');
  assert.equal(provider.messages.at(-1).openDocsAction, true);

  // 2. Upload a .md business rule doc and select it
  const uploaded = await client.uploadDocument(
    'order_business_rules.md',
    Buffer.from('# VIP Rule\nVIP discount under 1,000,000 is 10%', 'utf8')
  );
  assert.equal(uploaded.status, 'SUCCESS');
  await provider.handleWebviewMessage({ command: 'listDocuments' });
  await provider.handleWebviewMessage({
    command: 'toggleDocumentSelection',
    documentId: uploaded.document_id,
  });

  // 3. Send question again -> attaches TerminalCapture log + forwards BUSINESS_DOCS + selected_document_ids
  await provider.handleWebviewMessage({
    command: 'sendMessage',
    message: 'Hàm tính giảm giá sai chỗ nào?',
    selectedLevel: 'BASIC_HINT',
  });
  const lastReq = spyRequests.at(-1);
  assert.equal(lastReq.analysis_mode, 'BUSINESS_DOCS');
  assert.deepEqual(lastReq.selected_document_ids, [uploaded.document_id]);
  assert.ok(lastReq.terminal_log && lastReq.terminal_log.includes('IndexError'));

  const assistantMsg = provider.messages.at(-1);
  assert.equal(assistantMsg.role, 'assistant');
  assert.equal(assistantMsg.analysisMode, 'BUSINESS_DOCS');
  assert.deepEqual(assistantMsg.usedUserDocs, ['order_business_rules.md']);

  const html = provider.getHtmlForWebview({ cspSource: 'vscode-webview:' });
  assert.ok(html.includes('id="docsPanel"'));
  assert.ok(html.includes('id="terminalCaptureBar"'));
  terminalCapture.dispose();
});

test('MentorSidebarProvider avoids stale MOCK MODE startup when useMockMode=false and switches cleanly via modal & switchToBackend', async () => {
  const baseMock = createVscodeMock();
  let capturedOptions = null;
  const vscodeMock = {
    ...baseMock,
    window: {
      ...baseMock.window,
      showInformationMessage: async (_msg, options) => {
        capturedOptions = options;
        return 'Kết nối Backend thật';
      },
    },
  };
  const { MentorSidebarProvider } = loadTsModule('src/providers/MentorSidebarProvider.ts', {
    vscode: vscodeMock,
  });

  // 1. When useMockMode is false, initial HTML must NOT render MOCK MODE
  const liveClient = new MentorApiClient(() => ({
    useMockMode: false,
    backendBaseUrl: 'http://127.0.0.1:8000',
  }));
  const liveProvider = new MentorSidebarProvider(
    { collect: () => ({ ok: false, reason: 'NO_ACTIVE_EDITOR', message: 'none' }), getPreview: () => null },
    liveClient
  );
  const liveHtml = liveProvider.getHtmlForWebview({ cspSource: 'vscode-webview:' });
  assert.ok(liveHtml.includes('Đang kết nối...'));
  assert.ok(!liveHtml.includes('<span id="statusText">MOCK MODE</span>'));

  // 2. When useMockMode is true, checkHealth opens modal prompt and switchToBackend works directly
  let useMockMode = true;
  const mockThenLiveClient = new MentorApiClient(() => ({
    useMockMode,
    backendBaseUrl: 'http://127.0.0.1:8000',
  }));
  mockThenLiveClient.checkHealth = async () =>
    useMockMode
      ? { mode: 'mock', status: 'mock', online: true }
      : { mode: 'backend', status: 'healthy', online: true, backendUrl: 'http://127.0.0.1:8000' };
  mockThenLiveClient.listDocuments = async () => ({ documents: [], total: 0 });

  const posted = [];
  const switchProvider = new MentorSidebarProvider(
    { collect: () => ({ ok: false, reason: 'NO_ACTIVE_EDITOR', message: 'none' }), getPreview: () => null },
    mockThenLiveClient,
    undefined,
    undefined,
    async () => {
      useMockMode = false;
    }
  );
  switchProvider.view = {
    webview: {
      postMessage: async (msg) => {
        posted.push(msg);
        return true;
      },
    },
  };

  await switchProvider.handleWebviewMessage({ command: 'checkHealth' });
  assert.equal(capturedOptions?.modal, true);
  assert.equal(useMockMode, false);
  assert.equal(posted.filter((m) => m.type === 'healthUpdate').at(-1)?.health?.status, 'healthy');

  // Re-enable mock mode and verify direct inline switchToBackend action works with zero prompt
  useMockMode = true;
  switchProvider.syncConfigurationChanges();
  await switchProvider.handleWebviewMessage({ command: 'switchToBackend' });
  assert.equal(useMockMode, false);
  assert.equal(posted.filter((m) => m.type === 'healthUpdate').at(-1)?.health?.status, 'healthy');
});

test('ContextCollector.collectForMessage resolves explicitly mentioned workspace file when nothing is highlighted', async () => {
  const activeDoc = {
    uri: { fsPath: 'd:\\repo\\test_loop.py', path: '/d:/repo/test_loop.py', toString: () => 'file:///d:/repo/test_loop.py' },
    languageId: 'python',
    version: 1,
    lineCount: 2,
    getText: () => 'print(1)\nprint(2)\n',
  };
  const mentionedContent = [
    '# header',
    'def append_item(item, bucket=[]):',
    '    bucket.append(item)',
    '    return bucket',
    '',
    'def check_positive(value)',
    '    if value > 0',
    '        return True',
    '    return False',
  ].join('\n');
  const mentionedUri = {
    fsPath: 'd:\\repo\\python\\03_syntax_and_mutable_default.py',
    path: '/d:/repo/python/03_syntax_and_mutable_default.py',
    toString: () => 'file:///d:/repo/python/03_syntax_and_mutable_default.py',
  };
  const mentionedDoc = {
    uri: mentionedUri,
    languageId: 'python',
    version: 3,
    lineCount: 9,
    getText: () => mentionedContent,
  };

  let activeSelection = { isEmpty: true };
  const vscodeMock = createVscodeMock({
    DiagnosticSeverity: { Error: 0, Warning: 1, Information: 2, Hint: 3 },
    window: {
      activeTextEditor: {
        document: activeDoc,
        get selection() {
          return activeSelection;
        },
      },
    },
    workspace: {
      asRelativePath: (uri) =>
        uri.fsPath.includes('03_syntax_and_mutable_default.py')
          ? 'python\\03_syntax_and_mutable_default.py'
          : 'test_loop.py',
      findFiles: async (pattern) => {
        if (String(pattern).includes('03_syntax_and_mutable_default.py')) {
          return [mentionedUri];
        }
        return [];
      },
      openTextDocument: async (uri) => {
        assert.equal(uri, mentionedUri);
        return mentionedDoc;
      },
    },
    languages: {
      getDiagnostics: (uri) => {
        if (uri === mentionedUri) {
          return [
            {
              message: "Expected ':'",
              severity: 0,
              range: { start: { line: 5, character: 25 }, end: { line: 5, character: 25 } },
              source: 'Pylance',
            },
          ];
        }
        return [];
      },
    },
  });

  const { ContextCollector } = loadTsModule('src/services/contextCollector.ts', {
    vscode: vscodeMock,
  });

  const collector = new ContextCollector();
  assert.deepEqual(
    collector.extractMentionedFileCandidates('Kiểm tra toàn bộ file python/03_syntax_and_mutable_default.py giúp mình'),
    ['python/03_syntax_and_mutable_default.py']
  );

  const wholeRes = await collector.collectForMessage(
    'Kiểm tra lỗi toàn bộ file python/03_syntax_and_mutable_default.py giúp mình',
    { autoCollectDiagnostics: true }
  );
  assert.equal(wholeRes.ok, true);
  assert.equal(wholeRes.data.file_context.scope_mode, 'ACTIVE_FILE');
  assert.equal(wholeRes.data.file_context.relative_path, 'python/03_syntax_and_mutable_default.py');
  assert.equal(wholeRes.data.file_context.start_line, 1);
  assert.equal(wholeRes.data.file_context.end_line, 9);
  assert.equal(wholeRes.data.file_context.document_version, 3);
  assert.equal(wholeRes.data.code, mentionedContent);
  assert.equal(wholeRes.data.diagnostics.length, 1);
  assert.equal(wholeRes.data.diagnostics[0].start_line, 6);

  // SELECTION always takes precedence over mentioned filenames
  activeSelection = {
    isEmpty: false,
    start: { line: 0, character: 0 },
    end: { line: 0, character: 8 },
  };
  activeDoc.getText = (range) => (range ? 'print(1)' : 'print(1)\nprint(2)\n');
  const selRes = await collector.collectForMessage(
    'Xem giúp lỗi file python/03_syntax_and_mutable_default.py',
    { maxCodeLines: 300 }
  );
  assert.equal(selRes.ok, true);
  assert.equal(selRes.data.file_context.scope_mode, 'SELECTION');
  assert.equal(selRes.data.file_context.relative_path, 'test_loop.py');
});

test('MentorSidebarProvider lets user update backend port/URL when checkHealth sees Backend Offline', async () => {
  const baseMock = createVscodeMock();
  const vscodeMock = {
    ...baseMock,
    window: {
      ...baseMock.window,
      showWarningMessage: async () => 'Đổi cổng / URL Backend',
      showInputBox: async () => '8080',
    },
  };
  const { MentorSidebarProvider } = loadTsModule('src/providers/MentorSidebarProvider.ts', {
    vscode: vscodeMock,
  });

  let currentUrl = 'http://127.0.0.1:8000';
  const client = new MentorApiClient(() => ({
    useMockMode: false,
    backendBaseUrl: currentUrl,
  }));
  client.checkHealth = async () =>
    currentUrl === 'http://localhost:8080'
      ? { mode: 'backend', status: 'healthy', online: true, backendUrl: currentUrl }
      : { mode: 'backend', status: 'unhealthy', online: false, backendUrl: currentUrl };
  client.listDocuments = async () => ({ documents: [], total: 0 });

  const posted = [];
  const provider = new MentorSidebarProvider(
    { collect: () => ({ ok: false, reason: 'NO_ACTIVE_EDITOR', message: 'none' }), getPreview: () => null },
    client,
    undefined,
    undefined,
    undefined,
    undefined,
    async (nextUrl) => {
      currentUrl = nextUrl;
    }
  );
  provider.view = {
    webview: {
      postMessage: async (msg) => {
        posted.push(msg);
        return true;
      },
    },
  };

  await provider.handleWebviewMessage({ command: 'checkHealth' });
  assert.equal(currentUrl, 'http://localhost:8080');
  assert.equal(posted.filter((m) => m.type === 'healthUpdate').at(-1)?.health?.status, 'healthy');
  assert.equal(posted.filter((m) => m.type === 'healthUpdate').at(-1)?.health?.backendUrl, 'http://localhost:8080');
});

test('DAP formatter redacts secrets, enforces 20-variable limit, and caps payload size <= 3KB', () => {
  const { redactSecrets } = loadTsModule('src/services/sanitizer.ts');
  const { formatDapVariables, capDebugRuntimeState } = loadTsModule('src/services/dapFormatter.ts');

  const rawVars = [
    { name: 'scores', value: '[10, -5, -8]', type: 'list' },
    { name: 'api_key', value: 'real-key-should-hide', type: 'str' },
    { name: 'auth_header', value: 'Bearer my_secret_jwt_123456', type: 'str' },
    { name: 'note', value: 'key=gsk_supersecretkey999', type: 'str' },
  ];
  for (let i = 0; i < 30; i += 1) {
    rawVars.push({ name: `item_${i}`, value: `val_${i}_${'x'.repeat(200)}`, type: 'str' });
  }

  const formatted = formatDapVariables(rawVars, redactSecrets, 20);
  assert.equal(Object.keys(formatted).length, 20);
  assert.equal(formatted.scores, '[10, -5, -8] (list)');
  assert.equal(formatted.api_key, '[REDACTED]');
  assert.equal(formatted.auth_header, '[REDACTED]');
  assert.ok(!formatted.note.includes('gsk_supersecretkey999'));
  assert.ok(formatted.note.includes('[REDACTED]'));

  const oversized = {
    session_name: 'Python Debug',
    line: 4,
    stack_frames: Array.from({ length: 8 }, (_, idx) => ({
      name: `fn_${idx}`,
      file: 'app/main.py',
      line: idx + 1,
    })),
    variables: Object.fromEntries(
      Array.from({ length: 20 }, (_, idx) => [`v_${idx}`, 'a'.repeat(300)])
    ),
  };
  const capped = capDebugRuntimeState(oversized, 3072);
  assert.ok(Buffer.byteLength(JSON.stringify(capped), 'utf8') <= 3072);
});

test('MockMentorService & Sidebar support mistake profile, DAP runtime state, and Strict Mentor Learn-Review gate', async () => {
  const mockSvc = new MockMentorService(1);
  const client = new MentorApiClient(() => ({ useMockMode: true, backendBaseUrl: 'http://localhost:8000' }), mockSvc);

  const dapState = {
    session_name: 'Python Debugger',
    stopped_reason: 'breakpoint',
    file_path: 'test_loop.py',
    line: 4,
    variables: { arr: '[10, 20, 30] (list)', i: '3 (int)' },
  };

  const res = await client.analyzeDebug({
    request_id: '550e8400-e29b-41d4-a716-446655440701',
    session_id: null,
    message: 'Hàm sum_elements bị IndexError',
    code: 'def sum_elements(arr):\n    for i in range(len(arr) + 1):\n        total += arr[i]\n    return total',
    language: 'python',
    selected_level: 'SOLUTION',
    diagnostics: [],
    terminal_log: 'IndexError: list index out of range',
    file_context: { relative_path: 'test_loop.py', scope_mode: 'SELECTION', start_line: 1, end_line: 4, document_version: 1 },
    debug_runtime_state: dapState,
    user_hypothesis: 'Mình nghĩ i bị lặp thừa 1 lần so với len(arr).',
  });

  assert.equal(res.error_category, 'RUNTIME');
  assert.ok(res.hypothesis_feedback?.includes('Giả thuyết của bạn'));
  assert.equal(res.agent_trace?.analyzer_mode, 'mock');

  const profile = await client.getMistakeProfile(5);
  assert.equal(profile.mistakes.length, 1);
  assert.equal(profile.mistakes[0].error_category, 'RUNTIME');
  assert.equal(profile.mistakes[0].count, 1);

  const { MentorSidebarProvider } = loadTsModule('src/providers/MentorSidebarProvider.ts', {
    vscode: createVscodeMock(),
  });
  const posted = [];
  const fakeDebugContext = {
    getLatestState: () => dapState,
    captureActiveSession: async () => dapState,
    clear: () => {},
  };
  const provider = new MentorSidebarProvider(
    {
      collect: () => ({
        ok: true,
        data: {
          code: 'print(arr[i])',
          language: 'python',
          diagnostics: [],
          file_context: { relative_path: 'test_loop.py', scope_mode: 'SELECTION', start_line: 1, end_line: 2, document_version: 1 },
          selectionRange: null,
        },
      }),
      getPreview: () => null,
    },
    client,
    undefined,
    undefined,
    undefined,
    undefined,
    undefined,
    fakeDebugContext
  );
  provider.view = {
    webview: {
      postMessage: async (msg) => {
        posted.push(msg);
        return true;
      },
    },
  };

  await provider.handleWebviewMessage({ command: 'toggleStrictMentor', enabled: true });
  await provider.handleWebviewMessage({
    command: 'sendMessage',
    message: 'Sửa giúp mình',
    selectedLevel: 'SOLUTION',
    userHypothesis: 'Chỉ số i chạy đến đúng len(arr)',
  });
  const stateSyncs = posted.filter((m) => m.type === 'stateSync');
  const latestSync = stateSyncs.at(-1)?.state;
  assert.equal(latestSync?.strictMentorMode, true);
  assert.equal(latestSync?.debugCapture?.line, 4);
  assert.ok(latestSync?.messages.some((m) => m.role === 'assistant' && m.hypothesisFeedback));
});
