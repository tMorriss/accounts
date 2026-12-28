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
config_dir="$HOME/.config/accounts"
services=(accounts-app.service accounts-nginx.service)
if [[ ! ${BUILD_NUMBER:-} =~ ^[0-9]+$ ]]; then
    echo 'JenkinsのBUILD_NUMBERには数字を指定してください。' >&2
    exit 1
fi
BUILD_TAG="$(date -u +%Y%m%d)-${revision:0:7}-$BUILD_NUMBER"
app_image="localhost/accounts:$BUILD_TAG"
nginx_image="localhost/accounts-nginx:$BUILD_TAG"

settings=(
    DATABASE_HOST DATABASE_PORT DATABASE_NAME DATABASE_USER
    WEBAUTHN_RP_ID WEBAUTHN_RP_NAME WEBAUTHN_ORIGINS LOG_LEVEL
)
for setting in "${settings[@]}" DATABASE_PASSWORD; do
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

for setting in "${settings[@]}"; do
    if [[ ${!setting} == *$'\n'* || ${!setting} == *$'\r'* ]]; then
        echo "環境変数に改行を含めることはできません: $setting" >&2
        exit 1
    fi
done

mkdir -p "$unit_dir"
exec 9>"$unit_dir/.accounts-deploy.lock"
flock 9

podman build --pull=newer --build-arg "BUILD_TAG=$BUILD_TAG" -f Containerfile -t "$app_image" .
podman build --pull=newer --build-arg "BUILD_TAG=$BUILD_TAG" -f deploy/nginx/Containerfile -t "$nginx_image" .
podman run --rm --network none --userns nomap --cap-drop ALL --read-only "$nginx_image" -t

install -d -m 0700 "$config_dir"
env_file=$(mktemp "$config_dir/.app.env.XXXXXX")
trap 'rm -f -- "$env_file"' EXIT
for setting in "${settings[@]}"; do
    printf '%s=%s\n' "$setting" "${!setting}"
done > "$env_file"

printf '%s' "$DATABASE_PASSWORD" | podman secret create --replace accounts-database-password - >/dev/null
mv -f -- "$env_file" "$config_dir/app.env"

if [[ -f "$unit_dir/accounts-nginx.container" ]]; then
    systemctl --user stop "${services[@]}"
fi
if [[ -f "$unit_dir/accounts.pod" ]]; then
    systemctl --user stop accounts-pod.service
fi
install -m 0644 deploy/quadlet/accounts.pod "$unit_dir/accounts.pod"
sed "s|^Image=.*|Image=$app_image|" deploy/quadlet/accounts-app.container > "$unit_dir/accounts-app.container"
sed "s|^Image=.*|Image=$nginx_image|" deploy/quadlet/accounts-nginx.container > "$unit_dir/accounts-nginx.container"
systemctl --user daemon-reload
systemctl --user start "${services[@]}"

# 実際のDB接続と、Nginxサービスの起動を確認する。
for ((attempt = 1; attempt <= 15; attempt++)); do
    if systemctl --user is-active --quiet accounts-nginx.service &&
        podman exec accounts-app accounts status >/dev/null 2>&1; then
        echo "デプロイ完了: $BUILD_TAG"
        exit 0
    fi
    sleep 2
done
echo 'アプリが起動確認に応答しませんでした。' >&2
exit 1
