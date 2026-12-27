const list = document.querySelector("#passkeys");
const status = document.querySelector("#passkeys-status");

function renderPasskey(passkey) {
  const item = document.createElement("li");
  const name = document.createElement("strong");
  name.textContent = passkey.display_name ?? "名称未設定のパスキー";
  item.append(name);

  const details = document.createElement("div");
  details.className = "passkey-authenticator";
  if (passkey.authenticator_icon_dark?.startsWith("data:image/svg+xml;base64,")) {
    const icon = document.createElement("img");
    icon.src = passkey.authenticator_icon_dark;
    icon.alt = "";
    icon.width = 24;
    icon.height = 24;
    details.append(icon);
  }
  details.append(passkey.authenticator_name ?? "不明な認証器");
  item.append(details);
  return item;
}

async function loadPasskeys() {
  try {
    const response = await fetch("/api/credentials");
    if (response.status === 401) {
      window.location.replace("/login");
      return;
    }
    if (!response.ok) {
      throw new Error();
    }

    const passkeys = await response.json();
    if (passkeys.length === 0) {
      status.textContent = "登録済みのパスキーはありません。";
      return;
    }

    list.replaceChildren(...passkeys.map(renderPasskey));
    status.textContent = "";
    status.hidden = true;
  } catch {
    status.textContent = "パスキー一覧を読み込めませんでした。";
  }
}

loadPasskeys();
