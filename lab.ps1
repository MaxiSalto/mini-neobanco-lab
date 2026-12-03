# Uso:  .\lab.ps1 up      levanta la "nube", crea la infraestructura y carga datos
#       .\lab.ps1 down    apaga todo (floci guarda en memoria: al apagar se borra)
#       .\lab.ps1 k8s     Fase 6: pasa transfers, cards y credits a Kubernetes (después de 'up')
#       .\lab.ps1 status  qué contenedores están corriendo
param([ValidateSet('up', 'down', 'k8s', 'status')][string]$cmd = 'status')
Set-Location $PSScriptRoot
# Si la terminal se abrió antes de instalar Docker o kind, no los encuentra: recargamos el PATH del sistema.
if (-not (Get-Command docker -ErrorAction SilentlyContinue) -or -not (Get-Command kind -ErrorAction SilentlyContinue)) {
    $env:Path = [Environment]::GetEnvironmentVariable('Path', 'Machine') + ';' + [Environment]::GetEnvironmentVariable('Path', 'User')
}

switch ($cmd) {
    'up' {
        docker compose up -d floci
        docker compose run --rm tofu init -input=false
        docker compose run --rm tofu apply -auto-approve -input=false
        if ($LASTEXITCODE -ne 0) { throw "tofu apply falló: revisá el error de arriba (sin infraestructura no sigue)" }
        if (-not (Test-Path .venv)) {
            python -m venv .venv
            .\.venv\Scripts\python -m pip install -q -r requirements-lab.txt
        }
        # CDC: wal_level=logical ya lo pone el parameter group (floci 2.6 lo aplica, como RDS).
        # Falta el permiso de replicación: en RDS real es "GRANT rds_replication"; el Postgres de floci además
        # necesita el atributo REPLICATION. Lo hace rdsadmin (el superusuario que en RDS solo tiene AWS).
        foreach ($s in 'transfers', 'cards', 'credits') {
            $c = docker ps -q --filter "label=io.floci.resource-id=$s-db"
            if (-not $c) { throw "No encuentro el contenedor de la base $s-db" }
            docker exec $c psql -U rdsadmin -d $s -qc "GRANT rds_replication TO ${s}_app; ALTER ROLE ${s}_app REPLICATION" | Out-Null
            if ((docker exec $c psql -U rdsadmin -d $s -tAc 'show wal_level') -ne 'logical') { Write-Warning "$s-db: wal_level no es logical, el CDC no va a andar" }
        }
        Push-Location analytics; ..\.venv\Scripts\python seed.py; Pop-Location
        # El nombre del broker de Kafka cambia en cada corrida: Kafka Connect lo recibe por .env
        $msk = docker ps --filter name=floci-aws-msk --format '{{.Names}}'
        "KAFKA_BOOTSTRAP=${msk}:9092" | Set-Content .env
        # Recién con la infraestructura lista arrancan los microservicios, la observabilidad y el CDC.
        docker compose up -d --build
        Push-Location analytics; ..\.venv\Scripts\python cdc_conectores.py; Pop-Location
        foreach ($p in 8001, 8002, 8003, 8020) {   # esperar a que los microservicios respondan
            $n = 0
            while (-not ((curl.exe -s -m 3 "localhost:$p/health") -match 'ok') -and $n++ -lt 60) { Start-Sleep 2 }
            if ($n -ge 60) { Write-Warning "El servicio del puerto $p no responde: mirá 'docker compose logs'" }
        }
        Write-Host "`nListo. Grafana: http://localhost:3030  |  Tráfico: .\.venv\Scripts\python loadgen\run.py"
    }
    'k8s' {
        if (-not (Get-Command kind -ErrorAction SilentlyContinue)) { Write-Warning "Falta kind: winget install -e --id Kubernetes.kind (y abrí otra terminal)"; return }
        # Dejan de correr en Docker: ahora los corre Kubernetes (en los mismos puertos 8001-8003).
        docker compose rm -sf transfers cards credits
        if (-not (kind get clusters 2>$null | Select-String -Quiet '^lab$')) {
            kind create cluster --config k8s/kind.yaml
            # metrics-server mide el consumo de CPU y memoria de cada pod (kubectl top, autoscaling).
            kubectl apply -f https://github.com/kubernetes-sigs/metrics-server/releases/download/v0.7.2/components.yaml
            kubectl -n kube-system patch deployment metrics-server --type=json --patch-file k8s/metrics-server-insecure.json
        }
        # El nodo se suma a la red del lab: los pods ven floci, Kafka y Grafana (en AWS: estar en la misma VPC).
        docker network connect flujo_default lab-control-plane 2>$null
        docker compose build transfers
        kind load docker-image flujo-services:lab --name lab   # sin registry: copiamos la imagen al nodo (en AWS: ECR)
        kubectl apply -f k8s/servicios.yaml
        kubectl -n neobanco rollout restart deployment       # que tomen la imagen recién cargada
        kubectl -n neobanco rollout status deployment --timeout=180s
        kubectl -n neobanco get pods -o wide
    }
    'down' {
        if (Get-Command kind -ErrorAction SilentlyContinue) { kind delete cluster --name lab 2>$null }
        docker compose down
        Remove-Item .env -ErrorAction SilentlyContinue
        # Las bases, Kafka, etc. son contenedores que creó floci (no compose): se borran aparte.
        docker ps -aq --filter 'name=floci-aws' | ForEach-Object { docker rm -f $_ } | Out-Null
        docker volume ls -q --filter 'name=floci-aws' | ForEach-Object { docker volume rm $_ } | Out-Null
        Remove-Item infra/tofu/terraform.tfstate* -ErrorAction SilentlyContinue
    }
    'status' { docker ps --format 'table {{.Names}}\t{{.Status}}\t{{.Ports}}' }
}
