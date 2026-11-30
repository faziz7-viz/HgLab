CREATE TABLE IF NOT EXISTS diagnostic_requests (
    request_id UUID PRIMARY KEY,
    workspace_id UUID NOT NULL,
    trace_id UUID NOT NULL UNIQUE,
    status TEXT NOT NULL CHECK (status IN ('succeeded', 'failed')),
    trace_delivery_status TEXT NOT NULL CHECK (trace_delivery_status IN ('disabled', 'pending', 'submitted', 'failed')),
    created_at TIMESTAMPTZ NOT NULL,
    code TEXT,
    message TEXT NOT NULL,
    retryable BOOLEAN NOT NULL DEFAULT FALSE
);

-- Idempotent M01 upgrade for a database initialized before pending was added.
ALTER TABLE diagnostic_requests DROP CONSTRAINT IF EXISTS diagnostic_requests_trace_delivery_status_check;
ALTER TABLE diagnostic_requests ADD CONSTRAINT diagnostic_requests_trace_delivery_status_check
    CHECK (trace_delivery_status IN ('disabled', 'pending', 'submitted', 'failed'));
