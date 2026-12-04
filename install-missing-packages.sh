#!/bin/sh
# Shared policy, also shipped as SimpleSuite's install-missing-packages.sh.
# Never call a package manager outside this boundary from an installer.
set -eu
export LC_ALL=C

die() { printf 'Dependency installation refused: %s\n' "$*" >&2; exit 1; }

protected_package() {
    case ${1%%:*} in
        # SF2 instrument samples are application data, not display fonts.
        *soundfont*|timgm6mb-soundfont) return 1 ;;
        *font*|*freetype*|ttf-*|otf-*|xfonts-*|*theme*|*icon-theme*|\
        *mesa*|*libdrm*|*vulkan*|*nvidia*|*nouveau*|*amdgpu*|\
        linux-*|kernel*|*firmware*|intel-microcode|amd64-microcode|\
        xserver-*|xorg-*|systemd*|libsystemd*|udev|libudev*|\
        libc6|libc6-dbg|libc-bin|libgcc-s*|libstdc++6*|\
        pulseaudio|pipewire|pipewire-pulse|pipewire-pulseaudio|wireplumber)
            return 0 ;;
    esac
    return 1
}

snapshot() {
    dpkg-query -W -f='${Package} ${Version} ${Architecture} ${db:Status-Status}\n' \
        > "$work/status.raw" || die 'cannot read the installed package database.'
    sort "$work/status.raw"
}

# APT calls this under its transaction lock, immediately before dpkg. Protocol 3
# includes architecture, versions, removals and configure-only operations.
if [ "${1-}" = --apt-hook ]; then
    work=$2
    IFS= read -r header || die 'APT supplied no transaction to validate.'
    [ "$header" = 'VERSION 3' ] || die "unsupported APT hook protocol: $header"
    config_end=0
    while IFS= read -r config; do
        if [ -z "$config" ]; then config_end=1; break; fi
    done
    [ "$config_end" = 1 ] || die 'truncated APT transaction header.'
    snapshot > "$work/current"
    awk '
        FILENAME==ARGV[1] { if ($4 == "installed") original[$1 ":" $3]=$2; next }
        $4 == "installed" { current[$1 ":" $3]=$2 }
        END {
            for (p in original) if (!(p in current) || current[p] != original[p]) {
                print "Existing package changed since simulation: " p > "/dev/stderr"; bad=1
            }
            exit bad
        }
    ' "$work/before" "$work/current" || die 'package state changed; rerun the installer.'
    actions=0
    while read -r package old old_arch old_multi direction new new_arch new_multi action extra; do
        [ -n "$package" ] || continue
        [ -z "$extra" ] && [ -n "$action" ] || die 'unrecognized APT transaction action.'
        actions=$((actions + 1))
        # No action at all is allowed against a package present at entry, even
        # a same-version reinstall or an unrelated pending configuration.
        if awk -v p="$package" '$1==p && $4=="installed" {found=1} END {exit !found}' "$work/before"; then
            die "APT would alter existing package $package ($old -> $new; $action)."
        fi
        [ "$action" != '**REMOVE**' ] && [ "$new" != - ] || die "APT would remove $package."
        awk -v p="$package" -v v="$new" -v a="$new_arch" \
            '$1==p && $2==v && $3==a {found=1} END {exit !found}' \
            "$work/approved" || die "APT changed the reviewed plan: $package $new."
        protected_package "$package" && die "protected host component: $package."
        case "$action" in
            '**CONFIGURE**') continue ;;
            /*.deb) ;;
            *) die "unrecognized APT action for $package: $action" ;;
        esac
        dpkg-deb --contents "$action" > "$work/contents" || die "cannot inspect $package."
        if grep -Eq '[[:space:]]\./(etc/(fonts|fontconfig|gtk[^/]*|qt[^/]*)(/|$)|usr/(local/)?share/(fonts|fontconfig|themes)(/|$)|usr/share/icons/[^/]+/(index.theme|cursors)(/|$)|lib/firmware/|boot/)' "$work/contents"; then
            die "$package writes protected fonts, rendering, themes, firmware or boot files."
        fi
        # A new package using Replaces must not overwrite files of an installed
        # provider (or an unowned local file) while leaving its version intact.
        awk '$1 !~ /^d/ {
            path=$0
            for (i=0; i<5; i++) sub(/^[^ \t]+[ \t]+/, "", path)
            sub(/ -> .*$/, "", path); sub(/ link to .*$/, "", path)
            print path
        }' "$work/contents" > "$work/paths"
        while IFS= read -r path; do
            case $path in
                ./*) path=/${path#./} ;;
                *) die "unrecognized archive path in $package: $path" ;;
            esac
            case $path in */../*|*/..|*//*|*[\?\*\[]*) die "unsafe archive path in $package: $path" ;; esac
            if [ -e "$path" ] || [ -L "$path" ] || dpkg-query -S "$path" >/dev/null 2>&1; then
                die "$package would overwrite an existing file: $path"
            fi
        done < "$work/paths"
        control=$(mktemp -d "$work/control.XXXXXX")
        dpkg-deb --control "$action" "$control" || die "cannot inspect $package maintainer scripts."
        for script in preinst postinst prerm postrm config triggers; do
            [ ! -f "$control/$script" ] || {
                if grep -Eiq 'fc-cache|/etc/fonts|/usr/share/fonts|fontconfig|freetype|gsettings[[:space:]]+(set|reset)|dconf[[:space:]]+(write|load|reset)|gtk-update-icon-cache|update-(fonts|alternatives).*([[:space:]]fonts|x-cursor-theme)' "$control/$script"; then
                    die "$package has a maintainer action affecting fonts or desktop appearance."
                fi
            }
        done
    done
    [ "$actions" -gt 0 ] || die 'APT supplied no package actions.'
    : > "$work/hook-ran"
    exit 0
fi

family=${1-}
[ -n "$family" ] || die 'supply a package family followed by package names.'
shift
case $family in
    debian|arch|fedora|alpine|void|suse|freebsd|macos|gentoo|yum) ;;
    *) die "unknown package family: $family" ;;
esac

# Other package managers lack a verified commit-time guard in this installer.
# Fail closed instead of relying on --needed/no-upgrade or parsing a dry run
# and then letting a second, unconstrained solver mutate the host.
if [ "$family" != debian ]; then
    missing=
    for package do
        case $family in
            arch) pacman -Q "$package" >/dev/null 2>&1 && continue ;;
            fedora|suse|yum) rpm -q --whatprovides "$package" >/dev/null 2>&1 && continue ;;
            alpine) apk info -e "$package" >/dev/null 2>&1 && continue ;;
            void) xbps-query "$package" >/dev/null 2>&1 && continue ;;
            freebsd) pkg info -e "$package" >/dev/null 2>&1 && continue ;;
            macos) env HOMEBREW_NO_AUTO_UPDATE=1 brew list "$package" >/dev/null 2>&1 && continue ;;
        esac
        missing="$missing $package"
    done
    [ -n "$missing" ] || exit 0
    die "$family automatic installation has no verified no-change transaction guard. Missing:$missing. Provision these dependencies separately, then rerun. No package-manager transaction was executed."
fi

for tool in apt-get apt-config dpkg dpkg-query dpkg-deb awk sort; do
    command -v "$tool" >/dev/null 2>&1 || die "required safety tool is missing: $tool"
done

missing=
for package do
    # Accept only literal Debian package names, never APT removal/version/regex
    # expressions, local archives or caller-supplied package-manager options.
    case $package in
        ''|-*|*[!a-z0-9+.:-]*|*-) die "invalid literal package name: $package" ;;
    esac
    case $package in [a-z0-9]*) ;; *) die "invalid literal package name: $package" ;; esac
    case $package in *:*)
        base=${package%%:*}; arch=${package#*:}
        case $base:$arch in :*|*:|*:*:*) die "invalid package architecture: $package" ;; esac ;;
    esac
    status=$(dpkg-query -W -f='${db:Status-Status}' "$package" 2>/dev/null || true)
    [ "$status" != installed ] || continue
    protected_package "$package" && die "missing protected host component $package; provision it separately."
    case " $missing " in *" $package "*) ;; *) missing="$missing $package" ;; esac
done
[ -n "$missing" ] || { printf 'All requested packages are already installed.\n'; exit 0; }

# Root owns the plan and hook so no process belonging to another user can
# change the checked transaction between simulation and commit.
if [ "$(id -u)" -ne 0 ]; then
    command -v sudo >/dev/null 2>&1 || die 'root or sudo is required to install missing dependencies.'
    case ${SCRIPTORIUM_NONINTERACTIVE:-${SIMPLESUITE_NONINTERACTIVE:-${SIMPLETERM_NONINTERACTIVE:-${SIMPLEPLAY_NONINTERACTIVE:-${SIMPLEPDF_NONINTERACTIVE:-0}}}}} in
        1) exec sudo -n /bin/sh "$0" "$family" "$@" ;;
        0) exec sudo /bin/sh "$0" "$family" "$@" ;;
        *) die 'noninteractive mode must be 0 or 1.' ;;
    esac
fi
umask 077
work=$(mktemp -d /tmp/scriptorium-packages.XXXXXXXXXX)
trap 'rm -rf -- "$work"' 0
trap 'exit 1' HUP INT TERM
dpkg --audit > "$work/audit"
[ ! -s "$work/audit" ] || { cat "$work/audit" >&2; die 'dpkg has unfinished work; resolve it separately first.'; }
snapshot > "$work/before"
# Deliberate word splitting of the validated literal names above.
# shellcheck disable=SC2086
set -- $missing
printf 'Simulating missing dependency installation: %s\n' "$*"
if ! apt-get install --simulate --no-upgrade --no-remove --no-install-recommends \
    -o APT::Install-Suggests=false -o APT::Get::AutomaticRemove=false \
    "$@" > "$work/simulation" 2>&1; then
    cat "$work/simulation" >&2
    die 'APT dependency conflict. Existing packages will not be changed. Review the missing SDK/runtime and repository versions separately; no repair or upgrade was attempted.'
fi
cat "$work/simulation"
awk '
    FILENAME==ARGV[1] { if ($4=="installed") installed[$1]=1; next }
    /^(Remv|Purg) / { print "Forbidden package removal: " $0 > "/dev/stderr"; bad=1 }
    /^Inst / {
        p=$2; sub(/:.*/, "", p)
        if (p in installed || $3 ~ /^\[/) { print "Forbidden change to installed package: " $0 > "/dev/stderr"; bad=1 }
        v=$3; if (v !~ /^\(/) {bad=1; next}; sub(/^\(/,"",v)
        arch=""
        for (i=4; i<=NF; i++) if ($i ~ /^\[[a-z0-9][a-z0-9-]*\]\)$/) {
            arch=$i; sub(/^\[/,"",arch); sub(/\]\)$/, "",arch)
        }
        if (arch=="") { print "Unrecognized package architecture: " $0 > "/dev/stderr"; bad=1 }
        print p, v, arch
    }
    /^Conf / { p=$2; sub(/:.*/,"",p); if (p in installed) bad=1 }
    /^[0-9]+ upgraded,/ {
        summary=1
        if ($1 != 0 || $0 !~ /, 0 to remove/ || $0 ~ /[1-9][0-9]* downgraded/) bad=1
    }
    END {
        if (!summary) print "No recognizable APT transaction summary." > "/dev/stderr"
        exit (bad || !summary)
    }
' "$work/before" "$work/simulation" > "$work/approved" || \
    die 'APT would upgrade, downgrade, reinstall, configure or remove an existing package. The simulation above identifies the dependency conflict; no package transaction was executed.'
while read -r package version arch; do
    protected_package "$package" && die "APT requires protected host component $package. No package transaction was executed."
done < "$work/approved"
[ -s "$work/approved" ] || die 'APT did not propose installing the missing dependencies.'
snapshot > "$work/current"
cmp -s "$work/before" "$work/current" || die 'package state changed during simulation; rerun.'
cp "$0" "$work/guard"
printf '#!/bin/sh\nexec /bin/sh "%s/guard" --apt-hook "%s"\n' "$work" "$work" > "$work/apt-hook"
chmod 0700 "$work/apt-hook"
# Validate payloads before existing debconf preconfiguration hooks can execute
# a new package's config script. Preserve the administrator's hooks afterwards.
apt-config dump > "$work/apt-config"
printf '#clear DPkg::Pre-Install-Pkgs;\nDPkg::Pre-Install-Pkgs:: "%s";\n' \
    "$work/apt-hook" > "$work/guard.conf"
awk 'tolower($1)=="dpkg::pre-install-pkgs::" {print}' \
    "$work/apt-config" >> "$work/guard.conf"
# The reviewed versions constrain the second solver; the hook also rejects
# added dependencies, architecture/provider substitutions and concurrent changes.
set --
while read -r package version arch; do
    if [ "$arch" = all ]; then
        set -- "$@" "$package=$version"
    else
        set -- "$@" "$package:$arch=$version"
    fi
done < "$work/approved"
env DEBIAN_FRONTEND=noninteractive NEEDRESTART_MODE=l apt-get install -y \
    --no-upgrade --no-remove --no-install-recommends \
    -o APT::Install-Suggests=false -o APT::Get::AutomaticRemove=false \
    -c "$work/guard.conf" \
    -o "DPkg::Tools::Options::$work/apt-hook::Version=3" \
    -o "DPkg::Tools::Options::$work/apt-hook::InfoFD=0" "$@"
[ -f "$work/hook-ran" ] || die 'APT did not run the required transaction guard.'
printf 'Installed only reviewed missing dependencies.\n'
