-- Fresh Supabase project schema for the single-kiosk prototype.
-- Run in the Supabase SQL editor; use only the server-side key on the Pi.
CREATE TABLE IF NOT EXISTS public.citizens (
    qcitizen_id text PRIMARY KEY,
    name text NOT NULL,
    balance numeric(12,2) NOT NULL DEFAULT 0 CHECK (balance >= 0)
);
CREATE TABLE IF NOT EXISTS public.machines (
    id text PRIMARY KEY,
    storage_fill_level numeric(5,1) NOT NULL DEFAULT 0,
    collection_needed boolean NOT NULL DEFAULT false,
    status text NOT NULL,
    last_ping timestamptz NOT NULL
);
CREATE TABLE IF NOT EXISTS public.kiosk_events (
    event_id text PRIMARY KEY,
    event_type text NOT NULL,
    machine_id text NOT NULL,
    created_at timestamptz NOT NULL,
    payload jsonb NOT NULL
);
CREATE TABLE IF NOT EXISTS public.transactions (
    reference_no text PRIMARY KEY,
    citizen_id text NOT NULL,
    machine_id text NOT NULL,
    bottle_category text NOT NULL,
    weight_g numeric(8,2) NOT NULL,
    unit_value numeric(12,2) NOT NULL,
    credited_amount numeric(12,2) NOT NULL,
    new_balance numeric(12,2) NOT NULL,
    timestamp timestamptz NOT NULL
);

ALTER TABLE public.citizens ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.machines ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.transactions ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.kiosk_events ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON public.citizens, public.machines, public.transactions, public.kiosk_events FROM anon, authenticated;
GRANT SELECT, INSERT, UPDATE ON public.citizens, public.machines, public.transactions, public.kiosk_events TO service_role;
