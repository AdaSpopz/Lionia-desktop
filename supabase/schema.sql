-- Lionia Online Sync Schema for Supabase (PostgreSQL)
-- Uses `TO authenticated` and `(select auth.uid())` per Supabase RLS best practices.

-- 1. Per-user E2E key derivation metadata (stores random salt, never the key or password)
CREATE TABLE IF NOT EXISTS public.lionia_key_meta (
    user_id UUID PRIMARY KEY REFERENCES auth.users(id) ON DELETE CASCADE,
    kdf_salt TEXT NOT NULL,
    kdf_iterations INTEGER NOT NULL DEFAULT 600000,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

ALTER TABLE public.lionia_key_meta ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS "Users can manage own key meta" ON public.lionia_key_meta;
CREATE POLICY "Users can manage own key meta"
    ON public.lionia_key_meta
    FOR ALL
    TO authenticated
    USING ((select auth.uid()) = user_id)
    WITH CHECK ((select auth.uid()) = user_id);

-- 2. End-to-End Encrypted Delta Sync Table (compatible with Desktop & Mobile)
CREATE TABLE IF NOT EXISTS public.lionia_sync_records (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    user_id UUID NOT NULL REFERENCES auth.users(id) ON DELETE CASCADE,
    entity_type TEXT NOT NULL CHECK (
        entity_type IN ('task', 'subtask', 'store_item', 'focus_session', 'settings', 'completion', 'expiration', 'purchase')
    ),
    entity_id TEXT NOT NULL,
    payload_enc TEXT NOT NULL,
    deleted BOOLEAN NOT NULL DEFAULT FALSE,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (user_id, entity_type, entity_id)
);

CREATE INDEX IF NOT EXISTS idx_lionia_sync_user_updated
    ON public.lionia_sync_records (user_id, updated_at DESC);

ALTER TABLE public.lionia_sync_records ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS "Users can read own sync records" ON public.lionia_sync_records;
CREATE POLICY "Users can read own sync records"
    ON public.lionia_sync_records
    FOR SELECT
    TO authenticated
    USING ((select auth.uid()) = user_id);

DROP POLICY IF EXISTS "Users can insert own sync records" ON public.lionia_sync_records;
CREATE POLICY "Users can insert own sync records"
    ON public.lionia_sync_records
    FOR INSERT
    TO authenticated
    WITH CHECK ((select auth.uid()) = user_id);

DROP POLICY IF EXISTS "Users can update own sync records" ON public.lionia_sync_records;
CREATE POLICY "Users can update own sync records"
    ON public.lionia_sync_records
    FOR UPDATE
    TO authenticated
    USING ((select auth.uid()) = user_id)
    WITH CHECK ((select auth.uid()) = user_id);

DROP POLICY IF EXISTS "Users can delete own sync records" ON public.lionia_sync_records;
CREATE POLICY "Users can delete own sync records"
    ON public.lionia_sync_records
    FOR DELETE
    TO authenticated
    USING ((select auth.uid()) = user_id);

-- Explicit Data API table & sequence privileges for authenticated users (RLS still enforces row ownership)
GRANT USAGE ON SCHEMA public TO authenticated;
GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE public.lionia_key_meta TO authenticated;
GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE public.lionia_sync_records TO authenticated;
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO authenticated;
