#!/bin/sh
# Start the bundled app from its own directory, regardless of the terminal cwd.
set -eu

fail() {
    printf '%s\n' "$*" >&2
    exit 1
}

case "$0" in
    /*) launcher=$0 ;;
    *) launcher=$PWD/$0 ;;
esac
[ ! -L "$launcher" ] || fail 'Откройте сам файл Start Studio.command в распакованной папке, а не ссылку на него.'
directory=$(CDPATH= cd -P "$(dirname "$launcher")" && pwd -P) ||
    fail 'Не удалось открыть папку Lead Review Studio.'
cd "$directory"
[ -f ./server.py ] && [ -f ./assets/index.html ] ||
    fail 'Распакуйте ZIP целиком. Рядом с этим файлом должны быть server.py и папка assets.'

python=$(command -v python3) ||
    fail 'Для запуска нужен установленный Python 3.9 или новее. Скрипт ничего не устанавливает.'
# On macOS, the system stub may ask to install developer tools when invoked.
if [ "$(uname -s)" = Darwin ] && [ "$python" = /usr/bin/python3 ] &&
    ! /usr/bin/xcode-select -p >/dev/null 2>&1; then
    fail 'Системный Python недоступен. Используйте уже установленный Python 3.9 или новее. Скрипт ничего не устанавливает.'
fi
"$python" -B -c 'import sys; sys.exit(0 if sys.version_info >= (3, 9) else 1)' ||
    fail 'Нужен работающий Python 3.9 или новее.'

printf '%s\n' 'Откройте адрес 127.0.0.1 из строки Lead Review Studio ниже. Для остановки нажмите Ctrl+C.'
exec "$python" -B ./server.py --port 0 --data ./workspace.json
