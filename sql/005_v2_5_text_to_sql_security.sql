-- V2-5C: database-enforced boundary for validated Text-to-SQL queries.
-- The password is for the synthetic local Compose environment only.

BEGIN;

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_catalog.pg_roles
        WHERE rolname = 'text2sql_view_owner'
    ) THEN
        CREATE ROLE text2sql_view_owner NOLOGIN;
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM pg_catalog.pg_roles
        WHERE rolname = 'text2sql_reader'
    ) THEN
        CREATE ROLE text2sql_reader
            LOGIN
            PASSWORD 'text2sql_reader_local';
    END IF;
END
$$;

ALTER ROLE text2sql_view_owner
    WITH NOLOGIN
    NOSUPERUSER
    NOCREATEDB
    NOCREATEROLE
    NOINHERIT
    NOREPLICATION
    NOBYPASSRLS;

ALTER ROLE text2sql_reader
    WITH LOGIN
    NOSUPERUSER
    NOCREATEDB
    NOCREATEROLE
    NOINHERIT
    NOREPLICATION
    NOBYPASSRLS
    CONNECTION LIMIT 4
    PASSWORD 'text2sql_reader_local';

ALTER ROLE text2sql_reader
    SET default_transaction_read_only TO on;
ALTER ROLE text2sql_reader
    SET statement_timeout TO '1000ms';
ALTER ROLE text2sql_reader
    SET lock_timeout TO '250ms';
ALTER ROLE text2sql_reader
    SET idle_in_transaction_session_timeout TO '5000ms';
ALTER ROLE text2sql_reader
    SET search_path TO text2sql_analytics, pg_catalog;

CREATE SCHEMA IF NOT EXISTS text2sql_analytics;
ALTER SCHEMA text2sql_analytics OWNER TO text2sql_view_owner;

REVOKE ALL ON ALL TABLES IN SCHEMA public FROM text2sql_view_owner;
REVOKE ALL ON ALL SEQUENCES IN SCHEMA public FROM text2sql_view_owner;
GRANT USAGE ON SCHEMA public TO text2sql_view_owner;
GRANT SELECT (product_id, sku, product_name, category, status)
    ON public.products TO text2sql_view_owner;
GRANT SELECT (
    order_item_id,
    order_id,
    product_id,
    quantity,
    unit_price
) ON public.order_items TO text2sql_view_owner;
GRANT SELECT (order_id, order_date, order_status)
    ON public.orders TO text2sql_view_owner;
GRANT SELECT (review_id, order_item_id, rating, review_date)
    ON public.reviews TO text2sql_view_owner;
GRANT SELECT (
    refund_id,
    order_item_id,
    refund_amount,
    refund_reason,
    refund_status,
    requested_at,
    resolved_at
) ON public.refunds TO text2sql_view_owner;

DO $$
BEGIN
    IF to_regclass('text2sql_analytics.products') IS NOT NULL THEN
        ALTER VIEW text2sql_analytics.products
            OWNER TO text2sql_view_owner;
    END IF;
    IF to_regclass('text2sql_analytics.order_lines') IS NOT NULL THEN
        ALTER VIEW text2sql_analytics.order_lines
            OWNER TO text2sql_view_owner;
    END IF;
    IF to_regclass('text2sql_analytics.reviews') IS NOT NULL THEN
        ALTER VIEW text2sql_analytics.reviews
            OWNER TO text2sql_view_owner;
    END IF;
    IF to_regclass('text2sql_analytics.refunds') IS NOT NULL THEN
        ALTER VIEW text2sql_analytics.refunds
            OWNER TO text2sql_view_owner;
    END IF;
END
$$;

SET ROLE text2sql_view_owner;

CREATE OR REPLACE VIEW text2sql_analytics.products
WITH (security_barrier = true) AS
SELECT
    product_id,
    sku,
    product_name,
    category,
    status
FROM public.products;

CREATE OR REPLACE VIEW text2sql_analytics.order_lines
WITH (security_barrier = true) AS
SELECT
    oi.order_item_id,
    oi.order_id,
    oi.product_id,
    o.order_date,
    o.order_status,
    oi.quantity,
    oi.unit_price
FROM public.order_items AS oi
JOIN public.orders AS o
    ON o.order_id = oi.order_id;

CREATE OR REPLACE VIEW text2sql_analytics.reviews
WITH (security_barrier = true) AS
SELECT
    review_id,
    order_item_id,
    rating,
    review_date
FROM public.reviews;

CREATE OR REPLACE VIEW text2sql_analytics.refunds
WITH (security_barrier = true) AS
SELECT
    refund_id,
    order_item_id,
    refund_amount,
    refund_reason,
    refund_status,
    requested_at,
    resolved_at
FROM public.refunds;

RESET ROLE;

REVOKE ALL ON SCHEMA text2sql_analytics FROM PUBLIC;
REVOKE ALL ON ALL TABLES IN SCHEMA text2sql_analytics FROM PUBLIC;
REVOKE ALL ON ALL TABLES IN SCHEMA public FROM text2sql_reader;
REVOKE ALL ON ALL SEQUENCES IN SCHEMA public FROM text2sql_reader;

GRANT CONNECT ON DATABASE ecommerce_agent TO text2sql_reader;
GRANT USAGE ON SCHEMA text2sql_analytics TO text2sql_reader;
GRANT SELECT ON ALL TABLES IN SCHEMA text2sql_analytics TO text2sql_reader;

COMMIT;
