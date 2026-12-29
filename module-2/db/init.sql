CREATE TABLE IF NOT EXISTS debug_sessions (
    session_id UUID PRIMARY KEY,
    client_id VARCHAR(36) NOT NULL DEFAULT '',
    title VARCHAR(255) NOT NULL,
    language VARCHAR(50) NOT NULL DEFAULT 'plaintext',
    status VARCHAR(20) NOT NULL DEFAULT 'active',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

ALTER TABLE debug_sessions
    ADD COLUMN IF NOT EXISTS client_id VARCHAR(36) NOT NULL DEFAULT '';

CREATE INDEX IF NOT EXISTS idx_debug_sessions_client_updated
    ON debug_sessions (client_id, updated_at DESC);

CREATE TABLE IF NOT EXISTS debug_requests (
    request_id UUID PRIMARY KEY,
    session_id UUID NOT NULL REFERENCES debug_sessions(session_id) ON DELETE CASCADE,
    message TEXT NOT NULL DEFAULT '',
    code_snippet TEXT NOT NULL DEFAULT '',
    language VARCHAR(50) NOT NULL DEFAULT 'plaintext',
    selected_level VARCHAR(30) NOT NULL CHECK (selected_level IN ('BASIC_HINT', 'DETAILED_EXPLANATION', 'SOLUTION')),
    diagnostics JSONB NOT NULL DEFAULT '[]'::jsonb,
    terminal_log TEXT,
    error_category VARCHAR(50),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

ALTER TABLE debug_requests ADD COLUMN IF NOT EXISTS error_category VARCHAR(50);

CREATE TABLE IF NOT EXISTS user_mistake_stats (
    client_id VARCHAR(120) NOT NULL,
    language VARCHAR(50) NOT NULL DEFAULT 'plaintext',
    error_category VARCHAR(50) NOT NULL,
    occurrence_count INT NOT NULL DEFAULT 1,
    last_error_type VARCHAR(120),
    last_seen_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (client_id, language, error_category)
);

CREATE INDEX IF NOT EXISTS idx_user_mistake_stats_client_count
    ON user_mistake_stats(client_id, occurrence_count DESC, last_seen_at DESC);

CREATE TABLE IF NOT EXISTS debug_responses (
    response_id UUID PRIMARY KEY,
    request_id UUID NOT NULL UNIQUE REFERENCES debug_requests(request_id) ON DELETE CASCADE,
    level VARCHAR(30) NOT NULL,
    answer TEXT NOT NULL,
    suggested_code TEXT,
    refs_json JSONB NOT NULL DEFAULT '[]'::jsonb,
    status VARCHAR(20) NOT NULL DEFAULT 'success',
    latency_ms INT NOT NULL DEFAULT 0,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS conversation_messages (
    message_id UUID PRIMARY KEY,
    session_id UUID NOT NULL REFERENCES debug_sessions(session_id) ON DELETE CASCADE,
    role VARCHAR(20) NOT NULL CHECK (role IN ('user', 'assistant')),
    level VARCHAR(30),
    content TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_conversation_messages_session_time
    ON conversation_messages (session_id, created_at DESC);

CREATE TABLE IF NOT EXISTS system_audit_logs (
    log_id BIGSERIAL PRIMARY KEY,
    request_id UUID,
    service_stage VARCHAR(50) NOT NULL,
    http_status INT NOT NULL,
    error_code VARCHAR(50),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS rag_documents (
    document_id UUID PRIMARY KEY,
    scope VARCHAR(10) NOT NULL CHECK (scope IN ('USER', 'GLOBAL')),
    user_id VARCHAR(100),
    file_name VARCHAR(255) NOT NULL,
    file_type VARCHAR(10) NOT NULL CHECK (file_type IN ('pdf', 'docx', 'txt', 'md')),
    file_size_bytes BIGINT NOT NULL,
    storage_path TEXT NOT NULL,
    status VARCHAR(20) NOT NULL CHECK (status IN ('PROCESSING', 'SUCCESS', 'FAILED')),
    chunk_count INT NOT NULL DEFAULT 0,
    error_message TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

ALTER TABLE rag_documents DROP CONSTRAINT IF EXISTS rag_documents_file_type_check;
ALTER TABLE rag_documents ADD CONSTRAINT rag_documents_file_type_check CHECK (file_type IN ('pdf', 'docx', 'txt', 'md'));

CREATE INDEX IF NOT EXISTS idx_rag_documents_user_scope
    ON rag_documents (scope, user_id, created_at DESC);
