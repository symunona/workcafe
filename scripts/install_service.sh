#!/usr/bin/env bash
# Write a systemd user unit for a single workcafe service.
# Usage: install_service.sh <name> [wdir]
#   <name> — unit name without .service, e.g. workcafe-api (or short name: api)
#   [wdir] — project root (default: parent of this script's dir)
set -euo pipefail

NAME="${1:-}"
WDIR="${2:-$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)}"
UNIT_DIR="$HOME/.config/systemd/user"
NODE_BIN="$HOME/.nvm/versions/node/v22.21.1/bin"
PNPM="$NODE_BIN/pnpm"
VENV="$WDIR/venv/bin/python3"
mkdir -p "$UNIT_DIR"

# Accept short names
case "$NAME" in
    db-server|api|frontend|kakao-images|naver-images|google-images|kakao-metadata|naver-metadata|pipeline)
        NAME="workcafe-$NAME" ;;
    kakao|google|osm|naver)
        NAME="workcafe-scraper-$NAME" ;;
esac

if [ ! -x "$VENV" ]; then
    echo "ERROR: venv missing at $VENV — run: just install" >&2
    exit 1
fi

write_unit() {
    echo "$2" > "$UNIT_DIR/$1.service"
    echo "  wrote $UNIT_DIR/$1.service"
}

unit_scraper() {
    local provider="$1" script
    case "$provider" in
        kakao)  script="places/scraper_kakao_v2.py" ;;
        google) script="places/scraper_google_v2.py" ;;
        osm)    script="places/scraper_osm.py" ;;
        naver)  script="places/scraper_naver.py" ;;
        *) echo "ERROR: unknown scraper provider: $provider" >&2; exit 1 ;;
    esac
    write_unit "workcafe-scraper-$provider" "[Unit]
Description=Workcafe scraper: $provider
After=network.target

[Service]
Type=simple
WorkingDirectory=$WDIR/scraper
Environment=\"PYTHONPATH=$WDIR/scraper/lib\"
ExecStart=$VENV ralph_loop.py $script
Restart=on-failure
RestartSec=10

[Install]
WantedBy=default.target"
}

unit_image_scraper() {
    local provider="$1" script
    case "$provider" in
        kakao)  script="images/scraper_kakao_images_v3.py" ;;
        naver)  script="images/scraper_naver_images_v1.py" ;;
        google) script="images/scraper_google_images_v1.py" ;;
        *) echo "ERROR: unknown image provider: $provider" >&2; exit 1 ;;
    esac
    write_unit "workcafe-$provider-images" "[Unit]
Description=Workcafe image scraper: $provider
After=workcafe-db-server.service
Requires=workcafe-db-server.service

[Service]
Type=simple
WorkingDirectory=$WDIR/scraper
Environment=\"PYTHONPATH=$WDIR/scraper/lib\"
ExecStart=$VENV $script
Restart=on-failure
RestartSec=30

[Install]
WantedBy=default.target"
}

unit_metadata_scraper() {
    local provider="$1"
    case "$provider" in
        kakao|naver) ;;
        *) echo "ERROR: unknown metadata provider: $provider" >&2; exit 1 ;;
    esac
    write_unit "workcafe-$provider-metadata" "[Unit]
Description=Workcafe metadata scraper: $provider
After=workcafe-db-server.service
Requires=workcafe-db-server.service

[Service]
Type=simple
WorkingDirectory=$WDIR/scraper
Environment=\"PYTHONPATH=$WDIR/scraper/lib\"
ExecStart=$VENV places/scraper_${provider}_metadata_v1.py
Restart=on-failure
RestartSec=60

[Install]
WantedBy=default.target"
}

case "$NAME" in
    workcafe-db-server)
        write_unit workcafe-db-server "[Unit]
Description=Workcafe DB Server (SQLite socket)
After=network.target

[Service]
Type=simple
WorkingDirectory=$WDIR/scraper
Environment=\"PYTHONPATH=$WDIR/scraper/lib\"
ExecStart=$VENV db_server.py
Restart=on-failure
RestartSec=3

[Install]
WantedBy=default.target"
        ;;
    workcafe-api)
        write_unit workcafe-api "[Unit]
Description=Workcafe API (Go :8090)
After=network.target

[Service]
Type=simple
WorkingDirectory=$WDIR/api
ExecStartPre=-/usr/bin/pkill -x workcafe-api
ExecStartPre=/snap/bin/go build -o workcafe-api .
ExecStart=$WDIR/api/workcafe-api
Restart=on-failure
RestartSec=5
KillMode=control-group

[Install]
WantedBy=default.target"
        ;;
    workcafe-frontend)
        write_unit workcafe-frontend "[Unit]
Description=Workcafe Frontend (Vite :5550)
After=workcafe-api.service

[Service]
Type=simple
WorkingDirectory=$WDIR/frontend
Environment=PATH=$NODE_BIN:/usr/local/bin:/usr/bin:/bin
ExecStart=$PNPM dev
Restart=on-failure
RestartSec=5

[Install]
WantedBy=default.target"
        ;;
    workcafe-scraper-*)    unit_scraper "${NAME#workcafe-scraper-}" ;;
    workcafe-*-images)     p="${NAME#workcafe-}"; unit_image_scraper "${p%-images}" ;;
    workcafe-*-metadata)   p="${NAME#workcafe-}"; unit_metadata_scraper "${p%-metadata}" ;;
    workcafe-pipeline)
        write_unit workcafe-pipeline "[Unit]
Description=Workcafe unified pipeline daemon (translate → merge, CPU LLM)
After=workcafe-db-server.service network.target

[Service]
Type=simple
WorkingDirectory=$WDIR
Environment=\"PYTHONPATH=$WDIR/scraper/lib\"
ExecStart=$VENV data-processing/pipeline_daemon.py --config $WDIR/data/pipeline.json
Restart=on-failure
RestartSec=10

[Install]
WantedBy=default.target"
        ;;
    *)
        echo "ERROR: unknown service: $NAME" >&2
        echo "Known: db-server api frontend kakao google osm naver {kakao,naver,google}-images {kakao,naver}-metadata pipeline" >&2
        exit 1 ;;
esac

systemctl --user daemon-reload
systemctl --user enable "$NAME" >/dev/null 2>&1 || true
echo "Enabled $NAME — start with: just service ${NAME#workcafe-} start"
