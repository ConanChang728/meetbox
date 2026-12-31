#!/bin/sh
# MeetBox - Copyright (C) 2026 Conan Chang - SPDX-License-Identifier: AGPL-3.0-or-later
# Is the script of the page valid? Run it after each change of static/index.html: the Python tests do not open the page.
cd "$(dirname "$0")/.." && docker run --rm -i --network none node:22-alpine node -e '
const t=require("fs").readFileSync(0,"utf8"),s=[...t.matchAll(/<script>([^]*?)<\/script>/g)];if(!s.length)throw "no script found";for(const x of s)new (require("vm").Script)(x[1]);console.log("page OK")' < static/index.html
