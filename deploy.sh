#!/usr/bin/env bash
set -euo pipefail

# ---- configurable defaults ----
APP_NAME="bedlight"
INSTALL_DIR="/opt/bedlight"
CONFIG_DIR="/etc/bedlight"
CONFIG_FILE="${CONFIG_DIR}/config.json"
SERVICE_FILE="/etc/systemd/system/bedlight.service"
TIMEZONE="America/New_York"
HOSTNAME_DEFAULT="bedlight"
PORT="5000"  # app listens here

# You can override hostname by: sudo ./deploy.sh myhostname
HOSTNAME="${1:-$HOSTNAME_DEFAULT}"

require_root() {
  if [[ "${EUID}" -ne 0 ]]; then
    echo "Please run as root: sudo $0 [hostname]"
    exit 1
  fi
}

install_packages() {
  apt-get update
  apt-get install -y \
    python3 python3-pip \
    python3-flask python3-gpiozero python3-lgpio \
    avahi-daemon \
    gpiod \
    systemd-timesyncd
}

setup_time() {
  timedatectl set-timezone "${TIMEZONE}"
  timedatectl set-ntp true
  systemctl enable --now systemd-timesyncd
}

setup_hostname_mdns() {
  hostnamectl set-hostname "${HOSTNAME}"
  systemctl enable --now avahi-daemon
}

create_user() {
  if ! id -u "${APP_NAME}" >/dev/null 2>&1; then
    useradd --system --create-home --home-dir "/home/${APP_NAME}" --shell /usr/sbin/nologin "${APP_NAME}"
  fi

  # Add to gpio group (common on Raspberry Pi OS). If group doesn't exist, ignore.
  if getent group gpio >/dev/null 2>&1; then
    usermod -aG gpio "${APP_NAME}"
  fi
}

install_app_files() {
  mkdir -p "${INSTALL_DIR}"
  rsync -a --delete \
    --exclude ".git" \
    --exclude "__pycache__" \
    --exclude "*.pyc" \
    ./ "${INSTALL_DIR}/"

  chown -R "${APP_NAME}:${APP_NAME}" "${INSTALL_DIR}"

  # Config lives in /etc so it persists even if you update /opt/bedlight
  mkdir -p "${CONFIG_DIR}"

  if [[ ! -f "${CONFIG_FILE}" ]]; then
    if [[ -f "${INSTALL_DIR}/config.example.json" ]]; then
      cp "${INSTALL_DIR}/config.example.json" "${CONFIG_FILE}"
    else
      # minimal default if example is missing
      cat > "${CONFIG_FILE}" <<'JSON'
{
  "start_at": "05:00",
  "red_until": "07:00",
  "yellow_until": "08:30",
  "green_until": "11:00",
  "enabled": true,
  "override_state": "auto",
  "override_until": ""
}
JSON
    fi
  fi

  chown -R "${APP_NAME}:${APP_NAME}" "${CONFIG_DIR}"
  chmod 600 "${CONFIG_FILE}"
}

install_service() {
  # Drop in our systemd unit
  install -m 0644 "${INSTALL_DIR}/bedlight.service" "${SERVICE_FILE}"

  systemctl daemon-reload
  systemctl enable --now bedlight.service
}

post_notes() {
  IP_HINT="$(hostname -I 2>/dev/null | awk '{print $1}')"
  echo ""
  echo "✅ Bedlight installed."
  echo "Hostname: ${HOSTNAME}"
  echo "Config:   ${CONFIG_FILE}"
  echo "Service:  bedlight.service"
  echo ""
  echo "Open:"
  echo "  http://${HOSTNAME}.local:${PORT}"
  if [[ -n "${IP_HINT}" ]]; then
    echo "  http://${IP_HINT}:${PORT}"
  fi
  echo ""
  echo "Useful commands:"
  echo "  sudo systemctl status bedlight.service"
  echo "  sudo systemctl restart bedlight.service"
  echo "  sudo journalctl -u bedlight.service -f"
  echo ""
  echo "NOTE: hostname change may require a reboot for all clients to resolve mDNS consistently."
}

main() {
  require_root
  install_packages
  setup_time
  setup_hostname_mdns
  create_user
  install_app_files
  install_service
  post_notes
}

main "$@"

