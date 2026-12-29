import { randomUUID } from 'crypto';
import {
  AnalyzeDebugRequest,
  DebugAnalyzeResponse,
  DiagnosticItem,
  DocumentListResponse,
  MistakeStatItem,
  ReferenceItem,
  SessionDetailResponse,
  SessionHistoryMessage,
  SessionListResponse,
  SessionSummary,
  UserDocumentItem,
  UserMistakesResponse,
} from '../types/contract';

type IssueKind =
  | 'INDEX_OUT_OF_RANGE'
  | 'KEY_ERROR'
  | 'NULL_OR_NONE'
  | 'TYPE_ERROR'
  | 'ZERO_DIVISION'
  | 'UNDEFINED_NAME'
  | 'SYNTAX_ERROR'
  | 'GENERAL';

interface TracebackInfo {
  file: string | null;
  line: number | null;
  functionName: string | null;
  codeLine: string | null;
  exceptionMessage: string | null;
}

interface AnalysisInsight {
  kind: IssueKind;
  targetLine: number | null;
  tracebackFile: string | null;
  functionName: string | null;
  primaryError: string | null;
  errorOrigin: 'traceback' | 'diagnostic' | null;
  suspiciousLineText: string | null;
  missingKeyHint: string | null;
  isPythonTraceback: boolean;
}

interface StoredMockSession {
  session_id: string;
  title: string;
  language: string;
  status: string;
  created_at: string;
  updated_at: string;
  messages: SessionHistoryMessage[];
}

const DEFAULT_MOCK_DELAY_MS = 800;

/**
 * Local mock implementation of the Mentor Orchestrator for standalone POC testing.
 * Supports 3 pedagogical levels, AbortSignal cancellation, and in-memory session history.
 */
export class MockMentorService {
  private readonly delayMs: number;
  private readonly sessions = new Map<string, StoredMockSession>();
  private readonly documents = new Map<string, UserDocumentItem>();
  private readonly mistakes = new Map<string, MistakeStatItem>();

  constructor(delayMs: number = DEFAULT_MOCK_DELAY_MS) {
    this.delayMs = delayMs;
  }

  public async listDocuments(): Promise<DocumentListResponse> {
    return {
      documents: Array.from(this.documents.values()).sort((a, b) =>
        b.updated_at.localeCompare(a.updated_at)
      ),
    };
  }

  public async uploadDocument(
    fileName: string,
    content: Uint8Array
  ): Promise<UserDocumentItem> {
    const cleanName = fileName.split(/[\\/]/).pop() || 'document.txt';
    const ext = cleanName.split('.').pop()?.toLowerCase() ?? '';
    if (!['pdf', 'docx', 'txt', 'md'].includes(ext)) {
      throw new Error('Chỉ chấp nhận tệp định dạng .pdf, .docx, .md hoặc .txt.');
    }
    const now = new Date().toISOString();
    const doc: UserDocumentItem = {
      document_id: randomUUID(),
      scope: 'USER',
      user_id: 'mock-client',
      file_name: cleanName,
      file_type: ext as UserDocumentItem['file_type'],
      file_size_bytes: content.byteLength,
      status: 'SUCCESS',
      chunk_count: Math.max(2, Math.min(30, Math.ceil(content.byteLength / 800))),
      error_message: null,
      created_at: now,
      updated_at: now,
    };
    this.documents.set(doc.document_id, doc);
    return doc;
  }

  public async deleteDocument(documentId: string): Promise<boolean> {
    return this.documents.delete(documentId);
  }

  public async analyze(
    request: AnalyzeDebugRequest,
    signal?: AbortSignal
  ): Promise<DebugAnalyzeResponse> {
    await this.sleep(this.delayMs, signal);

    const sessionId = request.session_id ?? randomUUID();
    const requestedIds = request.selected_document_ids ?? [];
    const wantsBusinessDocs =
      request.analysis_mode === 'BUSINESS_DOCS' ||
      requestedIds.length > 0 ||
      (request.analysis_mode === 'AUTO' &&
        /tài liệu|nghiệp vụ|business|quy định|quy tắc|spec|srs/i.test(request.message));

    let usedDocItems: UserDocumentItem[] = [];
    if (request.analysis_mode !== 'STANDARD' && request.use_user_docs !== false && wantsBusinessDocs) {
      if (requestedIds.length > 0) {
        usedDocItems = requestedIds
          .map((id) => this.documents.get(id))
          .filter((d): d is UserDocumentItem => Boolean(d && d.status === 'SUCCESS'));
        if (usedDocItems.length !== requestedIds.length) {
          return {
            request_id: request.request_id,
            session_id: sessionId,
            status: 'error',
            level: request.selected_level,
            answer: '',
            suggested_code: null,
            references: [],
            error: {
              code: 'USER_DOC_INVALID',
              message: 'Tài liệu cá nhân được chọn không tồn tại hoặc không hợp lệ.',
            },
          };
        }
      } else {
        usedDocItems = Array.from(this.documents.values()).filter(
          (d) => d.status === 'SUCCESS'
        );
        if (usedDocItems.length === 0) {
          return {
            request_id: request.request_id,
            session_id: sessionId,
            status: 'error',
            level: request.selected_level,
            answer: '',
            suggested_code: null,
            references: [],
            error: {
              code: 'USER_DOCS_REQUIRED',
              message:
                'Chưa có tài liệu cá nhân RAG hợp lệ nào để kiểm tra theo nghiệp vụ. Hãy tải tài liệu lên trong mục Tài liệu trước khi gửi.',
            },
          };
        }
      }
    }

    const resolvedMode = usedDocItems.length > 0 ? 'BUSINESS_DOCS' : 'STANDARD';
    const insight = this.inspectContext(request);
    const errorCategory =
      resolvedMode === 'BUSINESS_DOCS'
        ? 'BUSINESS_RULE'
        : insight.kind === 'SYNTAX_ERROR'
          ? 'SYNTAX'
          : insight.kind === 'GENERAL'
            ? 'LOGIC'
            : 'RUNTIME';
    const hypothesisFeedback = request.user_hypothesis?.trim()
      ? 'Giả thuyết của bạn đã nhắm gần đúng khu vực lỗi; hãy đối chiếu thêm giá trị biến biên và điều kiện dừng.'
      : null;
    const agentTrace = {
      analyzer_mode: 'mock',
      nodes_executed: ['analyzer', 'mentor', 'validator'],
      retry_count: 0,
      error_category: errorCategory,
    };
    const references =
      usedDocItems.length > 0
        ? [
            ...usedDocItems.map((d) => ({
              title: d.file_name,
              source: `${d.file_name}#page=1`,
              programming_language: 'plaintext',
            })),
            ...this.buildReferences(request.language, insight.kind, insight.isPythonTraceback),
          ]
        : this.buildReferences(request.language, insight.kind, insight.isPythonTraceback);
    const usedNames = usedDocItems.map((d) => d.file_name);
    const businessNote =
      usedNames.length > 0
        ? `\n\n*(Đã đối chiếu theo tài liệu cá nhân/nghiệp vụ: **${usedNames.join(', ')}**)*`
        : '';

    let response: DebugAnalyzeResponse;
    if (request.selected_level === 'BASIC_HINT') {
      response = {
        request_id: request.request_id,
        session_id: sessionId,
        status: 'success',
        level: 'BASIC_HINT',
        answer: this.buildBasicHint(request, insight) + businessNote,
        suggested_code: null,
        references: usedNames.length > 0 ? references.slice(0, usedNames.length) : [],
        analysis_mode: resolvedMode,
        used_user_docs: usedNames,
        error_category: errorCategory,
        hypothesis_feedback: hypothesisFeedback,
        agent_trace: agentTrace,
        error: null,
      };
    } else if (request.selected_level === 'DETAILED_EXPLANATION') {
      response = {
        request_id: request.request_id,
        session_id: sessionId,
        status: 'success',
        level: 'DETAILED_EXPLANATION',
        answer: this.buildDetailedExplanation(request, insight) + businessNote,
        suggested_code: null,
        references,
        analysis_mode: resolvedMode,
        used_user_docs: usedNames,
        error_category: errorCategory,
        hypothesis_feedback: hypothesisFeedback,
        agent_trace: agentTrace,
        error: null,
      };
    } else {
      response = {
        request_id: request.request_id,
        session_id: sessionId,
        status: 'success',
        level: 'SOLUTION',
        answer: this.buildSolutionExplanation(request, insight) + businessNote,
        suggested_code: this.buildSuggestedCode(request, insight),
        references,
        analysis_mode: resolvedMode,
        used_user_docs: usedNames,
        error_category: errorCategory,
        hypothesis_feedback: hypothesisFeedback,
        agent_trace: agentTrace,
        error: null,
      };
    }

    this.recordMistakeInMemory(request.language || 'plaintext', errorCategory, insight.kind);
    this.recordTurnInMemory(request, response);
    return response;
  }

  public async getMistakeProfile(limit: number = 5): Promise<UserMistakesResponse> {
    const sorted = Array.from(this.mistakes.values())
      .sort((a, b) => b.count - a.count)
      .slice(0, limit);
    return {
      client_id: 'mock-client',
      mistakes: sorted,
      total_recorded: sorted.reduce((acc, item) => acc + item.count, 0),
      storage_backend: 'mock',
    };
  }

  public async resetMistakeProfile(): Promise<void> {
    this.mistakes.clear();
  }

  private recordMistakeInMemory(
    language: string,
    errorCategory: string,
    errorType: string
  ): void {
    const key = `${language.toLowerCase()}::${errorCategory}`;
    const prev = this.mistakes.get(key);
    const now = new Date().toISOString();
    if (prev) {
      prev.count += 1;
      prev.last_error_type = errorType;
      prev.last_seen_at = now;
    } else {
      this.mistakes.set(key, {
        language: language.toLowerCase(),
        error_category: errorCategory,
        count: 1,
        last_error_type: errorType,
        last_seen_at: now,
      });
    }
  }

  public async listSessions(
    limit: number = 20,
    offset: number = 0
  ): Promise<SessionListResponse> {
    const sorted = Array.from(this.sessions.values()).sort((a, b) =>
      b.updated_at.localeCompare(a.updated_at)
    );
    const sliced = sorted.slice(offset, offset + limit);
    const summaries: SessionSummary[] = sliced.map((s) => ({
      session_id: s.session_id,
      title: s.title,
      language: s.language,
      status: s.status,
      created_at: s.created_at,
      updated_at: s.updated_at,
      message_count: s.messages.length,
    }));

    return {
      sessions: summaries,
      total: sorted.length,
      limit,
      offset,
    };
  }

  public async getSessionDetail(sessionId: string): Promise<SessionDetailResponse | null> {
    const found = this.sessions.get(sessionId);
    if (!found) {
      return null;
    }
    return {
      session_id: found.session_id,
      title: found.title,
      language: found.language,
      status: found.status,
      created_at: found.created_at,
      updated_at: found.updated_at,
      messages: found.messages.map((m) => ({
        ...m,
        references: m.references ? m.references.map((r) => ({ ...r })) : undefined,
      })),
    };
  }

  public async deleteSession(sessionId: string): Promise<boolean> {
    return this.sessions.delete(sessionId);
  }

  private recordTurnInMemory(
    request: AnalyzeDebugRequest,
    response: DebugAnalyzeResponse
  ): void {
    const now = new Date().toISOString();
    let session = this.sessions.get(response.session_id);
    if (!session) {
      const fileName =
        request.file_context.relative_path &&
        request.file_context.relative_path !== '(chưa mở file)'
          ? request.file_context.relative_path
          : 'Debug Session';
      const titleSource = request.message.trim() || fileName;
      const title =
        titleSource.length > 60 ? `${titleSource.slice(0, 57)}...` : titleSource;
      session = {
        session_id: response.session_id,
        title,
        language: request.language || 'plaintext',
        status: 'active',
        created_at: now,
        updated_at: now,
        messages: [],
      };
      this.sessions.set(response.session_id, session);
    }

    session.updated_at = now;
    session.messages.push(
      {
        message_id: randomUUID(),
        role: 'user',
        level: request.selected_level,
        content: request.message,
        file_context: { ...request.file_context },
        created_at: now,
      },
      {
        message_id: randomUUID(),
        role: 'assistant',
        level: response.level,
        content: response.answer,
        suggested_code: response.suggested_code,
        references: response.references.map((r) => ({ ...r })),
        file_context: { ...request.file_context },
        created_at: now,
      }
    );
  }

  private parseTerminalTraceback(terminalLog: string | null): TracebackInfo | null {
    if (!terminalLog || !terminalLog.trim()) {
      return null;
    }

    const lines = terminalLog.split(/\r?\n/);
    let lastFile: string | null = null;
    let lastLine: number | null = null;
    let lastFunction: string | null = null;
    let lastCodeLine: string | null = null;

    for (let i = 0; i < lines.length; i++) {
      const frameMatch = lines[i].match(
        /File\s+"([^"]+)",\s*line\s+(\d+)(?:,\s*in\s+([^\r\n]+))?/i
      );
      if (frameMatch) {
        lastFile = frameMatch[1];
        lastLine = Number(frameMatch[2]);
        lastFunction = frameMatch[3]?.trim() || null;

        const nextLine = lines[i + 1];
        if (nextLine && /^\s+\S/.test(nextLine) && !/^\s*File\s+"/i.test(nextLine)) {
          lastCodeLine = nextLine.trim();
        }
      }
    }

    let exceptionMessage: string | null = null;
    for (let i = lines.length - 1; i >= 0; i--) {
      const trimmed = lines[i].trim();
      if (!trimmed) {
        continue;
      }
      if (/^[A-Za-z_][A-Za-z0-9_.]*(Error|Exception)\s*:/.test(trimmed)) {
        exceptionMessage = trimmed;
        break;
      }
    }

    if (!exceptionMessage && lastLine === null) {
      const firstNonEmpty = lines.map((l) => l.trim()).find((l) => l.length > 0) ?? null;
      return firstNonEmpty
        ? {
            file: null,
            line: null,
            functionName: null,
            codeLine: null,
            exceptionMessage: firstNonEmpty,
          }
        : null;
    }

    return {
      file: lastFile,
      line: lastLine,
      functionName: lastFunction,
      codeLine: lastCodeLine,
      exceptionMessage,
    };
  }

  private inspectContext(request: AnalyzeDebugRequest): AnalysisInsight {
    const firstDiag: DiagnosticItem | undefined = request.diagnostics[0];
    const traceback = this.parseTerminalTraceback(request.terminal_log);

    const combinedText = [
      traceback?.exceptionMessage ?? '',
      request.terminal_log ?? '',
      firstDiag?.message ?? '',
      request.message,
      request.code,
    ]
      .join('\n')
      .toLowerCase();

    let kind: IssueKind = 'GENERAL';
    if (
      /indexerror|index\s*out\s*of\s*(range|bounds)|list index|arrayindexoutofbounds|range\(len/.test(
        combinedText
      ) ||
      /for\s+.*<=\s*.*\.length/.test(combinedText)
    ) {
      kind = 'INDEX_OUT_OF_RANGE';
    } else if (/zerodivisionerror|zerodivision|division by zero|\/\s*0\b/.test(combinedText)) {
      kind = 'ZERO_DIVISION';
    } else if (/keyerror/.test(combinedText)) {
      kind = 'KEY_ERROR';
    } else if (/typeerror|is not assignable|incompatible types/.test(combinedText)) {
      kind = 'TYPE_ERROR';
    } else if (
      /nonetype|cannot read propert|nullpointer|is possibly ['"]?(null|undefined)|nullreference/.test(
        combinedText
      )
    ) {
      kind = 'NULL_OR_NONE';
    } else if (
      /not defined|cannot find name|unresolved|nameerror|referenceerror/.test(
        combinedText
      )
    ) {
      kind = 'UNDEFINED_NAME';
    } else if (
      /syntaxerror|unexpected token|expected ['";:\)]|indentationerror/.test(
        combinedText
      )
    ) {
      kind = 'SYNTAX_ERROR';
    }

    const targetLine = traceback?.line ?? firstDiag?.start_line ?? null;
    const primaryError = traceback?.exceptionMessage ?? firstDiag?.message ?? null;
    const errorOrigin: AnalysisInsight['errorOrigin'] = traceback?.exceptionMessage
      ? 'traceback'
      : firstDiag?.message
        ? 'diagnostic'
        : null;

    let suspiciousLineText: string | null = traceback?.codeLine ?? null;
    if (!suspiciousLineText && targetLine !== null) {
      const lines = request.code.split(/\r?\n/);
      const localIndex =
        request.file_context.scope_mode === 'SELECTION'
          ? targetLine - request.file_context.start_line
          : targetLine - 1;
      if (localIndex >= 0 && localIndex < lines.length) {
        suspiciousLineText = lines[localIndex].trim() || null;
      }
    }

    const keyMatch = (traceback?.exceptionMessage ?? request.terminal_log ?? '').match(
      /KeyError:\s*(['"]?)([^'"\r\n]+)\1/i
    );

    const isPythonTraceback = Boolean(
      (traceback?.file && traceback.file.toLowerCase().endsWith('.py')) ||
        (traceback?.exceptionMessage &&
          /(IndexError|ZeroDivisionError|KeyError|TypeError|SyntaxError|IndentationError|NameError|ValueError|AttributeError)/i.test(
            traceback.exceptionMessage
          ))
    );

    return {
      kind,
      targetLine,
      tracebackFile: traceback?.file ?? null,
      functionName: traceback?.functionName ?? null,
      primaryError,
      errorOrigin,
      suspiciousLineText,
      missingKeyHint: keyMatch ? keyMatch[2] : null,
      isPythonTraceback,
    };
  }

  private formatLocationAndError(
    request: AnalyzeDebugRequest,
    insight: AnalysisInsight
  ): { fileLabel: string; lineNote: string; errorQuote: string } {
    const effectivePath =
      request.file_context.relative_path &&
      request.file_context.relative_path !== '(chưa mở file)'
        ? request.file_context.relative_path
        : insight.tracebackFile || '(chưa mở file)';
    const fileLabel = `\`${effectivePath}\``;
    const fnNote =
      insight.functionName && insight.functionName !== '<module>'
        ? ` (trong \`${insight.functionName}\`)`
        : '';
    const lineNote = insight.targetLine
      ? ` tại **dòng ${insight.targetLine}**${fnNote}`
      : '';

    let errorQuote = '';
    if (insight.primaryError) {
      const originLabel =
        insight.errorOrigin === 'traceback'
          ? 'Traceback từ Terminal ghi nhận lỗi'
          : 'IDE đang báo lỗi';
      errorQuote = `\n\n${originLabel}: \`${insight.primaryError}\`.`;
    }

    return { fileLabel, lineNote, errorQuote };
  }

  private buildBasicHint(
    request: AnalyzeDebugRequest,
    insight: AnalysisInsight
  ): string {
    const { fileLabel, lineNote, errorQuote } = this.formatLocationAndError(request, insight);

    switch (insight.kind) {
      case 'INDEX_OUT_OF_RANGE':
        return (
          `Hãy kiểm tra lại cách bạn truy cập chỉ số (index) trong ${fileLabel}${lineNote}.${errorQuote}\n\n` +
          `**Câu hỏi gợi mở:**\n` +
          `- Độ dài thực tế của danh sách/mảng tại thời điểm chạy là bao nhiêu?\n` +
          `- Chỉ số cuối cùng hợp lệ là \`len - 1\` hay \`len\`? Bạn có đang truy cập vượt biên hoặc dùng danh sách rỗng không?`
        );
      case 'KEY_ERROR': {
        const keyLabel = insight.missingKeyHint ? `\`'${insight.missingKeyHint}'\`` : 'đang truy cập';
        return (
          `Hãy kiểm tra lại các khóa (key) thực sự có trong dictionary tại ${fileLabel}${lineNote}.${errorQuote}\n\n` +
          `**Câu hỏi gợi mở:**\n` +
          `- Dictionary tại thời điểm đó có chắc chắn chứa key ${keyLabel} không?\n` +
          `- Tên key có bị sai chính tả, khác kiểu (\`str\` vs \`int\`), hoặc chưa được khởi tạo trong dữ liệu đầu vào không?`
        );
      }
      case 'NULL_OR_NONE':
        return (
          `Hãy chú ý tới giá trị của biến/đối tượng trước khi truy cập thuộc tính hoặc gọi hàm trong ${fileLabel}${lineNote}.${errorQuote}\n\n` +
          `**Câu hỏi gợi mở:**\n` +
          `- Biến đó có thể nhận giá trị \`null\`, \`undefined\` hoặc \`None\` trong nhánh thực thi nào không?\n` +
          `- Bạn đã kiểm tra điều kiện tồn tại trước khi dùng nó chưa?`
        );
      case 'ZERO_DIVISION':
        return (
          `Hãy kiểm tra giá trị của mẫu số trong phép chia tại ${fileLabel}${lineNote}.${errorQuote}\n\n` +
          `**Câu hỏi gợi mở:**\n` +
          `- Có trường hợp nào biến chia nhận giá trị \`0\` (ví dụ: danh sách rỗng \`len == 0\` hoặc dữ liệu đầu vào bằng 0) không?`
        );
      case 'UNDEFINED_NAME':
        return (
          `Trình biên dịch/IDE không tìm thấy định danh bạn đang sử dụng trong ${fileLabel}${lineNote}.${errorQuote}\n\n` +
          `**Câu hỏi gợi mở:**\n` +
          `- Tên biến/hàm có bị gõ sai chính tả hoặc khác chữ hoa/thường không?\n` +
          `- Bạn đã khai báo hoặc \`import\` nó ở đúng phạm vi (scope) chưa?`
        );
      case 'SYNTAX_ERROR':
        return (
          `Hãy rà soát cú pháp xung quanh${lineNote || ' đoạn code đang chọn'} trong ${fileLabel}.${errorQuote}\n\n` +
          `**Câu hỏi gợi mở:**\n` +
          `- Các cặp ngoặc \`()\`, \`[]\`, \`{}\` hoặc dấu hai chấm \`:\` / dấu nháy đã đóng mở đầy đủ chưa?\n` +
          `- Thụt lề (indentation) của các khối lệnh có đồng nhất không?`
        );
      case 'TYPE_ERROR':
        return (
          `Có sự không khớp về kiểu dữ liệu trong ${fileLabel}${lineNote}.${errorQuote}\n\n` +
          `**Câu hỏi gợi mở:**\n` +
          `- Kiểu dữ liệu thực tế của từng toán hạng/tham số tại dòng này là gì (ví dụ: \`str\` với \`int\`, hoặc \`None\`)?\n` +
          `- Bạn cần ép kiểu hay kiểm tra kiểu trước khi thực hiện phép toán/gọi hàm không?`
        );
      default:
        return (
          `Mình đã xem đoạn code ${request.language} trong ${fileLabel}${lineNote} (phạm vi \`${request.file_context.scope_mode}\`: dòng ${request.file_context.start_line}–${request.file_context.end_line}).${errorQuote}\n\n` +
          `**Gợi ý bước đầu:**\n` +
          `- Hãy kiểm tra lại giá trị đầu vào và trạng thái biến ngay trước dòng xảy ra vấn đề.\n` +
          `- Nếu cần phân tích sâu hơn nguyên nhân kỹ thuật, bạn có thể chuyển sang **Level 2: Giải thích chi tiết**.`
        );
    }
  }

  private buildDetailedExplanation(
    request: AnalyzeDebugRequest,
    insight: AnalysisInsight
  ): string {
    const { fileLabel, lineNote } = this.formatLocationAndError(request, insight);
    const snippetBlock = insight.suspiciousLineText
      ? `\n\nDòng code liên quan:\n\`\`\`${request.language}\n${insight.suspiciousLineText}\n\`\`\``
      : '';
    const diagBlock = insight.primaryError
      ? `\n\n**Thông báo lỗi (${insight.errorOrigin === 'traceback' ? 'Terminal Traceback' : 'IDE Diagnostics'}):** \`${insight.primaryError}\``
      : '';

    switch (insight.kind) {
      case 'INDEX_OUT_OF_RANGE':
        return (
          `**Phân tích nguyên nhân kỹ thuật (${fileLabel}${lineNote}):**${diagBlock}${snippetBlock}\n\n` +
          `Lỗi \`IndexError\` / vượt quá phạm vi chỉ số xảy ra khi chương trình cố gắng đọc hoặc ghi phần tử tại vị trí \`index < 0\` hoặc \`index >= len(items)\`. ` +
          `Trong Python và đa số ngôn ngữ khác, phần tử đầu tiên có chỉ số \`0\` và phần tử cuối cùng là \`length - 1\`.\n\n` +
          `**Các nguyên nhân phổ biến:**\n` +
          `- Truyền chỉ số lớn hơn hoặc bằng độ dài danh sách hiện tại.\n` +
          `- Truy cập \`items[i + 1]\` ở phần tử cuối cùng của vòng lặp.\n` +
          `- Truy cập trực tiếp \`items[0]\` khi danh sách đang rỗng.`
        );
      case 'KEY_ERROR': {
        const keyDesc = insight.missingKeyHint ? `\`'${insight.missingKeyHint}'\`` : 'được yêu cầu';
        return (
          `**Phân tích nguyên nhân kỹ thuật (${fileLabel}${lineNote}):**${diagBlock}${snippetBlock}\n\n` +
          `Lỗi \`KeyError\` xảy ra trong Python khi bạn truy cập trực tiếp \`data[key]\` nhưng key ${keyDesc} không tồn tại trong dictionary tại thời điểm chạy.\n\n` +
          `**Hướng xử lý an toàn:**\n` +
          `- Dùng \`data.get(key, default_value)\` thay cho \`data[key]\` nếu key có thể vắng mặt.\n` +
          `- Hoặc kiểm tra \`if key in data:\` trước khi truy xuất.`
        );
      }
      case 'NULL_OR_NONE':
        return (
          `**Phân tích nguyên nhân kỹ thuật (${fileLabel}${lineNote}):**${diagBlock}${snippetBlock}\n\n` +
          `Biến hoặc kết quả trả về từ hàm mang giá trị rỗng (\`None\`, \`null\` hoặc \`undefined\`), nhưng code lại thực hiện truy xuất thuộc tính hoặc gọi phương thức trực tiếp trên giá trị đó.\n\n` +
          `**Cách kiểm soát an toàn:**\n` +
          `- Thêm kiểm tra guard clause (\`if value is None:\` hoặc \`if (value == null)\`) trước khi thao tác.\n` +
          `- Kiểm tra lại giá trị trả về từ hàm trước đó xem có nhánh nào trả về \`None\` ngầm định không.`
        );
      case 'ZERO_DIVISION':
        return (
          `**Phân tích nguyên nhân kỹ thuật (${fileLabel}${lineNote}):**${diagBlock}${snippetBlock}\n\n` +
          `Lỗi \`ZeroDivisionError\` xảy ra khi mẫu số của phép chia (\`/\`, \`//\`, hoặc \`%\`) có giá trị bằng \`0\`. Khi mẫu số lấy từ dữ liệu động hoặc \`len(items)\`, trường hợp dữ liệu rỗng hoặc bằng \`0\` sẽ làm chương trình dừng đột ngột.\n\n` +
          `**Hướng xử lý:** Kiểm tra \`denominator == 0\` trước khi chia và trả về giá trị mặc định hoặc thông báo lỗi phù hợp.`
        );
      case 'UNDEFINED_NAME':
        return (
          `**Phân tích nguyên nhân kỹ thuật (${fileLabel}${lineNote}):**${diagBlock}${snippetBlock}\n\n` +
          `Định danh được tham chiếu chưa tồn tại trong scope hiện tại. Nguyên nhân thường gặp là thiếu câu lệnh \`import\`, khai báo biến nằm bên trong một nhánh \`if\`/hàm khác, hoặc sai chính tả tên biến.\n\n` +
          `**Hướng xử lý:** Kiểm tra lại phần khai báo và đường dẫn import của symbol đang lỗi.`
        );
      case 'SYNTAX_ERROR':
        return (
          `**Phân tích nguyên nhân kỹ thuật (${fileLabel}${lineNote}):**${diagBlock}${snippetBlock}\n\n` +
          `Trình phân tích cú pháp (parser) không thể đọc tiếp cấu trúc câu lệnh do thiếu ký tự kết thúc, thiếu dấu đóng ngoặc, hoặc sai quy tắc thụt lề.\n\n` +
          `**Hướng xử lý:** Kiểm tra từ dòng báo lỗi ngược lên 1–2 dòng phía trên, vì lỗi thiếu ngoặc thường chỉ bị phát hiện ở dòng kế tiếp.`
        );
      case 'TYPE_ERROR':
        return (
          `**Phân tích nguyên nhân kỹ thuật (${fileLabel}${lineNote}):**${diagBlock}${snippetBlock}\n\n` +
          `Lỗi \`TypeError\` xảy ra khi toán tử hoặc hàm nhận vào giá trị có kiểu dữ liệu không tương thích (ví dụ: cộng \`str\` với \`int\`, gọi đối tượng không phải hàm, hoặc truyền \`None\` vào thao tác yêu cầu \`list\`/\`dict\`).\n\n` +
          `**Hướng xử lý:** Kiểm tra kiểu bằng \`type(...)\` / \`isinstance(...)\`, ép kiểu tường minh hoặc kiểm tra \`None\` trước khi xử lý.`
        );
      default:
        return (
          `**Giải thích chi tiết (${fileLabel}${lineNote}):**${diagBlock}${snippetBlock}\n\n` +
          `Dựa trên ngữ cảnh ngôn ngữ \`${request.language}\` (phạm vi \`${request.file_context.scope_mode}\`, dòng ${request.file_context.start_line}–${request.file_context.end_line}) ` +
          `và câu hỏi của bạn (*"${request.message.trim()}"*), lỗi nhiều khả năng xuất phát từ giả định chưa được kiểm tra về dữ liệu đầu vào hoặc luồng điều kiện.\n\n` +
          `Hãy kiểm tra:\n` +
          `- Giá trị biên (rỗng, \`0\`, \`null\`/\`None\`) của các biến chính.\n` +
          `- Kiểu dữ liệu trả về từ các hàm phụ trợ trước khi truyền tiếp.`
        );
    }
  }

  private buildSolutionExplanation(
    request: AnalyzeDebugRequest,
    insight: AnalysisInsight
  ): string {
    const detailed = this.buildDetailedExplanation(request, insight);
    const effectivePath =
      request.file_context.relative_path &&
      request.file_context.relative_path !== '(chưa mở file)'
        ? request.file_context.relative_path
        : insight.tracebackFile || 'file đang kiểm tra';
    return (
      `${detailed}\n\n` +
      `**Đề xuất sửa lỗi:** Mình đã chuẩn bị đoạn code minh họa cách khắc phục ở khung **Code Preview** bên dưới để bạn xem trước, sao chép hoặc áp dụng vào \`${effectivePath}\`.`
    );
  }

  private buildSuggestedCode(
    request: AnalyzeDebugRequest,
    insight: AnalysisInsight
  ): string {
    const lang = request.language.toLowerCase();
    const rawCode = request.code.trim();

    if (insight.kind === 'INDEX_OUT_OF_RANGE') {
      if (lang === 'python' || insight.isPythonTraceback) {
        return (
          `# Kiểm tra biên trước khi truy cập theo chỉ số\n` +
          `if 0 <= idx < len(items):\n` +
          `    value = items[idx]\n` +
          `else:\n` +
          `    value = None  # hoặc xử lý khi index ngoài phạm vi`
        );
      }
      return (
        `// Sử dụng điều kiện < length thay vì <= length và kiểm tra biên\n` +
        `for (let i = 0; i < items.length; i++) {\n` +
        `  const current = items[i];\n` +
        `  // Xử lý phần tử current an toàn\n` +
        `}`
      );
    }

    if (insight.kind === 'KEY_ERROR') {
      const keyLiteral = insight.missingKeyHint ? `'${insight.missingKeyHint}'` : `'key'`;
      return (
        `# Sử dụng .get() hoặc kiểm tra tồn tại key trước khi truy cập\n` +
        `if ${keyLiteral} in data:\n` +
        `    value = data[${keyLiteral}]\n` +
        `else:\n` +
        `    value = data.get(${keyLiteral}, None)  # giá trị mặc định an toàn`
      );
    }

    if (insight.kind === 'TYPE_ERROR') {
      if (lang === 'python' || insight.isPythonTraceback) {
        return (
          `# Kiểm tra None và chuẩn hóa kiểu dữ liệu trước khi thao tác\n` +
          `if value is None:\n` +
          `    raise ValueError("Giá trị đầu vào không được phép là None")\n` +
          `\n` +
          `# Ví dụ khi nối chuỗi hoặc cộng số:\n` +
          `result = f"{text_part}{int(number_part)}"`
        );
      }
      return (
        `// Kiểm tra kiểu dữ liệu trước khi thực hiện phép toán\n` +
        `if (typeof value !== 'number') {\n` +
        `  value = Number(value) || 0;\n` +
        `}`
      );
    }

    if (insight.kind === 'NULL_OR_NONE') {
      if (lang === 'python' || insight.isPythonTraceback) {
        return (
          `# Guard clause tránh lỗi NoneType\n` +
          `if target is None:\n` +
          `    raise ValueError("Giá trị target không được phép là None")\n` +
          `\n` +
          `result = target.strip()`
        );
      }
      return (
        `// Kiểm tra null/undefined trước khi truy cập thuộc tính\n` +
        `if (target == null) {\n` +
        `  throw new Error('target must not be null or undefined');\n` +
        `}\n` +
        `const result = target.value;`
      );
    }

    if (insight.kind === 'ZERO_DIVISION') {
      if (lang === 'python' || insight.isPythonTraceback) {
        return (
          `def safe_divide(numerator: float, denominator: float) -> float:\n` +
          `    if denominator == 0:\n` +
          `        return 0.0\n` +
          `    return numerator / denominator`
        );
      }
      return (
        `function safeDivide(numerator, denominator) {\n` +
        `  if (denominator === 0) {\n` +
        `    return 0;\n` +
        `  }\n` +
        `  return numerator / denominator;\n` +
        `}`
      );
    }

    if (insight.kind === 'SYNTAX_ERROR') {
      if (lang === 'python' || insight.isPythonTraceback) {
        return (
          `# Đảm bảo dùng == khi so sánh và đầy đủ dấu hai chấm ':' ở cuối câu lệnh điều kiện/hàm\n` +
          `if x == 5:\n` +
          `    print("Hợp lệ")`
        );
      }
      return (
        `// Kiểm tra lại dấu ngoặc (), {}, dấu chấm phẩy và toán tử so sánh == / ===\n` +
        `if (x === 5) {\n` +
        `  console.log('Valid');\n` +
        `}`
      );
    }

    if (insight.kind === 'UNDEFINED_NAME') {
      if (lang === 'python' || insight.isPythonTraceback) {
        return (
          `# Khai báo hoặc khởi tạo biến trước khi sử dụng\n` +
          `result = 0\n` +
          `print(result)`
        );
      }
      return (
        `// Khai báo biến với const/let hoặc import trước khi sử dụng\n` +
        `const result = 0;\n` +
        `console.log(result);`
      );
    }

    if (rawCode.length > 0) {
      if (lang === 'python') {
        return (
          `# Gợi ý bọc kiểm tra an toàn cho đoạn code của bạn\n` +
          `try:\n` +
          rawCode
            .split(/\r?\n/)
            .slice(0, 12)
            .map((line) => `    ${line}`)
            .join('\n') +
          `\nexcept Exception as err:\n` +
          `    print(f"Đã phát hiện lỗi: {err}")`
        );
      }
      return (
        `// Gợi ý bọc kiểm tra an toàn cho đoạn code của bạn\n` +
        `try {\n` +
        rawCode
          .split(/\r?\n/)
          .slice(0, 12)
          .map((line) => `  ${line}`)
          .join('\n') +
        `\n} catch (err) {\n` +
        `  console.error('Đã phát hiện lỗi:', err);\n` +
        `}`
      );
    }

    return '// Hãy kiểm tra lại điều kiện biên và kiểu dữ liệu đầu vào trước khi thực thi.';
  }

  private buildReferences(
    language: string,
    kind: IssueKind,
    isPythonTraceback: boolean = false
  ): ReferenceItem[] {
    const lang = language.toLowerCase();

    if (lang === 'python' || isPythonTraceback) {
      if (kind === 'INDEX_OUT_OF_RANGE') {
        return [
          {
            title: 'Python 3.12 Built-in Types — Sequence Indexing',
            source: 'docs.python.org/3/library/stdtypes.html',
            programming_language: 'python',
          },
          {
            title: 'Python Tutorial — Errors and Exceptions',
            source: 'docs.python.org/3/tutorial/errors.html',
            programming_language: 'python',
          },
        ];
      }
      if (kind === 'KEY_ERROR') {
        return [
          {
            title: 'Python 3.12 Built-in Types — Mapping Types (dict.get)',
            source: 'docs.python.org/3/library/stdtypes.html#dict.get',
            programming_language: 'python',
          },
        ];
      }
      if (kind === 'ZERO_DIVISION') {
        return [
          {
            title: 'Python 3.12 Built-in Exceptions — ZeroDivisionError',
            source: 'docs.python.org/3/library/exceptions.html#ZeroDivisionError',
            programming_language: 'python',
          },
        ];
      }
      if (kind === 'TYPE_ERROR') {
        return [
          {
            title: 'Python 3.12 Built-in Exceptions — TypeError',
            source: 'docs.python.org/3/library/exceptions.html#TypeError',
            programming_language: 'python',
          },
        ];
      }
      return [
        {
          title: 'Python 3.12 Built-in Exceptions',
          source: 'docs.python.org/3/library/exceptions.html',
          programming_language: 'python',
        },
      ];
    }

    if (lang === 'typescript' || lang === 'javascript') {
      return [
        {
          title: 'MDN Web Docs — JavaScript Error Reference',
          source: 'developer.mozilla.org/en-US/docs/Web/JavaScript/Reference/Errors',
          programming_language: lang,
        },
        {
          title: 'TypeScript Handbook — Narrowing',
          source: 'www.typescriptlang.org/docs/handbook/2/narrowing.html',
          programming_language: 'typescript',
        },
      ];
    }

    return [
      {
        title: `Guided Debugging Best Practices (${language})`,
        source: 'mentor-kb/debugging-fundamentals',
        programming_language: language,
      },
    ];
  }

  private sleep(ms: number, signal?: AbortSignal): Promise<void> {
    if (signal?.aborted) {
      const err = new Error('Aborted');
      err.name = 'AbortError';
      return Promise.reject(err);
    }

    return new Promise((resolve, reject) => {
      const timer = setTimeout(() => {
        signal?.removeEventListener('abort', onAbort);
        resolve();
      }, ms);

      const onAbort = () => {
        clearTimeout(timer);
        const err = new Error('Aborted');
        err.name = 'AbortError';
        reject(err);
      };

      signal?.addEventListener('abort', onAbort, { once: true });
    });
  }
}
