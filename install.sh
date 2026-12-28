#!/usr/bin/env bash
# AI Chat: install/update on Ubuntu 22.04+ or Debian 12+.
set -Eeuo pipefail
umask 077

accent='' second='' bold='' green='' red='' reset=''
if [[ -t 1 && -t 2 && ${TERM:-dumb} != dumb && ! -v NO_COLOR ]]; then
  accent=$'\033[1;35m' second=$'\033[1;36m'
  if [[ $TERM == *256color* || ${COLORTERM:-} == truecolor ]]; then
    accent=$'\033[38;5;177m' second=$'\033[38;5;117m'
  fi
  bold=$'\033[1m' green=$'\033[1;32m' red=$'\033[1;31m' reset=$'\033[0m'
fi

phases=(
  'Подготовка VPS'
  'Проверка кода'
  'Окружение Python'
  'Настройки и данные'
  'Запуск AI-Chat'
)
hints=(
  'Пакеты и шрифты'
  'Архив с GitHub'
  'Библиотеки бота'
  'Доступ и снимок базы'
  'Служба systemd'
)

# Keep the installer self-contained for downloads and SSH sessions.
ui_width=${COLUMNS:-}
if [[ -z $ui_width && -t 1 ]] && ui_size=$(stty size 2>/dev/null <&1); then
  ui_width=${ui_size##* }
fi
if [[ $ui_width =~ ^[0-9]{1,4}$ ]] && (( 10#$ui_width > 0 )); then
  ui_width=$((10#$ui_width))
else
  ui_width=80
fi

banner() {
  printf '\n'
  if (( ui_width >= 60 )); then
    printf '  %s%s %s%s%s\n' "$accent" '▄▀▀▄ ▀█▀' "$second" '▄▀▀▀ █  █ ▄▀▀▄ ▀▀█▀▀' "$reset"
    printf '  %s%s %s%s%s\n' "$accent" '█▄▄█  █ ' "$second" '█    █▀▀█ █▄▄█   █' "$reset"
    printf '  %s%s %s%s%s\n' "$accent" '█  █ ▄█▄' "$second" '▀▄▄▄ █  █ █  █   █' "$reset"
    printf '  %s%s%s   /   %s\n' "$bold" 'AI-Chat' "$reset" 'Ассистент в Telegram'
    printf '  %s%s%s   ·   %s\n' "$second" "$1" "$reset" 'Python 3.10+  ·  Debian / Ubuntu'
  else
    printf '  %s%s%s' "$accent" 'AI-Chat' "$reset"
    if (( ui_width < 32 )); then printf '\n  '; else printf '  ·  '; fi
    printf '%s%s%s\n' "$second" "$1" "$reset"
  fi
}

section() {
  printf '\n  %s◆%s  %s%s%s\n' "$accent" "$reset" "$bold" "$1" "$reset"
}

# The preview is a plan. The progress bar is for the running installer only.
preview_plan() {
  local LC_ALL=C.UTF-8 i total=${#phases[@]}
  section 'План установки'
  for ((i=0; i<total; i++)); do
    printf '  %s%02d/%02d%s  %s' "$accent" "$((i+1))" "$total" "$reset" "${phases[i]}"
    if (( ui_width >= 60 )); then
      printf '%*s%s│%s  %s' "$((22-${#phases[i]}))" '' "$second" "$reset" "${hints[i]}"
    fi
    printf '\n'
  done
}

stage() {
  local LC_ALL=C.UTF-8 i total=${#phases[@]}
  printf '\n  %s%02d/%02d%s  %s%s%s' "$accent" "$1" "$total" "$reset" "$bold" "${phases[$1-1]}" "$reset"
  if (( ui_width >= 48 )); then
    printf '%*s%s' "$((22-${#phases[$1-1]}))" '' "$second"
    for ((i=1; i<=total; i++)); do
      if (( i <= $1 )); then printf '━━'; else printf '┄┄'; fi
    done
    printf '%s' "$reset"
  fi
  printf '\n'
}

fail() {
  printf '\n  %s×%s  %s\n\n' "$red" "$reset" "$1" >&2
  exit 1
}

# Only package managers use this helper. Keep interactive prompts on the terminal.
task() {
  local label=$1 log code started=$SECONDS
  shift
  printf '    %s›%s  %s\n' "$second" "$reset" "$label"
  if [[ ${INSTALL_VERBOSE:-0} == 1 ]]; then
    "$@"
    return
  fi
  log=$(mktemp) || return 1
  if "$@" >"$log" 2>&1; then
    rm -f -- "$log"
    if (( SECONDS - started >= 5 )); then
      printf '    %s✓%s  %s с\n' "$green" "$reset" "$((SECONDS-started))"
    fi
  else
    code=$?
    printf '  %s×%s  %s (код %d)\n' "$red" "$reset" "$label" "$code" >&2
    tail -n 25 "$log" >&2
    rm -f -- "$log"
    return "$code"
  fi
}

commands() {
  section 'Управление на VPS'
  printf '  %s\n' 'sudo systemctl status ai-chat --no-pager' \
    'sudo journalctl -u ai-chat -n 30 -f'
  printf '\n'
}

next_steps() {
  section 'Первый запуск'
  printf '  %s01%s  /start в Telegram\n' "$accent" "$reset"
  printf '  %s02%s  Подключить провайдера\n' "$accent" "$reset"
  printf '  %s03%s  Адрес и ключ API\n' "$accent" "$reset"
  printf '  %s04%s  Задайте вопрос\n' "$accent" "$reset"
  commands
}

# These actions never enter the installer or download dependencies.
service_status() {
  local unit=$1 state boot
  state=$(systemctl is-active "$unit") || state=${state:-unknown}
  boot=$(systemctl is-enabled "$unit") || boot=${boot:-unknown}
  printf '  %-24s %s · автозапуск %s\n' "$unit" "$state" "$boot"
  [[ $state == active ]]
}

service_menu() {
  local unit=$1 choice action answer i
  local -a projects=(AutoReward H1Reward SellBot FunPay VPN-Watch AI-Chat)
  local -a units=(rust404promo h1reward shop-bot funpay-pulse vpn-watch ai-chat)
  while true; do
    printf '\n'
    service_status "$unit" || :
    printf '%s\n' '  1  Обновить статус    2  Журнал' \
      '  3  Запустить          4  Остановить' \
      '  5  Перезапустить      6  Выбрать службу' '  0  Выход'
    printf '  Выбор › '
    IFS= read -r choice || return 0
    case "$choice" in
      0) return 0 ;;
      1) continue ;;
      2) journalctl -u "$unit" -n 50 --no-pager || printf '  Журнал недоступен.\n'; continue ;;
      3) action=start ;;
      4) action=stop ;;
      5) action=restart ;;
      6)
        for i in "${!units[@]}"; do
          printf '  %d  %-12s ' "$((i+1))" "${projects[i]}"
          service_status "${units[i]}.service" 2>/dev/null || :
        done
        printf '  Номер службы (0 — назад) › '
        IFS= read -r choice || return 0
        if [[ $choice =~ ^[1-6]$ ]]; then unit="${units[choice-1]}.service"; fi
        continue ;;
      *) printf '  Выберите пункт от 0 до 6.\n'; continue ;;
    esac
    printf '  %s · %s — введите «да» для подтверждения › ' "$unit" "$action"
    IFS= read -r answer || return 0
    [[ $answer == да ]] || continue
    systemctl "$action" "$unit" || printf '  Действие не выполнено. Проверьте журнал.\n' >&2
  done
}

case ${1:-} in
  --menu|--status|--logs|--start|--stop|--restart)
    [[ $# == 1 ]] || fail 'Используйте одну команду управления.'
    unit_name=ai-chat.service
    case "$1" in
      --status) service_status "$unit_name" ;;
      --logs) journalctl -u "$unit_name" -n 50 --no-pager ;;
      --menu) service_menu "$unit_name" ;;
      *) systemctl "${1#--}" "$unit_name" ;;
    esac
    exit 0 ;;
esac

case "${1:-}" in
  --preview)
    [[ $# == 1 ]] || fail 'Используйте --preview отдельно.'
    banner 'ПРЕДПРОСМОТР'
    printf '  Без изменений на сервере.\n'
    printf '\n  Токен от @BotFather\n  Telegram ID администратора\n'
    preview_plan
    next_steps
    exit 0 ;;
  --check)
    [[ $# == 1 ]] || fail 'Используйте --check отдельно.'
    [[ $EUID -eq 0 ]] || fail 'Для диагностики выполните sudo bash /opt/ai-chat/install.sh --check.'
    [[ -x /opt/ai-chat/.venv/bin/python && -f /opt/ai-chat/main.py && -d /var/lib/ai-chat ]] ||
      fail 'Установка AI-Chat на VPS не найдена. Сначала установите бота.'
    AI_CHAT_DATA_DIR=/var/lib/ai-chat /opt/ai-chat/.venv/bin/python -B /opt/ai-chat/main.py --check
    systemctl is-active --quiet ai-chat.service ||
      fail 'Служба остановлена. Посмотрите журнал командой sudo journalctl -u ai-chat -n 40 --no-pager'
    printf '  ✓  Служба ai-chat активна. Проверьте /start в Telegram.\n'
    exit 0 ;;
  --help|-h)
    printf '%s\n' '  sudo bash install.sh --menu  Управление службами VPS' \
      '  --status  Состояние службы и автозапуск    --logs  Последние 50 строк журнала' \
      '  --start   Запустить    --stop  Остановить    --restart  Перезапустить'
    printf '%s\n' 'AI-Chat  /  Личные чаты и модели в Telegram' '  sudo bash install.sh [--configure] [--revision ВЕТКА]' '  --configure  Изменить токен и список администраторов.' \
      '  sudo bash install.sh --check  Проверить службу и настройки без переустановки' \
      '  bash install.sh --preview    Пример без установки и без root' \
      '  INSTALL_VERBOSE=1            Полный вывод установки пакетов' \
      '  NO_COLOR=1                   Отключить цвет'
    exit 0 ;;
esac

if [[ ${EUID} -ne 0 ]]; then echo 'Запустите sudo bash install.sh.' >&2; exit 1; fi
[[ -d /run/systemd/system ]] || { echo 'Нужен сервер с работающим systemd.' >&2; exit 1; }
exec 9>/var/lock/ai-chat-install.lock
flock -n 9 || { echo 'Установка AI-Chat уже выполняется.' >&2; exit 1; }
configure=0
revision=${AI_CHAT_REVISION:-main}
while [[ $# -gt 0 ]]; do
  case "$1" in
    --configure) configure=1; shift ;;
    --revision) revision=${2:?Укажите ветку или тег}; shift 2 ;;
    *) echo "Неизвестный параметр. См. bash install.sh --help" >&2; exit 1 ;;
  esac
done
[[ $revision =~ ^[A-Za-z0-9._/-]+$ ]] || { echo 'Некорректное имя ветки или тега' >&2; exit 1; }
export DEBIAN_FRONTEND=noninteractive NEEDRESTART_MODE=l
app=/opt/ai-chat
data=/var/lib/ai-chat
unit=/etc/systemd/system/ai-chat.service
mode='УСТАНОВКА'
[[ ! -f "$unit" ]] || mode='ОБНОВЛЕНИЕ'
banner "$mode"
stage=$(mktemp -d /tmp/ai-chat-install.XXXXXX)
mutated=0
was_active=0
snapshot=
new_env=
env_switched=0
rollback() {
  code=$?
  trap - ERR
  if (( BASH_SUBSHELL )); then exit "$code"; fi
  if (( mutated )); then
    systemctl stop ai-chat.service 2>/dev/null || true
    if (( env_switched )); then
      if [[ -L "$app/.venv" ]]; then rm -f -- "$app/.venv"; fi
      if [[ -e "$app/.venv.previous-$$" || -L "$app/.venv.previous-$$" ]]; then
        mv -T -- "$app/.venv.previous-$$" "$app/.venv"
      fi
    fi
    for file in main.py README.md config.json requirements.txt install.sh LICENSE; do
      if [[ -f "$stage/previous/$file" ]]; then cp -p "$stage/previous/$file" "$app/$file"; else rm -f "$app/$file"; fi
    done
    if [[ -f "$stage/previous/service" ]]; then cp -p "$stage/previous/service" "$unit"; else rm -f "$unit"; fi
    # Restore the consistent pre-upgrade SQLite snapshot before starting old code.
    if [[ -n "$snapshot" && -f "$snapshot/.complete" && -f "$snapshot/bot.db" ]]; then
      rm -f "$data/bot.db-wal" "$data/bot.db-shm"
      cp -p "$snapshot/bot.db" "$data/bot.db"
    fi
    if [[ -n "$snapshot" && -f "$snapshot/.complete" ]]; then
      for file in secret.key settings.json; do
        [[ ! -f "$snapshot/$file" ]] || cp -p "$snapshot/$file" "$data/$file"
      done
    fi
    systemctl daemon-reload
    (( ! was_active )) || systemctl start ai-chat.service || true
    for service in tg-ai-cabinet telegram-ai-cabinet telegram-ai-bot; do
      [[ ! -f "$stage/$service.active" ]] || systemctl start "$service.service" || true
    done
  fi
  printf '\n  ×  Установка AI-Chat прервана. Проверьте сообщения выше.\n' >&2
  if [[ -n $snapshot && -f "$snapshot/bot.db" ]]; then printf '     Снимок базы   %s\n' "$snapshot" >&2; fi
  exit "$code"
}
trap rollback ERR
cleanup() {
  rm -rf -- "$stage"
  if [[ -n $new_env && ! "$app/.venv" -ef "$new_env" ]]; then rm -rf -- "$new_env"; fi
}
trap cleanup EXIT
stage 1
task 'Обновление списка пакетов' apt-get update
task 'Установка зависимостей' apt-get install -y python3 python3-venv curl ca-certificates fonts-dejavu-core
python3 -c 'import ssl, sqlite3, sys; sys.exit(0 if sys.version_info >= (3,10) else "Python 3.10+ required")'
stage 2
task 'Загрузка архива с GitHub' curl -fLsS --retry 3 "https://codeload.github.com/wseinsshop-alt/AI-Chat/tar.gz/$revision" -o "$stage/source.tar.gz"
mkdir "$stage/source" "$stage/previous"
tar -xzf "$stage/source.tar.gz" --strip-components=1 -C "$stage/source"
python3 - "$stage/source" <<'PY'
import ast,json,sys
from pathlib import Path
p=Path(sys.argv[1]); ast.parse((p/'main.py').read_text(encoding='utf-8'))
json.loads((p/'config.json').read_text(encoding='utf-8'))
PY
mkdir -p "$app" "$data"
chmod 700 "$data"
for file in main.py README.md config.json requirements.txt install.sh LICENSE; do
  [[ ! -f "$app/$file" ]] || cp -p "$app/$file" "$stage/previous/$file"
done
[[ ! -f "$unit" ]] || cp -p "$unit" "$stage/previous/service"
stage 3
new_env=$(mktemp -d "$app/venv.XXXXXXXX")
python3 -m venv "$new_env"
task 'Установка библиотек Python' "$new_env/bin/python" -m pip install --no-cache-dir --disable-pip-version-check -r "$stage/source/requirements.txt"
"$new_env/bin/python" -c 'import telebot,requests,cryptography,PIL,reportlab,pypdf,docx,openpyxl,pptx'
# Reuse the existing external credentials, including the previous cabinet install.
python3 - "$data" <<'PY'
import json,sys
from pathlib import Path
data=Path(sys.argv[1]); target=data/'settings.json'
if not target.exists():
    for folder in ('/opt/ai-chat','/opt/tg-ai-cabinet','/opt/telegram-ai-bot-v2','/opt/telegram-ai-bot'):
        path=Path(folder)/'config.json'
        if not path.exists(): continue
        try:
            old=json.loads(path.read_text(encoding='utf-8'))
            token=old.get('telegram_token') or old.get('token') or old.get('bot_token')
            ids=old.get('admin_ids') or [old.get('admin') or old.get('owner_id')]
            if isinstance(ids,str): ids=ids.split(',')
            if token and ids and all(ids):
                target.write_text(json.dumps({'telegram_token':token,'admin_ids':[int(x) for x in ids]}),encoding='utf-8')
                target.chmod(0o600); break
        except (ValueError,TypeError): continue
PY
systemctl is-active --quiet ai-chat.service && was_active=1 || true
for service in tg-ai-cabinet telegram-ai-cabinet telegram-ai-bot; do
  systemctl is-active --quiet "$service.service" && touch "$stage/$service.active" || true
done
stage 4
if [[ -f "$data/settings.json" && $configure == 0 ]]; then
  printf '         ›  Используются сохранённые настройки Telegram.\n'
else
  printf '         ›  Подготовьте токен BotFather и Telegram ID. Ввод токена скрыт.\n'
fi
# Prepare credentials in staging so a cancelled setup leaves a running bot untouched.
if (( configure )) || [[ ! -f "$data/settings.json" ]]; then
  mkdir -p "$stage/setup"
  [[ ! -f "$data/settings.json" ]] || cp "$data/settings.json" "$stage/setup/settings.json"
  AI_CHAT_DATA_DIR="$stage/setup" "$new_env/bin/python" "$stage/source/main.py" --setup </dev/tty
fi
mutated=1
if (( was_active )); then systemctl stop ai-chat.service; fi
for service in tg-ai-cabinet telegram-ai-cabinet telegram-ai-bot; do
  [[ ! -f "$stage/$service.active" ]] || systemctl stop "$service.service"
done
snapshot="$data/restore-points/$(date -u +%Y%m%dT%H%M%S)-$$"
mkdir -p "$snapshot"
python3 - "$data" "$snapshot" <<'PY'
import shutil,sqlite3,sys
from contextlib import closing
from pathlib import Path
data,snapshot=map(Path,sys.argv[1:])
for name in ('secret.key','settings.json'):
    if (data/name).exists(): shutil.copy2(data/name,snapshot/name)
if (data/'bot.db').exists():
    with closing(sqlite3.connect(data/'bot.db')) as src, closing(sqlite3.connect(snapshot/'bot.db.partial')) as dst:
        src.backup(dst)
    (snapshot/'bot.db.partial').replace(snapshot/'bot.db')
else:
    old=Path('/opt/tg-ai-cabinet/data')
    if (old/'bot.db').exists() and (old/'secret.key').exists():
        with closing(sqlite3.connect(old/'bot.db')) as src, closing(sqlite3.connect(data/'bot.db')) as dst: src.backup(dst)
        shutil.copy2(old/'secret.key',data/'secret.key')
PY
touch "$snapshot/.complete"
if [[ -f "$stage/setup/settings.json" ]]; then
  install -m 600 "$stage/setup/settings.json" "$data/.settings-new"
  mv -f "$data/.settings-new" "$data/settings.json"
fi
for file in main.py README.md requirements.txt install.sh LICENSE; do cp "$stage/source/$file" "$app/$file"; done
# Preserve local behavior/price settings on updates.
[[ -f "$app/config.json" ]] || cp "$stage/source/config.json" "$app/config.json"
speech_backend=$(AI_CHAT_DATA_DIR="$data" PYTHONDONTWRITEBYTECODE=1 "$new_env/bin/python" - "$app" <<'PY'
import sys
sys.path.insert(0, sys.argv[1])
import main
config = main.configuration()
main.Store(config['data_path'])
print(config['transcription_backend'])
PY
)
if [[ "$speech_backend" != api ]]; then
  printf '         ›  Подготовка модели распознавания речи…\n'
  AI_CHAT_DATA_DIR="$data" "$new_env/bin/python" "$app/main.py" --prepare-speech
fi
if [[ -e "$app/.venv" || -L "$app/.venv" ]]; then
  mv -T -- "$app/.venv" "$app/.venv.previous-$$"
fi
env_switched=1
ln -s -- "$new_env" "$app/.venv"
cat > "$unit" <<'SERVICE'
[Unit]
Description=AI Chat Telegram Bot
Wants=network-online.target
After=network-online.target

[Service]
WorkingDirectory=/opt/ai-chat
Environment=AI_CHAT_DATA_DIR=/var/lib/ai-chat
Environment=PYTHONDONTWRITEBYTECODE=1
ExecStart=/opt/ai-chat/.venv/bin/python -u /opt/ai-chat/main.py
Restart=always
RestartSec=5
UMask=0077
NoNewPrivileges=true

[Install]
WantedBy=multi-user.target
SERVICE
stage 5
systemctl daemon-reload
systemctl enable ai-chat.service >/dev/null
systemctl restart ai-chat.service
sleep 5
systemctl is-active --quiet ai-chat.service
[[ $(systemctl show ai-chat.service -p NRestarts --value) == 0 ]] || { echo 'При запуске бот перезапустился.' >&2; false; }
for service in tg-ai-cabinet telegram-ai-cabinet telegram-ai-bot; do
  [[ ! -f "$stage/$service.active" ]] || systemctl disable "$service.service" 2>/dev/null || true
done
trap - ERR
# Retire only environments previously built by this installer.
if [[ -L "$app/.venv.previous-$$" ]]; then
  previous=$(readlink "$app/.venv.previous-$$")
  if [[ $previous =~ ^/opt/ai-chat/venv\.[A-Za-z0-9]{8}$ && $previous != "$new_env" ]]; then
    rm -rf -- "$previous"
    rm -f -- "$app/.venv.previous-$$"
  fi
fi
printf '\n  %s✓%s  AI-Chat  ·  служба ai-chat запущена\n' "$green" "$reset"
printf '     Данные   %s\n' "$data"
if [[ -f "$snapshot/bot.db" ]]; then
  printf '     Снимок   %s\n' "$snapshot"
fi
next_steps
