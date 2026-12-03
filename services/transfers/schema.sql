-- Base propia del microservicio de Transferencias.
-- No hay tabla de clientes: el cliente "vive" en otro sistema; acá solo guardamos su ID.
CREATE TABLE IF NOT EXISTS transfers (
    transfer_id     uuid PRIMARY KEY,
    idempotency_key text UNIQUE NOT NULL,          -- si el cliente reintenta, no se duplica la transferencia
    customer_id     text NOT NULL,
    origin_cbu      text NOT NULL,
    dest_cbu        text NOT NULL,
    amount          numeric(18,2) NOT NULL CHECK (amount > 0),
    currency        char(3) NOT NULL DEFAULT 'ARS',
    rail            text NOT NULL CHECK (rail IN ('COELSA', 'LINK')),   -- red por la que sale
    status          text NOT NULL CHECK (status IN ('INICIADA', 'ENVIADA', 'ACREDITADA', 'RECHAZADA')),
    reject_reason   text,
    created_at      timestamptz NOT NULL DEFAULT now(),
    credited_at     timestamptz
);
CREATE INDEX IF NOT EXISTS ix_transfers_created ON transfers (created_at);
