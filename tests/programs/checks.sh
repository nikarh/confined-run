#!/usr/bin/env bash
# Run by run.sh in the container, as a user. Each check starts the real program with a command line as the launcher
# writes it, and looks at what the program made of it: its log, what it sent to a running instance (strace), or its
# error. Prints one line per check, and exits with 1 if one failed.
set -uo pipefail
failed=0
cd "$HOME" || exit 1
work=$HOME/work
mkdir -p "$work" && cd "$work" || exit 1
printf '<html><body>PAGE-ONE</body></html>' > page.html
touch tunnel chat a b f.txt db.dat -- --lock
export QT_QPA_PLATFORM=offscreen

check() { # description, expected (grep -E), actual
  if grep -qE -- "$2" <<<"$3"; then echo "ok    $1"; else echo "FAIL  $1: expected /$2/, got: ${3:0:300}"; failed=1; fi
}
check_not() { # description, not expected (grep -F), actual
  if ! grep -qF -- "$2" <<<"$3"; then echo "ok    $1"; else echo "FAIL  $1: did not expect $2 in: ${3:0:300}"; failed=1; fi
}
stop() { pkill -9 -u "$(id -u)" -f "$1" 2>/dev/null; sleep 1; }

# VS Code (minimist, through cli.js): its main process logs the parsed arguments and what it opens
mkdir -p ~/.config && printf -- '--ozone-platform=headless\n--disable-gpu\n' > ~/.config/electron-flags.conf
cp ~/.config/electron-flags.conf ~/.config/"$(sed -n 's/^name=//p' /usr/bin/code | tr -d ' ')"-flags.conf
code_run() {
  stop '[e]lectron[0-9]*/electron'; rm -rf "$work/ud"
  local out; out=$(timeout 25 code --log trace --user-data-dir "$work/ud" "$@" 2>&1 </dev/null)
  local log; log=$(cat "$work"/ud/logs/*/main.log 2>/dev/null)
  echo "out: ${out:0:200} | $(grep -o '\[debug\] args: {"_":\[[^]]*\]' <<<"$log" | head -1)"\
       "| $(grep -o 'pathsToOpen.*' <<<"$log" | grep -o '"path":"[^"]*"\|startLineNumber":[0-9]*' | tr '\n' ' ')"
}
check "code -- tunnel: its command tunnel" "code-tunnel" "$(code_run -- tunnel)"
check "code -- chat: its command chat" "subcommand 'chat'|no main" "$(code_run -- chat; echo no main)"
check "code -- ./tunnel: the file" "\"path\":\"$work/tunnel\"" "$(code_run -- ./tunnel)"
check "code -- ./chat: the file" "\"path\":\"$work/chat\"" "$(code_run -- ./chat)"
check "code -g -- ./f.txt:3: line 3 of the file" "\"path\":\"$work/f.txt\" startLineNumber\":3" "$(code_run -g -- ./f.txt:3)"
check "code --goto=./f.txt:3: a flag, the file is lost" '"_":\[\] \|  *$' "$(code_run --goto=./f.txt:3)"
check "code --diff -- ./a ./b: both files" "\"path\":\"$work/a\" \"path\":\"$work/b\"" "$(code_run --diff -- ./a ./b)"
check "code -- -: standard input" "Reading from stdin" "$(echo hi | code_run -- -)"
check "code --profile=p1 -- ./f.txt: the file" "\"path\":\"$work/f.txt\"" "$(code_run --profile=p1 -- ./f.txt)"
stop '[e]lectron[0-9]*/electron'

# Chromium (base::CommandLine)
chromium_run() {
  rm -rf "$work/ud" "$work/other"
  timeout 30 chromium --headless --no-sandbox --disable-gpu --password-store=basic --use-mock-keychain --no-first-run \
    --no-default-browser-check --user-data-dir="$work/ud" "$@" 2>/dev/null
  [ -e "$work/other" ] && echo "made $work/other"
}
check "chromium --dump-dom -- ./page.html: the page" "PAGE-ONE" "$(chromium_run --dump-dom -- ./page.html)"
check "chromium -- --user-data-dir=...: not a switch" "^$" "$(chromium_run --dump-dom -- --user-data-dir="$work/other")"
check "chromium --user-data-dir=... (no --): a switch" "made" "$(chromium_run --dump-dom --user-data-dir="$work/other" ./page.html)"
check "chromium --app=file://.../page.html: the app's page" "\"url\": \"file://$work/page.html\"" "$(
  rm -rf "$work/ud"; timeout 15 chromium --headless --no-sandbox --disable-gpu --password-store=basic \
    --use-mock-keychain --no-first-run --user-data-dir="$work/ud" --app="file://$work/page.html" \
    --remote-debugging-port=9333 >/dev/null 2>&1 & sleep 8; curl -s localhost:9333/json/list; wait)"

# Firefox (nsCommandLine, and CheckArg in nsAppRunner, which reads all words)
firefox -headless -CreateProfile "cr-p1 $work/fx-p1" >/dev/null 2>&1
firefox -headless -CreateProfile "cr-main $work/fx-main" >/dev/null 2>&1
firefox_run() {
  timeout 15 strace -f -qq -e trace=openat -e signal=none firefox -headless "$@" 2>&1 | grep -v ENOENT |
    grep -o "$work/page.html\|$work/fx-[a-z0-9]*/prefs.js\|$work/other/prefs.js" | sort -u | tr '\n' ' '
}
check "firefox -P cr-p1 ./page.html: the profile and the page" "fx-p1/prefs.js.*page.html|page.html.*fx-p1" \
  "$(firefox_run -P cr-p1 ./page.html)"
check "firefox --P cr-p1: the profile" "fx-p1/prefs.js" "$(firefox_run --P cr-p1 ./page.html)"
check "firefox -P cr-main -new-window ./page.html: the page" "page.html" "$(firefox_run -P cr-main -new-window ./page.html)"
check_not "firefox -P cr-main -- ./page.html: not opened" "page.html" "$(firefox_run -P cr-main -- ./page.html)"
mkdir -p "$work/other"
check "firefox -- -profile .../other: read as an option" "other/prefs.js" "$(firefox_run -- -profile "$work/other")"

# Zed (clap): what the CLI sends to the editor
zed_run() { timeout 10 strace -f -qq -e trace=write,sendto,sendmsg -e signal=none -s 300 zeditor "$@" </dev/null 2>&1 |
  grep -o "error:[^\"]*\|$work/[^\\\\\"]*\|/tmp/\.tmp[A-Za-z0-9]*\"" | grep -v socket | sort -u | tr '\n' ' '; }
check "zeditor -- ./a: the file" "$work/a" "$(zed_run -- ./a)"
check "zeditor -- --user-data-dir=...: a file" "$work/--user-data-dir" "$(zed_run -- --user-data-dir="$work/other")"
check "zeditor --diff ./a ./b: both" "$work/a.*$work/b|$work/b.*$work/a" "$(zed_run --diff ./a ./b)"
check "zeditor --diff -- ./a ./b: an error" "error" "$(zed_run --diff -- ./a ./b)"

# Telegram (its own parser): a second instance sends what it opens to the first
(timeout 120 Telegram >/dev/null 2>&1 &) ; sleep 12
telegram_run() { timeout 10 strace -f -y -qq -e trace=write,mkdir -e signal=none -s 200 Telegram "$@" 2>&1 |
  grep -o 'OPEN:[^"]*\|CMD:[^"]*\|mkdir("[^"]*' | tr '\n' ' '; }
check "Telegram -- tg://resolve?domain=x: opens it" "OPEN:tg://resolve\?domain=x;" "$(telegram_run -- 'tg://resolve?domain=x')"
check "Telegram -startintray: an option" "CMD:show" "$(telegram_run -startintray)"
check_not "Telegram -- -workdir ...: not an option" "mkdir(\"$work/other2" "$(telegram_run -- -workdir "$work/other2")"
check "Telegram -workdir ... (no --): an option" "mkdir\(\"$work/other2" "$(telegram_run -workdir "$work/other2")"
stop '[T]elegram'

# KeePassXC (QCommandLineParser): a second instance sends the files to open, or the lock, to the first
(timeout 60 keepassxc >/dev/null 2>&1 &) ; sleep 6
keepassxc_run() { timeout 8 strace -f -y -qq -e trace=write -e signal=none -s 200 keepassxc "$@" 2>&1 |
  grep 'socket:\[' | grep -o '".*"' | tr -d '\\0' | tr '\n' ' '; }
check "keepassxc -- ./db.dat: opens it" "db.dat" "$(keepassxc_run -- ./db.dat)"
check "keepassxc --minimized -- ./db.dat: opens it" "db.dat" "$(keepassxc_run --minimized -- ./db.dat)"
check "keepassxc -- --lock: a file, not the lock" "--lock" "$(keepassxc_run -- --lock)"
stop '[k]eepassxc'

# hyprlock (its own parser): it fails on what it doesn't read, before it needs a display
hyprlock_run() { timeout 5 hyprlock "$@" 2>&1 | head -3 | tr '\n' ' '; }
check "hyprlock --grace 5: read" "Config path error|Could not" "$(hyprlock_run --grace 5)"
check "hyprlock -g 5: read" "Config path error|Could not" "$(hyprlock_run -g 5)"
check "hyprlock --grace=5: not read" "Invalid argument" "$(hyprlock_run --grace=5)"
check "hyprlock -qv: not read" "Invalid argument" "$(hyprlock_run -qv)"
check "hyprlock --: not read" "Invalid argument" "$(hyprlock_run --)"

exit $failed
