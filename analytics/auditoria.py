"""Auditoría de la Fase 8: revisa los controles como lo haría seguridad/compliance (AWS Config, Security Hub).

Cada línea es un control: OK o FALLA con el motivo. Sale con código 1 si algo falla (sirve para CI).
Uso:  .\\.venv\\Scripts\\python analytics\\auditoria.py
"""
import json
import sys
from urllib.parse import unquote

import boto3

from labdb import AWS

c = lambda servicio: boto3.client(servicio, **AWS)  # noqa: E731
fallas = []


def control(nombre: str, ok: bool, detalle: str = "") -> None:
    print(f"{'OK   ' if ok else 'FALLA'} {nombre}{'' if ok else f'  -> {detalle}'}")
    if not ok:
        fallas.append(nombre)


org = c("organizations")
root = org.list_roots()["Roots"][0]["Id"]
ous = {o["Name"] for o in org.list_organizational_units_for_parent(ParentId=root)["OrganizationalUnits"]}
control("Organización con OUs Security/Infrastructure/Workloads/Data",
        {"Security", "Infrastructure", "Workloads", "Data"} <= ous, f"hay {sorted(ous)}")
scps = {p["Name"] for p in org.list_policies(Filter="SERVICE_CONTROL_POLICY")["Policies"]}
control("SCPs de región y de CloudTrail", {"deny-fuera-de-us-east-1", "deny-apagar-cloudtrail"} <= scps, f"hay {sorted(scps)}")

s3 = c("s3")
regla = s3.get_bucket_encryption(Bucket="lab-lake")["ServerSideEncryptionConfiguration"]["Rules"][0]
control("lab-lake cifrado con KMS", regla["ApplyServerSideEncryptionByDefault"]["SSEAlgorithm"] == "aws:kms", str(regla))
bloqueo = s3.get_public_access_block(Bucket="lab-lake")["PublicAccessBlockConfiguration"]
control("lab-lake sin acceso público", all(bloqueo.values()), str(bloqueo))
control("lab-lake versionado", s3.get_bucket_versioning(Bucket="lab-lake").get("Status") == "Enabled")

kms = c("kms")
llave = kms.describe_key(KeyId="alias/lab-datos")["KeyMetadata"]["KeyId"]
control("Llave KMS con rotación", kms.get_key_rotation_status(KeyId=llave)["KeyRotationEnabled"])

ct = c("cloudtrail")
control("CloudTrail grabando", ct.get_trail_status(Name="lab-auditoria")["IsLogging"])

control("Presupuesto mensual", any(b["BudgetName"] == "mini-neobanco-mensual" for b in c("budgets").describe_budgets(
    AccountId=c("sts").get_caller_identity()["Account"]).get("Budgets", [])))

def riesgos(doc: dict) -> list[str]:
    """Reglas propias de mínimo privilegio. Hacen falta porque el Access Analyzer de floci es básico:
    no marca ni acciones inexistentes ni iam:PassRole sobre "*" (en AWS real sí)."""
    hallazgos = []
    for st in doc["Statement"]:
        if st["Effect"] != "Allow":
            continue
        acciones = [st["Action"]] if isinstance(st["Action"], str) else st["Action"]
        recursos = [st["Resource"]] if isinstance(st["Resource"], str) else st["Resource"]
        hallazgos += [f"acción comodín {a}" for a in acciones if a == "*" or a.endswith(":*")]
        if "*" in recursos:  # sobre "*" solo se toleran lecturas de descubrimiento (ej. kafka:ListClusters)
            hallazgos += [f"{a} sobre Resource *" for a in acciones
                          if not a.split(":")[-1].startswith(("List", "Get", "Describe"))]
    return hallazgos


assert riesgos({"Statement": [{"Effect": "Allow", "Action": "iam:PassRole", "Resource": "*"}]})  # la regla detecta
assert not riesgos({"Statement": [{"Effect": "Allow", "Action": "kafka:ListClusters", "Resource": "*"}]})

# Cada política de rol pasa por las reglas propias + IAM Access Analyzer.
iam, aa = c("iam"), c("accessanalyzer")
roles = [r["RoleName"] for r in iam.list_roles()["Roles"]
         if r["RoleName"].startswith("svc-") or r["RoleName"] in ("analista-datos", "databricks-uc")]
control("Roles por servicio + analista + databricks-uc", len(roles) >= 7, f"hay {roles}")
for rol in roles:
    for nombre in iam.list_role_policies(RoleName=rol)["PolicyNames"]:
        doc = iam.get_role_policy(RoleName=rol, PolicyName=nombre)["PolicyDocument"]
        doc = json.loads(unquote(doc)) if isinstance(doc, str) else doc
        hallazgos = [f"{h['findingType']}: {h['issueCode']}" for h in aa.validate_policy(
            policyDocument=json.dumps(doc), policyType="IDENTITY_POLICY")["findings"]
            if h["findingType"] in ("ERROR", "SECURITY_WARNING")] + riesgos(doc)
        control(f"Política {rol}/{nombre} válida", not hallazgos, "; ".join(hallazgos))

print(f"\n{len(fallas)} controles fallaron" if fallas else "\nTodos los controles OK")
sys.exit(1 if fallas else 0)
