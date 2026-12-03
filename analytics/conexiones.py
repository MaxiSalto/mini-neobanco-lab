"""Muestra los datos de conexión de las 3 bases y de Redshift (leídos de Secrets Manager) para pegarlos en DBeaver u otro cliente SQL.
Uso: .venv\\Scripts\\python analytics\\conexiones.py
Ojo: el puerto y la contraseña cambian cada vez que hacés `lab.ps1 up`.
"""
from labdb import SERVICIOS, secret

print(f"{'servicio':<10} {'host':<10} {'puerto':<7} {'base':<10} {'usuario':<15} contraseña")
for s in [*SERVICIOS, "redshift"]:  # redshift: el warehouse de la Fase 4
    x = secret(s)
    print(f"{s:<10} {'localhost':<10} {x['port']:<7} {x['dbname']:<10} {x['username']:<15} {x['password']}")
