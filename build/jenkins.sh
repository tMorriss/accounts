#!/bin/bash
set -euo pipefail

cd "$(git rev-parse --show-toplevel)"
revision=$(git rev-parse HEAD)
commit_message=$(git log -1 --format=%B)
if [[ -n ${GIT_PREVIOUS_COMMIT:-} && $revision != "$GIT_PREVIOUS_COMMIT" &&
      $commit_message == *'[skip ci]'* ]]; then
    echo '[skip ci] のためデプロイをスキップします。'
    exit 0
fi

export XDG_RUNTIME_DIR="${XDG_RUNTIME_DIR:-/run/user/$(id -u)}"
config_dir="$HOME/.config/accounts"
unit_dir="$HOME/.config/containers/systemd"
units=(accounts-app.container accounts-nginx.container)
services=(accounts-app.service accounts-nginx.service)
app_image="localhost/accounts:$revision"
nginx_image="localhost/accounts-nginx:$revision"

for file in app.env nginx.conf tls/fullchain.pem tls/privkey.pem; do
    if [[ ! -r "$config_dir/$file" ]]; then
        echo "設定ファイルを読み取れません: $file" >&2
        exit 1
    fi
done
podman secret exists accounts-db-password
mkdir -p "$unit_dir"
exec 9>"$unit_dir/.accounts-deploy.lock"
flock 9

podman build -f Containerfile -t "$app_image" .
podman build -f deploy/nginx/Containerfile -t "$nginx_image" .
podman run --rm --network none --userns keep-id:uid=10001,gid=10001 \
    --cap-drop ALL --read-only \
    -v "$config_dir/nginx.conf:/etc/nginx/conf.d/default.conf:ro,z" \
    -v "$config_dir/tls:/etc/nginx/tls/accounts:ro,z" "$nginx_image" -t

backup=$(mktemp -d "$unit_dir/.accounts-rollback.XXXXXX")
for unit in "${units[@]}"; do
    if [[ -f "$unit_dir/$unit" ]]; then
        cp "$unit_dir/$unit" "$backup/$unit"
    fi
done
changed=false
finish() {
    local result=$?
    if (( result != 0 )) && [[ $changed == true ]]; then
        echo 'デプロイに失敗したため以前のQuadlet定義に戻します。' >&2
        systemctl --user stop "${services[@]}" || true
        for unit in "${units[@]}"; do
            if [[ -f "$backup/$unit" ]]; then
                cp "$backup/$unit" "$unit_dir/$unit" || return "$result"
            else
                rm -f "$unit_dir/$unit" || return "$result"
            fi
        done
        systemctl --user daemon-reload || return "$result"
        if [[ -f "$backup/accounts-nginx.container" ]]; then
            systemctl --user start "${services[@]}" || return "$result"
        fi
    fi
    rm -rf -- "$backup"
    return "$result"
}
trap finish EXIT

changed=true
sed "s|^Image=.*|Image=$app_image|" deploy/quadlet/accounts-app.container > "$unit_dir/accounts-app.container"
sed "s|^Image=.*|Image=$nginx_image|" deploy/quadlet/accounts-nginx.container > "$unit_dir/accounts-nginx.container"
systemctl --user daemon-reload
systemctl --user restart "${services[@]}"

# 実際のDB接続と、Nginxサービスの起動を確認する。
for ((attempt = 1; attempt <= 15; attempt++)); do
    if systemctl --user is-active --quiet accounts-nginx.service &&
        podman exec accounts-app accounts status >/dev/null 2>&1; then
        echo "デプロイ完了: $revision"
        exit 0
    fi
    sleep 2
done
echo 'アプリが起動確認に応答しませんでした。' >&2
exit 1
