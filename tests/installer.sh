#!/usr/bin/env bash
# Run with bash from any directory. The preview must not contact a server.
set -euo pipefail
cd "$(dirname "$0")/.."
export NO_COLOR=1
bash -n install.sh
help=$(bash install.sh --help)
[[ $help == *--preview* ]]
preview=$(COLUMNS=80 bash install.sh --preview)
[[ $preview == *'ПРЕДПРОСМОТР'* && $preview == *'AI-Chat'* ]]
[[ $preview == *'05/05'* && $preview == *'journalctl -u ai-chat '* ]]
[[ $preview != *$'\033'* ]]
[[ $preview == *'Подключить провайдера'* && $help == *--configure* ]]
compact=$(COLUMNS=28 bash install.sh --preview)
[[ $compact != *'█'* && $compact == *'AI-Chat'* ]]
if bash install.sh --preview --invalid >/dev/null 2>&1; then exit 1; fi
echo 'AI-Chat · проверка установщика пройдена'
