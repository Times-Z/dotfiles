<div align="center">

# dotfiles

My Arch Linux config with Hyprland, on a 49" 32:9 screen. I use it every day for dev, games and streaming.

[![Arch Linux](https://img.shields.io/badge/Arch_Linux-883696?style=flat-square&logo=archlinux&logoColor=c4c7c5&labelColor=2a2a40)](https://archlinux.org)
[![Hyprland](https://img.shields.io/badge/Hyprland-883696?style=flat-square&logo=hyprland&logoColor=c4c7c5&labelColor=2a2a40)](https://hyprland.org)
[![Wayland](https://img.shields.io/badge/Wayland-883696?style=flat-square&logo=wayland&logoColor=c4c7c5&labelColor=2a2a40)](https://wayland.freedesktop.org)

<a href=".assets/hero.webp"><img src=".assets/hero.webp" alt="Desktop" width="100%"></a>

<img src=".assets/bar-left.webp" alt="Bar, left side" height="34">&nbsp;&nbsp;&nbsp;<img src=".assets/bar-right.webp" alt="Bar, right side" height="34">

</div>

<a id="stack"></a>
<img src=".assets/h-stack.svg" alt="Stack" height="40">

- [Hyprland](hypr/), configured in Lua, with hyprlock, hypridle and hyprpaper
- [Wayle](wayle/) for the bar, the dashboard and notifications
- [Fuzzel](fuzzel/) as launcher, [clipse](clipse/) for clipboard history
- [kitty](kitty/) with the CaskaydiaCove Nerd Font Code font, [zsh](.zshrc) with oh-my-zsh, [Neovim](nvim/)
- [PipeWire](pipewire/) and [WirePlumber](wireplumber/) for audio
- [MangoHud](MangoHud/), [vkBasalt](vkBasalt/), [lsfg-vk](lsfg-vk/) and gamescope for games, [Sunshine](sunshine/) to stream them

<a id="features"></a>
<img src=".assets/h-features.svg" alt="Features" height="40">

The Hyprland config is in Lua. It is split into small files in `hypr/config/` (bindings, rules, animations...).

The bar is Wayle. I made two custom modules: one shows the battery of my mouse, the other one is `system-check`. (currently not possible to use both in the same time...)

`system-check` checks the health of the system: systemd units and services, clock, btrfs (scrub and free space), disks, snapper, zombie processes, and pacman/AUR updates. In the bar, the icon changes when there is a problem. Left click opens the TUI, right click starts the updates.

<img src=".assets/system-check.anim.webp" alt="system-check" width="100%">

For screenshots I use [`hypr/scripts/screenshot`](hypr/scripts/screenshot) (grim, slurp, satty, tesseract). It can take an area, a window or the whole screen. You can edit the image in Satty, or use OCR to copy the text.

The screen does not lock or turn off when music is playing, when a game is running, or during a Sunshine stream. My screen is OLED, so with music only, it still locks and turns off after 30 minutes.

For audio, there is a virtual mic "Wave 3 Clean" with noise removal (high-pass, RNNoise, gate, compressor). There are also WirePlumber rules for my FiiO K11 DAC and for Bluetooth headsets.

Other scripts in `hypr/scripts/`: switch workspaces, keep Steam Big Picture in fullscreen after a game, use my phone as a webcam (scrcpy), and start local llama.cpp models.

<a id="screenshots"></a>
<img src=".assets/h-screenshots.svg" alt="Screenshots" height="40">

<table>
  <tr>
    <td width="50%"><img src=".assets/launcher.webp" alt="Fuzzel"></td>
    <td width="50%"><img src=".assets/lockscreen.webp" alt="Lockscreen"></td>
  </tr>
  <tr>
    <td align="center"><img src=".assets/dashboard.webp" alt="Dashboard" height="420"></td>
    <td align="center"><img src=".assets/notif-panel.webp" alt="Notifications" height="420"></td>
  </tr>
  <tr>
    <td><img src=".assets/clipboard.webp" alt="clipse"></td>
    <td><img src=".assets/satty.webp" alt="Satty"></td>
  </tr>
</table>

Fuzzel, hyprlock, Wayle dashboard and notifications, clipse, Satty.

<a id="install"></a>
<img src=".assets/h-install.svg" alt="Install" height="40">

Warning: `install.sh` deletes the folders with the same name in `~/.config` before it copies mine. Make a backup first.

For a new install, you can use my archinstall config. You only need to set the user and the disk:

```bash
curl -o /tmp/user_configuration.json https://raw.githubusercontent.com/Times-Z/dotfiles/refs/heads/main/user_configuration.json
archinstall --config /tmp/user_configuration.json
```

Then install the dotfiles. The script installs yay, the packages from [`pacman.txt`](pacman.txt) and [`yay.txt`](yay.txt), the configs, the fonts and oh-my-zsh:

```bash
curl -fsSL https://raw.githubusercontent.com/Times-Z/dotfiles/main/install.sh | bash -s --
```

Some system files are in [`etc/`](etc/). This script replaces files in `/etc`, so use it only on a new install:

```bash
sudo ./install_system.sh
```

To update the package lists, run `./update_list.sh`.

<a id="keybinds"></a>
<img src=".assets/h-keybinds.svg" alt="Keybinds" height="40">

| Keys | Action |
|---|---|
| `Ctrl Alt T` | kitty |
| `Alt Space` | fuzzel |
| `Alt C` | clipboard history |
| `Super E` | nautilus |
| `Super ;` | emoji picker |
| `Ctrl Alt Q` | close window |
| `Super W` | maximize |
| `Super D` | toggle floating |
| `Super L` | lock |
| `Super M` | exit Hyprland |
| `Super Tab` / `Super Shift Tab` | next / previous workspace |
| `Super Shift 1-6` | move window to workspace (AZERTY) |
| `Super` + arrows | move focus |
| `Super` + left / right click | move / resize window |
| `Print` | screenshot of an area, to the clipboard |
| `Shift Print` | screenshot of an area, open in Satty |
| `Ctrl Print` | screenshot of the active window |
| `Alt Print` | screenshot of the whole screen |
| `Super Print` | OCR, text to the clipboard |
| `Super Shift Print` | color picker |

All the bindings are in [`hypr/config/bindings.lua`](hypr/config/bindings.lua).

<a id="credits"></a>
<img src=".assets/h-credits.svg" alt="Credits" height="40">

Wallpaper: [Pixel_Bat](https://steamcommunity.com/sharedfiles/filedetails/?id=3662162362) by javi, (Wallpaper Engine workshop).

<br>
<div align="center">
<img src=".assets/palette.svg" alt="palette" width="288">
</div>
