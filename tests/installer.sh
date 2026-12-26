#!/usr/bin/env bash
# Run with bash from any directory. The preview must not contact a server.
set -euo pipefail
cd "$(dirname "$0")/.."
export NO_COLOR=1 LC_ALL=C.UTF-8
bash -n install.sh
help=$(bash install.sh --help)
[[ $help == *--preview* && $help == *--check* ]]
if bash install.sh --check --invalid >/dev/null 2>&1; then exit 1; fi
preview=$(COLUMNS=80 bash install.sh --preview)
[[ $preview == *'ПРЕДПРОСМОТР'* && $preview == *'AI-Chat'* ]]
[[ $preview == *'05/05'* && $preview == *'journalctl -u ai-chat '* ]]
[[ $preview != *$'\033'* ]]
[[ $preview == *'Адрес и ключ API'* && $preview == *'Задайте вопрос'* ]]
[[ $preview == *'Подключить провайдера'* && $help == *--configure* ]]
compact=$(COLUMNS=28 bash install.sh --preview)
[[ $compact != *'█'* && $compact == *'AI-Chat'* ]]
if bash install.sh --preview --invalid >/dev/null 2>&1; then exit 1; fi
[[ $preview == *'План установки'* && $preview == *'│'* && $preview != *'запущен'* ]]
[[ $compact == *'05/05'* && $compact != *'│'* ]]
# Keep copyable shell commands on one line even when the terminal wraps them.
while IFS= read -r line; do
  [[ $line == '  sudo '* || $line == '  ssh '* || ${#line} -le 28 ]]
done <<<"$compact"
echo 'AI-Chat · проверка установщика пройдена'
