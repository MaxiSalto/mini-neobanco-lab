# %% [markdown]
# # Mis consultas
# 1. Corré la celda de "Preparación" UNA vez (conecta DuckDB a las 3 bases).
# 2. Después escribí SQL en las celdas de abajo y corrélas. Podés copiar y pegar celdas.
#
# Nombres de tabla: <servicio>.public.<tabla>
#   transfers.public.transfers
#   cards.public.companies | cards.public.cards | cards.public.card_movements
#   credits.public.credit_applications | credits.public.installments

# %% Preparación
import duckdb
from labdb import SERVICIOS, secret

db = duckdb.connect()
db.execute("INSTALL postgres; LOAD postgres; SET TimeZone = 'America/Argentina/Buenos_Aires';")
for s in SERVICIOS:
    x = secret(s)
    db.execute(f"ATTACH 'host=localhost port={x['port']} dbname={x['dbname']} user={x['username']} "
               f"password={x['password']}' AS {s} (TYPE postgres, READ_ONLY)")
print("Listo: conectado a", SERVICIOS)

# %% Ejemplo: 10 transferencias
db.sql("SELECT * FROM transfers.public.transfers LIMIT 10").df()

# %% Tu consulta
db.sql("""
SELECT status, count(*) AS cantidad
FROM transfers.public.transfers
GROUP BY 1
""").df()
