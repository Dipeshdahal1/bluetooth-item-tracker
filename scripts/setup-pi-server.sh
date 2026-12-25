#!/bin/bash
# Installs Docker Engine from Docker's own package source and downloads the tracker server image.
# Run as root on the Raspberry Pi (64-bit Raspberry Pi OS). Does not start the server or sign in to anything.
set -euo pipefail
export DEBIAN_FRONTEND=noninteractive
apt-get -o DPkg::Lock::Timeout=180 update -q
apt-get -o DPkg::Lock::Timeout=180 install -y -q ca-certificates curl
install -m 0755 -d /etc/apt/keyrings
curl -fsSL https://download.docker.com/linux/debian/gpg -o /etc/apt/keyrings/docker.asc
chmod a+r /etc/apt/keyrings/docker.asc
. /etc/os-release
echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.asc] https://download.docker.com/linux/debian $VERSION_CODENAME stable" > /etc/apt/sources.list.d/docker.list
apt-get -o DPkg::Lock::Timeout=180 update -q
apt-get -o DPkg::Lock::Timeout=180 install -y -q docker-ce docker-ce-cli containerd.io
systemctl enable --now docker
docker pull christld/macless-haystack:latest
docker version --format 'Docker {{.Server.Version}} is running'
