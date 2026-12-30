local mainMod = "SUPER"
local ctrl = "CTRL"
local alt = "ALT"

-- Launchers
hl.bind(ctrl .. " + " .. alt .. " + T", hl.dsp.exec_cmd("kitty"))
hl.bind(ctrl .. " + " .. alt .. " + Q", hl.dsp.window.close())
hl.bind(mainMod .. " + E", hl.dsp.exec_cmd("nautilus --new-window ~"))
hl.bind(alt .. " + space", hl.dsp.exec_cmd("fuzzel --show drun"))
hl.bind(alt .. " + C", hl.dsp.exec_cmd("kitty --class clipse -e clipse"))
hl.bind(mainMod .. " + semicolon", hl.dsp.exec_cmd("smile"))

-- Screenshots
local screenshot = "~/.config/hypr/scripts/screenshot"
hl.bind("PRINT", hl.dsp.exec_cmd(screenshot .. " area"))                        -- area -> clipboard only (notification: save / annotate)
hl.bind("SHIFT + PRINT", hl.dsp.exec_cmd(screenshot .. " edit"))                -- area -> satty
hl.bind(ctrl .. " + PRINT", hl.dsp.exec_cmd(screenshot .. " window"))             -- active window
hl.bind(alt .. " + PRINT", hl.dsp.exec_cmd(screenshot .. " output"))            -- full monitor, instant (games)
hl.bind(mainMod .. " + PRINT", hl.dsp.exec_cmd(screenshot .. " ocr"))           -- area -> text (OCR) to clipboard
hl.bind(mainMod .. " + SHIFT + PRINT", hl.dsp.exec_cmd("hyprpicker -a -n"))      -- color picker

-- Window management
hl.bind(mainMod .. " + W", hl.dsp.window.fullscreen({mode = 1}))
hl.bind(mainMod .. " + L", hl.dsp.exec_cmd("hyprlock"))
hl.bind(mainMod .. " + D", hl.dsp.window.float({action = "toggle"}))
hl.bind(mainMod .. " + M", hl.dsp.exit())

-- Workspace cycling (scripts)
hl.bind(mainMod .. " + TAB", hl.dsp.exec_cmd("~/.config/hypr/scripts/ws-cycle next"))
hl.bind(mainMod .. " + SHIFT + TAB", hl.dsp.exec_cmd("~/.config/hypr/scripts/ws-cycle prev"))

-- Move active window to workspace
hl.bind(mainMod .. " + SHIFT + ampersand", hl.dsp.window.move({workspace = 1}))
hl.bind(mainMod .. " + SHIFT + eacute", hl.dsp.window.move({workspace = 2}))
hl.bind(mainMod .. " + SHIFT + quotedbl", hl.dsp.window.move({workspace = 3}))
hl.bind(mainMod .. " + SHIFT + apostrophe", hl.dsp.window.move({workspace = 4}))
hl.bind(mainMod .. " + SHIFT + parenleft", hl.dsp.window.move({workspace = 5}))
hl.bind(mainMod .. " + SHIFT + minus", hl.dsp.window.move({workspace = 6}))
hl.bind(mainMod .. " + SHIFT + e", hl.dsp.window.move({workspace = "name:stream"}))

-- Move focus with arrow keys
hl.bind(mainMod .. " + left", hl.dsp.focus({direction = "left"}))
hl.bind(mainMod .. " + right", hl.dsp.focus({direction = "right"}))
hl.bind(mainMod .. " + up", hl.dsp.focus({direction = "up"}))
hl.bind(mainMod .. " + down", hl.dsp.focus({direction = "down"}))

-- Move/resize windows with mouse
hl.bind(mainMod .. " + mouse:272", hl.dsp.window.drag(), {mouse = true})
hl.bind(mainMod .. " + mouse:273", hl.dsp.window.resize(), {mouse = true})
