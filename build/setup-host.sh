#!/usr/bin/env bash
set -euo pipefail
# Recommended: Ubuntu 22.04, including WSL2. Requires sudo; does not change device state.
sudo apt-get update
sudo apt-get install -y git git-lfs repo gnupg flex bison build-essential zip curl \
  zlib1g-dev libc6-dev-i386 libncurses-dev lib32ncurses-dev x11proto-core-dev \
  libx11-dev lib32z1-dev libgl1-mesa-dev libxml2-utils xsltproc unzip fontconfig \
  python3 python3-venv rsync bc ccache lz4 e2fsprogs openjdk-17-jdk libssl-dev \
  libelf-dev libxml2-dev liblz4-tool imagemagick schedtool libncurses5
git lfs install
echo 'Host packages installed. Full system compilation must run as a normal Linux user.'
