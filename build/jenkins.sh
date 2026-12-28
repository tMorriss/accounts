#!/bin/bash
set +x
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
unit_dir="$HOME/.config/containers/systemd"
units=(accounts-app.container accounts-nginx.container accounts.pod)
services=(accounts-app.service accounts-nginx.service)
app_image="localhost/accounts:$revision"
nginx_image="localhost/accounts-nginx:$revision"

settings=(
    DATABASE_HOST DATABASE_PORT DATABASE_NAME DATABASE_USER DATABASE_PASSWORD
    WEBAUTHN_RP_ID WEBAUTHN_RP_NAME WEBAUTHN_ORIGINS LOG_LEVEL
)
for setting in "${settings[@]}"; do
    if [[ -z "${!setting:-}" ]]; then
        echo "必須の環境変数がありません: $setting" >&2
        exit 1
    fi
done
SESSION_ABSOLUTE_TTL_SECONDS="${SESSION_ABSOLUTE_TTL_SECONDS:-2592000}"
settings+=(SESSION_ABSOLUTE_TTL_SECONDS)
if [[ -n "${COOKIE_DOMAIN:-}" ]]; then
    settings+=(COOKIE_DOMAIN)
fi

mkdir -p "$unit_dir"
exec 9>"$unit_dir/.accounts-deploy.lock"
flock 9

podman build -f Containerfile -t "$app_image" .
podman build -f deploy/nginx/Containerfile -t "$nginx_image" .
podman run --rm --network none --userns nomap --cap-drop ALL --read-only "$nginx_image" -t

backup=$(mktemp -d "$unit_dir/.accounts-rollback.XXXXXX")
for unit in "${units[@]}"; do
    if [[ -f "$unit_dir/$unit" ]]; then
        cp "$unit_dir/$unit" "$backup/$unit"
    fi
done
changed=false
secret_prefix="accounts-${backup##*.}-"
created_secrets=()
finish() {
    local result=$?
    if (( result != 0 )) && [[ $changed == true ]]; then
        echo 'デプロイに失敗したため以前のQuadlet定義に戻します。' >&2
        systemctl --user stop "${services[@]}" || true
        systemctl --user stop accounts-pod.service || true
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
    if (( result != 0 )); then
        for secret in "${created_secrets[@]}"; do
            podman secret rm "$secret" >/dev/null || true
        done
    fi
    rm -rf -- "$backup"
    return "$result"
}
trap finish EXIT

# 以前のユニットが参照するSecretを保持したまま、新しい設定を登録する。
for setting in "${settings[@]}"; do
    key="${setting,,}"
    secret="$secret_prefix${key//_/-}"
    printf '%s' "${!setting}" | podman secret create "$secret" - >/dev/null
    created_secrets+=("$secret")
done

changed=true
if [[ -f "$backup/accounts-nginx.container" ]]; then
    systemctl --user stop "${services[@]}"
fi
if [[ -f "$backup/accounts.pod" ]]; then
    systemctl --user stop accounts-pod.service
fi
install -m 0644 deploy/quadlet/accounts.pod "$unit_dir/accounts.pod"
sed -e "s|^Image=.*|Image=$app_image|" -e "s|^Secret=accounts-|Secret=$secret_prefix|" \
    deploy/quadlet/accounts-app.container > "$unit_dir/accounts-app.container"
if [[ -n "${COOKIE_DOMAIN:-}" ]]; then
    sed -i "/^Secret=.*target=SESSION_ABSOLUTE_TTL_SECONDS/a Secret=${secret_prefix}cookie-domain,type=env,target=COOKIE_DOMAIN" \
        "$unit_dir/accounts-app.container"
fi
sed "s|^Image=.*|Image=$nginx_image|" deploy/quadlet/accounts-nginx.container > "$unit_dir/accounts-nginx.container"
systemctl --user daemon-reload
systemctl --user start "${services[@]}"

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
