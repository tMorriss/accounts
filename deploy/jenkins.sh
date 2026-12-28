#!/usr/bin/env bash
set +x
set -euo pipefail
# DBパスワードはシェル内に留め、ビルド等の子プロセスには引き継がせない。
export -n DATABASE_PASSWORD

# 新しいコミットに [skip ci] が含まれていればデプロイを省略する。
cd "$(git rev-parse --show-toplevel)"
revision=$(git rev-parse HEAD)
commit_message=$(git log -1 --format=%B)
if [[ -n ${GIT_PREVIOUS_COMMIT:-} && $revision != "$GIT_PREVIOUS_COMMIT" &&
   $commit_message == *'[skip ci]'* ]]; then
  echo '[INFO] [skip ci] のためデプロイをスキップします。'
  exit 0
fi

# 必須環境変数と設定ファイルに書き出す値を確認する。
if [[ ! ${BUILD_NUMBER:-} =~ ^[0-9]+$ ]]; then
  echo '[ERROR] JenkinsのBUILD_NUMBERには数字を指定してください。' >&2
  exit 1
fi
settings=(
  DATABASE_HOST DATABASE_PORT DATABASE_NAME DATABASE_USER
  WEBAUTHN_RP_ID WEBAUTHN_RP_NAME WEBAUTHN_ORIGINS LOG_LEVEL
)
for setting in "${settings[@]}" DATABASE_PASSWORD; do
  if [[ -z "${!setting:-}" ]]; then
    echo "[ERROR] 必須の環境変数がありません: $setting" >&2
    exit 1
  fi
done
if [[ -n "${COOKIE_DOMAIN:-}" ]]; then
  settings+=(COOKIE_DOMAIN)
fi

for setting in "${settings[@]}"; do
  if [[ ${!setting} == *$'\n'* || ${!setting} == *$'\r'* ]]; then
    echo "[ERROR] 環境変数に改行を含めることはできません: $setting" >&2
    exit 1
  fi
done

# ビルドタグを生成し、同じホストへの同時デプロイを防ぐ。
export BUILD_TAG="$(date +%Y%m%d)-${revision:0:7}-$BUILD_NUMBER"
app_image="localhost/accounts:$BUILD_TAG"
nginx_image="localhost/accounts-nginx:$BUILD_TAG"
echo "[INFO] ビルドタグ: $BUILD_TAG"

export XDG_RUNTIME_DIR="${XDG_RUNTIME_DIR:-/run/user/$(id -u)}"
quadlet_dir="$HOME/.config/containers/systemd"
unit_dir="$quadlet_dir/accounts"
services=(accounts-app.service accounts-nginx.service)
install -d -m 0700 "$unit_dir"
exec 9>"$quadlet_dir/.accounts-deploy.lock"
flock 9

# イメージをビルドし、Nginxの設定を検証する。
echo '[INFO] イメージをビルドします。'
podman build --pull=newer \
  --build-arg "BUILD_TAG=$BUILD_TAG" \
  -t "$app_image" \
  -f Containerfile .
podman build --pull=newer \
  --build-arg "BUILD_TAG=$BUILD_TAG" \
  -t "$nginx_image" \
  -f deploy/nginx/Containerfile .
podman run --rm --network none --userns nomap --cap-drop ALL --read-only "$nginx_image" -t

# 環境設定を書き出し、DBパスワードをPodman Secretに登録する。
echo '[INFO] アプリケーションの設定を配置します。'
env_file=$(mktemp "$unit_dir/.app.env.XXXXXX")
trap 'rm -f -- "$env_file"' EXIT
for setting in "${settings[@]}"; do
  printf '%s=%s\n' "$setting" "${!setting}"
done > "$env_file"

printf '%s' "$DATABASE_PASSWORD" | podman secret create --replace accounts-database-password - >/dev/null
unset DATABASE_PASSWORD
mv -f -- "$env_file" "$unit_dir/app.env"

# 既存サービスを停止してQuadletユニットを配置する。
echo '[INFO] Quadletユニットを配置します。'
if [[ -f "$unit_dir/accounts-nginx.container" || -f "$quadlet_dir/accounts-nginx.container" ]]; then
  systemctl --user stop "${services[@]}"
fi
if [[ -f "$unit_dir/accounts.pod" || -f "$quadlet_dir/accounts.pod" ]]; then
  systemctl --user stop accounts-pod.service
fi
for template in deploy/quadlet/*.template; do
  unit=${template##*/}
  envsubst '$BUILD_TAG' < "$template" > "$unit_dir/${unit%.template}"
done

# 旧配置のAccountsユニットだけを削除し、同名ユニットの重複を防ぐ。
rm -f -- "$quadlet_dir/"{accounts.pod,accounts-app.container,accounts-nginx.container}

# systemdユーザーマネージャーを再読み込みしてサービスを起動する。
echo '[INFO] サービスを起動します。'
systemctl --user daemon-reload
systemctl --user start "${services[@]}"

# Pod内のNginxからアプリへの転送と、同じビルドの静的ファイルの配信を確認する。
check_accounts_http() {
  podman exec -i accounts-app python - "$BUILD_TAG" <<'PY'
import sys
from http.client import HTTPConnection

for path in ("/login", f"/static/{sys.argv[1]}/api.js"):
    connection = HTTPConnection("127.0.0.1", 8080, timeout=3)
    connection.request("GET", path)
    if connection.getresponse().status != 200:
        sys.exit(1)
    connection.close()
PY
}

echo '[INFO] 起動を確認します。'
for ((attempt = 1; attempt <= 15; attempt++)); do
  if systemctl --user is-active --quiet accounts-nginx.service &&
    check_accounts_http >/dev/null 2>&1 &&
    podman exec accounts-app accounts status >/dev/null 2>&1; then
    echo "[INFO] デプロイ完了: $BUILD_TAG"
    exit 0
  fi
  sleep 2
done
echo '[ERROR] アプリが起動確認に応答しませんでした。' >&2
exit 1
