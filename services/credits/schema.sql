-- Base propia del microservicio de Créditos.
CREATE TABLE IF NOT EXISTS credit_applications (
    application_id   text PRIMARY KEY,
    customer_id      text NOT NULL,                -- mismo ID de cliente que usa Transferencias
    amount_requested numeric(18,2) NOT NULL CHECK (amount_requested > 0),
    term_months      int NOT NULL,
    score            int NOT NULL,
    status           text NOT NULL CHECK (status IN ('SOLICITADA', 'APROBADA', 'RECHAZADA', 'DESEMBOLSADA')),
    created_at       timestamptz NOT NULL,
    decided_at       timestamptz
);

CREATE TABLE IF NOT EXISTS installments (
    application_id text NOT NULL REFERENCES credit_applications,
    n              int NOT NULL,
    due_date       date NOT NULL,
    amount         numeric(18,2) NOT NULL,
    paid_at        date,
    PRIMARY KEY (application_id, n)
);
