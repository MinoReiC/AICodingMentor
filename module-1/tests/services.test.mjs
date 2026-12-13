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

const { MockMentorService } = loadTsModule('src/services/mockMentorService.ts');
const { MentorApiClient, ApiClientError } = loadTsModule('src/services/apiClient.ts');
const { MentorSidebarProvider } = loadTsModule('src/providers/MentorSidebarProvider.ts', {
  vscode: {},
});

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
        source: 'Pylance',
      },
    ],
    terminal_log: null,
    file_context: {
      relative_path: 'main.py',
      scope_mode: 'FULL_FILE',
      start_line: 1,
      end_line: 2,
    },
    use_user_docs: true,
    ...overrides,
  };
}

test('MockMentorService generates and preserves session_id and enforces 3 pedagogical levels', async () => {
  const mock = new MockMentorService(50);

  const hintRes = await mock.analyze(createSampleRequest({ selected_level: 'BASIC_HINT' }));
  assert.equal(hintRes.status, 'success');
  assert.equal(hintRes.level, 'BASIC_HINT');
  assert.ok(hintRes.session_id && hintRes.session_id.length > 10);
  assert.equal(hintRes.suggested_code, null);
  assert.deepEqual(hintRes.references, []);
  assert.equal(hintRes.error, null);

  const detailRes = await mock.analyze(
    createSampleRequest({
      session_id: hintRes.session_id,
      selected_level: 'DETAILED_EXPLANATION',
    })
  );
  assert.equal(detailRes.session_id, hintRes.session_id);
  assert.equal(detailRes.level, 'DETAILED_EXPLANATION');
  assert.equal(detailRes.suggested_code, null);
  assert.ok(detailRes.references.length >= 1);
  assert.ok(detailRes.references[0].snippet.length > 0);

  const solutionRes = await mock.analyze(
    createSampleRequest({
      session_id: hintRes.session_id,
      selected_level: 'SOLUTION',
    })
  );
  assert.equal(solutionRes.session_id, hintRes.session_id);
  assert.equal(solutionRes.level, 'SOLUTION');
  assert.equal(typeof solutionRes.suggested_code, 'string');
  assert.ok(solutionRes.suggested_code.length > 0);
  assert.ok(solutionRes.references.length >= 1);
});

test('MockMentorService simulates ~800ms default delay', async () => {
  const mock = new MockMentorService();
  const start = Date.now();
  await mock.analyze(createSampleRequest());
  const elapsed = Date.now() - start;
  assert.ok(elapsed >= 750, `Expected >=750ms delay, got ${elapsed}ms`);
});

test('MentorApiClient communicates with real REST endpoints and handles errors', async () => {
  let lastPayload = null;
  let mode = 'ok';

  const server = http.createServer((req, res) => {
    if (req.method === 'GET' && req.url === '/api/v1/health') {
      res.writeHead(200, { 'Content-Type': 'application/json' });
      res.end(JSON.stringify({ status: 'ok' }));
      return;
    }

    if (req.method === 'POST' && req.url === '/api/v1/debug/analyze') {
      let body = '';
      req.on('data', (chunk) => {
        body += chunk;
      });
      req.on('end', () => {
        lastPayload = JSON.parse(body);
        if (mode === 'http500') {
          res.writeHead(500, { 'Content-Type': 'application/json' });
          res.end(JSON.stringify({ detail: 'Internal Server Error' }));
          return;
        }
        if (mode === 'apiError') {
          res.writeHead(200, { 'Content-Type': 'application/json' });
          res.end(
            JSON.stringify({
              request_id: lastPayload.request_id,
              session_id: null,
              status: 'error',
              level: lastPayload.selected_level,
              answer: '',
              suggested_code: null,
              references: [],
              error: 'Invalid payload context',
            })
          );
          return;
        }

        res.writeHead(200, { 'Content-Type': 'application/json' });
        res.end(
          JSON.stringify({
            request_id: lastPayload.request_id,
            session_id: '22222222-2222-4222-8222-222222222222',
            status: 'success',
            level: lastPayload.selected_level,
            answer: 'Phản hồi từ backend thật',
            suggested_code: null,
            references: [],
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
    const client = new MentorApiClient(() => ({
      useMockMode: false,
      backendBaseUrl: `${baseUrl}/`,
    }));

    const health = await client.checkHealth();
    assert.equal(health.mode, 'backend');
    assert.equal(health.online, true);

    const reqPayload = createSampleRequest();
    const okRes = await client.analyzeDebug(reqPayload);
    assert.equal(okRes.answer, 'Phản hồi từ backend thật');
    assert.equal(lastPayload.terminal_log, null);
    assert.equal(lastPayload.use_user_docs, true);

    mode = 'http500';
    await assert.rejects(
      () => client.analyzeDebug(reqPayload),
      (err) => err instanceof ApiClientError && err.code === 'HTTP_ERROR' && err.statusCode === 500
    );

    mode = 'apiError';
    await assert.rejects(
      () => client.analyzeDebug(reqPayload),
      (err) => err instanceof ApiClientError && err.code === 'API_ERROR'
    );
  } finally {
    await new Promise((resolve) => server.close(resolve));
  }
});

test('MockMentorService inspects Python terminal_log tracebacks (KeyError, ZeroDivisionError, TypeError, IndexError)', async () => {
  const mock = new MockMentorService(10);

  const keyErrorTraceback = [
    'Traceback (most recent call last):',
    '  File "app.py", line 14, in load_profile',
    '    return user["email"]',
    "KeyError: 'email'",
  ].join('\n');

  const keyHint = await mock.analyze(
    createSampleRequest({
      diagnostics: [],
      terminal_log: keyErrorTraceback,
      selected_level: 'BASIC_HINT',
    })
  );
  assert.match(keyHint.answer, /dòng 14/);
  assert.match(keyHint.answer, /KeyError/);
  assert.equal(keyHint.suggested_code, null);

  const keySolution = await mock.analyze(
    createSampleRequest({
      diagnostics: [],
      terminal_log: keyErrorTraceback,
      selected_level: 'SOLUTION',
    })
  );
  assert.match(keySolution.answer, /KeyError/);
  assert.ok(keySolution.suggested_code && keySolution.suggested_code.includes('.get('));

  const zeroDivDetail = await mock.analyze(
    createSampleRequest({
      diagnostics: [],
      terminal_log: '  File "calc.py", line 9, in avg\n    return total / count\nZeroDivisionError: division by zero',
      selected_level: 'DETAILED_EXPLANATION',
    })
  );
  assert.match(zeroDivDetail.answer, /dòng 9/);
  assert.match(zeroDivDetail.answer, /ZeroDivisionError/);
  assert.equal(zeroDivDetail.suggested_code, null);

  const typeErrSolution = await mock.analyze(
    createSampleRequest({
      diagnostics: [],
      terminal_log: '  File "main.py", line 21, in greet\n    return "Age: " + age\nTypeError: can only concatenate str (not "int") to str',
      selected_level: 'SOLUTION',
    })
  );
  assert.match(typeErrSolution.answer, /dòng 21/);
  assert.match(typeErrSolution.answer, /TypeError/);
  assert.ok(typeErrSolution.suggested_code && typeErrSolution.suggested_code.length > 0);
});

test('MentorApiClient rejects payloads exceeding 95,000 bytes before sending', async () => {
  const client = new MentorApiClient(() => ({
    useMockMode: false,
    backendBaseUrl: 'http://127.0.0.1:9999',
  }));

  const oversizedCode = 'x'.repeat(96_000);
  await assert.rejects(
    () => client.analyzeDebug(createSampleRequest({ code: oversizedCode })),
    (err) => err instanceof ApiClientError && err.code === 'PAYLOAD_TOO_LARGE'
  );
});

test('MentorSidebarProvider Webview script executes send flow, markdown rendering, and CSP nonce cleanly', () => {
  const provider = new MentorSidebarProvider(
    { collect: () => ({ ok: false, reason: 'NO_ACTIVE_EDITOR', message: 'none' }), getPreview: () => null },
    new MentorApiClient(() => ({ useMockMode: true, backendBaseUrl: 'http://localhost:8000' }))
  );

  const html = provider.getHtmlForWebview({ cspSource: 'vscode-webview:' });
  assert.ok(html.includes('Content-Security-Policy'));
  assert.ok(html.includes('--vscode-button-background'));
  assert.ok(html.includes('MOCK MODE'));
  assert.ok(html.includes('Dán lỗi Terminal / Traceback (tùy chọn)'));

  const cspNonceMatch = html.match(/script-src 'nonce-([a-f0-9]+)'/);
  const scriptNonceMatch = html.match(/<script nonce="([a-f0-9]+)">/);
  assert.ok(cspNonceMatch && scriptNonceMatch);
  assert.equal(cspNonceMatch[1], scriptNonceMatch[1]);

  const match = html.match(/<script[^>]*>([\s\S]*?)<\/script>/);
  assert.ok(match, 'Expected <script> tag in Webview HTML');

  function makeElement(id, extra = {}) {
    const listeners = {};
    const classSet = new Set();
    return {
      id,
      value: '',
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
    newSessionBtn: makeElement('newSessionBtn'),
    contextBar: makeElement('contextBar'),
    chatThread: makeElement('chatThread'),
    terminalLogDetails: makeElement('terminalLogDetails'),
    terminalLogInput: makeElement('terminalLogInput'),
    terminalLogBadge: makeElement('terminalLogBadge'),
    messageInput: makeElement('messageInput'),
    sendBtn: makeElement('sendBtn'),
    levelCaption: makeElement('levelCaption'),
  };
  const levelBtns = [
    makeElement('lvl1', { attrs: { 'data-level': 'BASIC_HINT' } }),
    makeElement('lvl2', { attrs: { 'data-level': 'DETAILED_EXPLANATION' } }),
    makeElement('lvl3', { attrs: { 'data-level': 'SOLUTION' } }),
  ];

  const postedMessages = [];
  let acquireCount = 0;
  const windowListeners = {};

  const sandbox = {
    acquireVsCodeApi: () => {
      acquireCount += 1;
      if (acquireCount > 1) {
        throw new Error('acquireVsCodeApi called more than once');
      }
      return {
        postMessage: (m) => postedMessages.push(JSON.parse(JSON.stringify(m))),
      };
    },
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
    Date,
    Array,
    String,
    Number,
    Object,
    console,
  };

  vm.runInNewContext(match[1], sandbox);
  assert.equal(acquireCount, 1);
  assert.deepEqual(postedMessages[0], { command: 'ready' });

  // Simulate user typing message with **bold** and `inline` + terminalLog and clicking Send
  elements.messageInput.value = 'Vì sao **lỗi** ở `x`?';
  elements.terminalLogInput.value = 'SyntaxError: invalid syntax';
  elements.sendBtn.dispatch('click', { preventDefault: () => {} });

  assert.equal(elements.messageInput.value, '');
  assert.ok(
    elements.chatThread.innerHTML.includes(
      'Vì sao <strong>lỗi</strong> ở <code class="inline-code">x</code>?'
    ),
    'Expected optimistic user message with rendered inline markdown'
  );
  assert.ok(elements.chatThread.innerHTML.includes('Đang phân tích...'));
  assert.deepEqual(postedMessages[1], {
    command: 'sendMessage',
    message: 'Vì sao **lỗi** ở `x`?',
    selectedLevel: 'BASIC_HINT',
    terminalLog: 'SyntaxError: invalid syntax',
  });

  // Simulate stateSync response from Extension Host
  for (const fn of windowListeners.message || []) {
    fn({
      data: {
        type: 'stateSync',
        state: {
          sessionId: 'sess-1',
          messages: [
            {
              id: 'u1',
              role: 'user',
              text: 'Vì sao **lỗi** ở `x`?',
              level: 'SOLUTION',
              fileContext: { relative_path: 'main.py', scope_mode: 'FULL_FILE', start_line: 1, end_line: 5 },
              errorCount: 0,
              timestamp: '19:45',
            },
            {
              id: 'a1',
              role: 'assistant',
              level: 'SOLUTION',
              answer: '**Nguyên nhân:** dùng `=` thay vì `==`.\n```python\nif x == 5:\n    pass\n```',
              suggestedCode: 'if x == 5:\n    pass',
              references: [
                {
                  title: 'Python Docs',
                  source: 'docs.python.org',
                  programming_language: 'python',
                  snippet: 'Comparison uses ==.',
                },
              ],
              timestamp: '19:45',
            },
          ],
          isLoading: false,
          selectedLevel: 'SOLUTION',
          health: { mode: 'mock', online: true },
          context: null,
        },
      },
    });
  }

  assert.ok(elements.chatThread.innerHTML.includes('<strong>Nguyên nhân:</strong>'));
  assert.ok(elements.chatThread.innerHTML.includes('<code class="inline-code">=</code>'));
  assert.ok(elements.chatThread.innerHTML.includes('Suggested Fix'));
  assert.ok(elements.chatThread.innerHTML.includes('Tài liệu tham chiếu (1)'));
});

test('MentorSidebarProvider responds in Mock Mode even when no file is open and 0 errors exist', async () => {
  const postedToWebview = [];
  const mockApiClient = new MentorApiClient(
    () => ({ useMockMode: true, backendBaseUrl: 'http://localhost:8000' }),
    new MockMentorService(10)
  );
  const provider = new MentorSidebarProvider(
    {
      collect: () => ({
        ok: false,
        reason: 'NO_ACTIVE_EDITOR',
        message: 'Vui lòng mở một file mã nguồn.',
      }),
      getPreview: () => null,
    },
    mockApiClient
  );

  provider.view = {
    webview: {
      postMessage: async (msg) => {
        postedToWebview.push(msg);
        return true;
      },
    },
  };

  await provider.handleWebviewMessage({
    command: 'sendMessage',
    message: 'Lỗi này là gì?',
    selectedLevel: 'SOLUTION',
    terminalLog: '  File "demo.py", line 3\n    if a = 1:\nSyntaxError: invalid syntax',
  });

  const lastSync = [...postedToWebview].reverse().find((m) => m.type === 'stateSync');
  assert.ok(lastSync, 'Expected stateSync message back to Webview');
  assert.equal(lastSync.state.isLoading, false);
  assert.equal(lastSync.state.messages.length, 2);
  assert.equal(lastSync.state.messages[0].role, 'user');
  assert.equal(lastSync.state.messages[1].role, 'assistant');
  assert.match(lastSync.state.messages[1].answer, /SyntaxError/);
  assert.ok(lastSync.state.messages[1].suggestedCode);
});
