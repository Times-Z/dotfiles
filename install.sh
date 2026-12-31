#!/bin/bash
set -e

REPO_URL="https://github.com/Times-Z/dotfiles.git"
REPO_NAME="dotfiles"

if [[ "${BASH_SOURCE[0]}" != "$0" || ! -f "$(dirname "${BASH_SOURCE[0]}")/pacman.txt" ]]; then
    echo "[INFO] Bootstrapping from remote..."
    
    TMPDIR=$(mktemp -d)
    
    if ! command -v git &> /dev/null; then
        sudo pacman -S --needed git
    fi
    
    git clone --depth=1 "$REPO_URL" "$TMPDIR/$REPO_NAME"
    exec bash "$TMPDIR/$REPO_NAME/install.sh" "$@"
    exit 0
fi

cd "$(dirname "$(realpath "${BASH_SOURCE[0]}")")"

if ! pacman -Qi base-devel &>/dev/null; then
    echo "[INFO] Installing base-devel (required for yay and AUR builds)..."
    sudo pacman -S --needed --noconfirm base-devel
fi

if ! command -v yay &> /dev/null; then
    echo "[INFO] yay not found, installing..."
    sudo pacman -S go
    git clone https://aur.archlinux.org/yay.git /tmp/yay
    (cd /tmp/yay && makepkg -si --noconfirm)
fi

if [ -f pacman.txt ]; then
    echo "[INFO] Installing pacman packages..."

    PKGS=$(grep -vE '^[ \t]*#' pacman.txt | xargs)

    set +e
    sudo pacman -Sy --needed --noconfirm $PKGS

    status=$?
    set -e

    if [ $status -ne 0 ]; then
        echo
        echo "[WARN] Conflicts detected. Switching to interactive mode..."
        sudo pacman -Syu --needed $PKGS < /dev/tty
    fi
else
    echo "[WARN] pacman.txt not found."
fi

if [ -f yay.txt ]; then
    echo "[INFO] Installing AUR packages..."

    YAY_PKGS=$(grep -vE '^[ \t]*#' yay.txt | xargs)

    set +e
    yay -Sy --needed --noconfirm $YAY_PKGS

    status=$?
    set -e

    if [ $status -ne 0 ]; then
        echo
        echo "[WARN] AUR conflicts detected. Switching to interactive mode..."
        yay -S --needed $YAY_PKGS < /dev/tty
    fi

else
    echo "[WARN] yay.txt not found."
fi


echo "[INFO] All packages installed."

echo "[INFO] Copying configuration files..."

copy_config() {
    local src=$1
    local dest=$2
    
    rm -rf "$dest"
    cp -rf "$src" "$dest"
    echo "[INFO] Copy $src to $dest"
}

CONFIG_DIRS=(
    autostart
    clipse
    fontconfig
    fuzzel
    gpicview
    gtk-4.0
    hu.irl.cameractrls
    hypr
    kitty
    lsfg-vk
    MangoHud
    nvim
    pipewire
    ranger
    streamrip
    sunshine
    systemd
    vkBasalt
    wayle
    wireplumber
    xdg-desktop-portal
)

for dir in "${CONFIG_DIRS[@]}"; do
    copy_config "$dir" "$HOME/.config/$dir"
done

mkdir -p "$HOME/.local/share/fonts"
cp -rf fonts/* "$HOME/.local/share/fonts/"
fc-cache -fv

cp -f .zshrc "$HOME/.zshrc"
cp -f .zprofile "$HOME/.zprofile"
cp -f .makepkg.conf "$HOME/.makepkg.conf"
cp -f brave-flags.conf "$HOME/.config/brave-flags.conf"
cp -f chromium-flags.conf "$HOME/.config/chromium-flags.conf"
cp -f user-dirs.dirs "$HOME/.config/user-dirs.dirs"
cp -f user-dirs.locale "$HOME/.config/user-dirs.locale"
sh -c "$(curl -fsSL https://raw.githubusercontent.com/ohmyzsh/ohmyzsh/master/tools/install.sh)"

echo "[INFO] Done!"
