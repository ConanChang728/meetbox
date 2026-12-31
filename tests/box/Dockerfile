# MeetBox - Copyright (C) 2026 Conan Chang - SPDX-License-Identifier: AGPL-3.0-or-later
# A pretend new Jetson for meetbox_install.sh: real user, sudo, groups and git; docker, NVIDIA's tools and the page are small stand-ins. Run: sh tests/box/run.sh
FROM ubuntu:22.04
RUN apt-get update -q && apt-get install -y -q --no-install-recommends sudo git curl python3 wget xdg-user-dirs libglib2.0-bin ca-certificates >/dev/null && useradd -m -s /bin/bash me && echo 'me ALL=(ALL) NOPASSWD:ALL' > /etc/sudoers.d/me && echo '# R36 (release), REVISION: 4.4' > /etc/nv_tegra_release
COPY stand-in try.sh /box/
RUN chmod 755 /box/* && for n in apt-get dpkg systemctl nvidia-container-toolkit; do ln -s /box/stand-in /usr/local/bin/$n; done
CMD ["bash", "/box/try.sh"]
