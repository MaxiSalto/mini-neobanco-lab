"""Remediador: recibe alertas de Grafana, abre tickets con formato Jira y prende/apaga el kill switch por red.

En el banco esto sería un Workflow de Datadog (o un webhook a un servicio como este):
  Monitor dispara -> crea issue en Jira -> apaga la red con un feature flag -> chequea -> la vuelve a prender.

Reglas:
  alerta con etiqueta accion=kill_switch y rail=X -> ticket P1 + apaga la red X
  alerta con accion=ticket                         -> ticket (sin tocar nada)
  red apagada: cada 10 s chequea su salud; 3 chequeos OK seguidos -> la prende y resuelve el ticket
"""
import json
import os
import threading
import time
from datetime import datetime, timezone

import boto3
import httpx
from fastapi import FastAPI
from opentelemetry import metrics

from common import AWS, log

app = FastAPI(title="remediator")
ddb = boto3.resource("dynamodb", **AWS)
flags, incidentes = ddb.Table("lab-flags"), ddb.Table("lab-incidents")
rails = httpx.Client(base_url=os.environ["RAILS_URL"], timeout=2.0)
m_acciones = metrics.get_meter("remediator").create_counter("remediation_actions", description="Acciones automáticas")
lock = threading.Lock()  # el webhook y el chequeo de salud corren en hilos distintos
CHEQUEOS_OK_PARA_VOLVER = 3


def ahora() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def tickets() -> list[dict]:
    return sorted((json.loads(i["issue"]) for i in incidentes.scan()["Items"]), key=lambda t: int(t["key"][4:]))


def guardar(issue: dict) -> None:
    incidentes.put_item(Item={"key": issue["key"], "estado": issue["fields"]["status"]["name"],
                              "dedupe": issue["dedupe"], "issue": json.dumps(issue)})


def ticket_abierto(dedupe: str) -> dict | None:
    return next((t for t in tickets() if t["dedupe"] == dedupe and t["fields"]["status"]["name"] != "Resuelto"), None)


def comentar(issue: dict, texto: str) -> None:
    issue["fields"]["comment"].append({"author": "remediator", "created": ahora(), "body": texto})
    guardar(issue)


def abrir_ticket(alerta: dict, dedupe: str, prioridad: str) -> dict:
    """Mismo formato que la API de Jira (POST /rest/api/2/issue), así cambiar al Jira real es cambiar el destino."""
    n = len(tickets()) + 1
    labels = alerta["labels"]
    issue = {
        "key": f"OPS-{n}",
        "dedupe": dedupe,  # para no abrir 20 tickets por el mismo problema
        "fields": {
            "project": {"key": "OPS"},
            "issuetype": {"name": "Incident"},
            "priority": {"name": prioridad},
            "summary": f"[{labels.get('severidad', '?')}] {alerta['annotations'].get('summary', labels['alertname'])}",
            "description": alerta["annotations"].get("description", ""),
            "labels": ["auto-remediacion"] + ([f"rail-{labels['rail']}"] if "rail" in labels else []),
            "status": {"name": "Abierto"},
            "created": ahora(),
            "comment": [],
            "alerta": {"nombre": labels["alertname"], "desde": alerta.get("startsAt"), "grafana": alerta.get("generatorURL")},
        },
    }
    guardar(issue)
    m_acciones.add(1, {"accion": "ticket"})
    log.warning("ticket %s abierto: %s", issue["key"], issue["fields"]["summary"])
    return issue


def poner_flag(red: str, habilitada: bool, motivo: str) -> None:
    flags.put_item(Item={"flag": f"rail.{red}", "enabled": habilitada, "motivo": motivo, "actualizado": ahora()})
    m_acciones.add(1, {"accion": "habilitar_red" if habilitada else "kill_switch", "rail": red})
    log.warning("kill switch %s: red %s %s", "OFF" if habilitada else "ON", red, "habilitada" if habilitada else "CORTADA")


@app.post("/alertas")
def recibir(payload: dict):
    """Webhook de Grafana (contact point). Un payload puede traer varias alertas."""
    with lock:
        for alerta in payload.get("alerts", []):
            labels = alerta.get("labels", {})
            accion, red = labels.get("accion"), labels.get("rail")
            if accion not in ("kill_switch", "ticket"):
                continue  # p. ej. errores del propio Grafana (DatasourceError): no remediamos a ciegas
            dedupe = f"{labels['alertname']}|{red or '-'}"
            abierto = ticket_abierto(dedupe)
            if alerta["status"] == "firing":
                if abierto:
                    comentar(abierto, "La alerta sigue activa.")
                    continue
                issue = abrir_ticket(alerta, dedupe, "Highest" if accion == "kill_switch" else "High")
                if accion == "kill_switch" and red:
                    poner_flag(red, False, f"{issue['key']}: {labels['alertname']}")
                    comentar(issue, f"Kill switch activado: {red} deshabilitada. Las transferencias por {red} "
                                    "se rechazan al instante (RED_DESHABILITADA) en vez de colgarse. "
                                    f"Se re-habilita sola tras {CHEQUEOS_OK_PARA_VOLVER} chequeos de salud OK.")
            elif abierto:  # resolved
                if accion == "kill_switch":
                    comentar(abierto, "La alerta se apagó (ya no hay transferencias fallando porque la red está cortada). "
                                      "La red sigue deshabilitada hasta pasar los chequeos de salud.")
                else:
                    abierto["fields"]["status"] = {"name": "Resuelto"}
                    comentar(abierto, "La alerta se resolvió sola: ticket cerrado.")
    return {"ok": True}


def vigilar_redes() -> None:
    """Para cada red cortada, chequea su salud. Volver a habilitar es automático pero prudente: N chequeos OK."""
    oks: dict[str, int] = {}
    while True:
        time.sleep(10)
        try:
            for item in flags.scan()["Items"]:
                red = item["flag"].removeprefix("rail.")
                if item["enabled"]:
                    oks.pop(red, None)
                    continue
                try:
                    sana = rails.get(f"/{red.lower()}/health").status_code == 200
                except httpx.HTTPError:
                    sana = False
                oks[red] = oks.get(red, 0) + 1 if sana else 0
                log.info("chequeo de salud %s: %s (%d/%d)", red, "OK" if sana else "falla", oks[red], CHEQUEOS_OK_PARA_VOLVER)
                if oks[red] >= CHEQUEOS_OK_PARA_VOLVER:
                    with lock:
                        poner_flag(red, True, "chequeos de salud OK")
                        ticket = next((t for t in tickets() if t["fields"]["status"]["name"] != "Resuelto"
                                       and f"rail-{red}" in t["fields"]["labels"]), None)
                        if ticket:
                            ticket["fields"]["status"] = {"name": "Resuelto"}
                            comentar(ticket, f"{red} respondió {CHEQUEOS_OK_PARA_VOLVER} chequeos de salud seguidos: "
                                             "kill switch desactivado y ticket resuelto automáticamente. "
                                             "Pendiente humano: postmortem y conciliar las transferencias ENVIADA.")
                    oks.pop(red)
        except Exception:
            log.exception("error vigilando redes")


threading.Thread(target=vigilar_redes, daemon=True).start()


@app.get("/tickets")
def listar_tickets():
    """Como la búsqueda de Jira: GET /rest/api/2/search."""
    return {"total": len(t := tickets()), "issues": t}


@app.get("/flags")
def ver_flags():
    return flags.scan()["Items"]


@app.put("/flags/{red}")
def flag_manual(red: str, habilitada: bool):
    """El humano siempre puede intervenir a mano (por ejemplo, cortar una red preventivamente)."""
    poner_flag(red.upper(), habilitada, "manual")
    return ver_flags()


@app.get("/health")
def health():
    return {"status": "ok"}
