#!/usr/bin/env bash
# install-host.sh: one-time setup of an Amazon Linux 2023 host for the candidate screening app.
# Installs Docker and the Compose plugin, starts Docker at boot, creates /opt/candidate-screening.
# Run once as root:  sudo bash install-host.sh     Safe to run again.
set -euo pipefail

BASE=/opt/candidate-screening
[ "$(id -u)" -eq 0 ] || { echo "Run this with sudo." >&2; exit 1; }
grep -qi 'amazon linux' /etc/os-release || echo "Warning: this is written for Amazon Linux 2023." >&2

dnf -y update
dnf -y install docker git

# Compose plugin (not in the AL2023 repositories): install the release binary as a Docker CLI plugin.
PLUGIN_DIR=/usr/local/lib/docker/cli-plugins
if ! docker compose version >/dev/null 2>&1; then
  mkdir -p "$PLUGIN_DIR"
  ARCH="$(uname -m)"   # x86_64 or aarch64
  curl -fsSL "https://github.com/docker/compose/releases/latest/download/docker-compose-linux-${ARCH}" -o "$PLUGIN_DIR/docker-compose"
  chmod +x "$PLUGIN_DIR/docker-compose"
fi

systemctl enable --now docker
# Let the normal login user run docker without sudo (takes effect at next login).
if [ -n "${SUDO_USER:-}" ]; then usermod -aG docker "$SUDO_USER"; fi

mkdir -p "$BASE/backups"
[ -z "${SUDO_USER:-}" ] || chown -R "$SUDO_USER":"$SUDO_USER" "$BASE"

docker --version
docker compose version
echo "Done. Next: clone the project into $BASE/app and follow docs/deploy-ec2.md. Log out and in again to use docker without sudo."
