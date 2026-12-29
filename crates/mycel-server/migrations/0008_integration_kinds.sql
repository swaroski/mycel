-- A connected service is an MCP server or an API described by an OpenAPI
-- document. `base` is where such an API takes requests.
ALTER TABLE integrations ADD COLUMN kind TEXT NOT NULL DEFAULT 'mcp';
ALTER TABLE integrations ADD COLUMN base TEXT;
