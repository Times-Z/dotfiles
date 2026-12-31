-- Stream mode for ultrawide
-- Toggle: SUPER + SHIFT + S or hyprctl dispatch 'require("config.stream-layout").toggle'

local CONFIG = {
    -- "32:9" or "21:9" (see PRESETS)
    preset = "32:9",
    monitor = "DP-1",
    keybind   = "SUPER + SHIFT + S",
    workspace = "stream",

    -- height of top_right the bottom_right gets the rest
    right_split = 898,

    -- The three side slots. Put any app you want in each one, or set it to flse to leave it empty
    --   class   window class to grab (`hyprctl clients`), exact match
    --   title   optional, only grab windows whose title contains this text
    --   match   optional, function(window) -> bool, replaces class/title
    --   launch  optional, command run if no matching window is open
    --   close   optional, true = close it on exit if the mode launched it
    left = {
        class  = "brave-dashboard.twitch.tv__u_timeszed_stream-manager-Default",
        launch = "brave --app=https://dashboard.twitch.tv/u/timeszed/stream-manager",
        close  = true,
    },
    top_right = {
        class  = "com.obsproject.Studio",
        launch = "obs",
    },
    bottom_right = {
        class  = "sone",
        launch = "sone",
        close  = true,
    },

    -- Window classes placed in the middle
    game_classes = {
        ["com-ankamagames-wakfu-client-WakfuClient"] = true,
        ["gamescope"] = true,
        -- ["steam_app_123456"] = true,
    },

    -- hide/show the bar on the stream workspace (%s = monitor) or false
    bar = {
        hide = "wayle panel hide %s",
        show = "wayle panel show %s",
    },

    -- Optional restores floating windows after fake fullscreen
    float_clamp = "config.float-clamp",
}

local PRESETS = {
    ["32:9"] = { w = 5120, h = 1440, game_w = 2560, game_h = 1440 },
    ["21:9"] = { w = 3440, h = 1440, game_w = 1920, game_h = 1080 },
}

local preset = assert(PRESETS[CONFIG.preset], "stream-layout: unknown preset " .. tostring(CONFIG.preset))

local ok, clamp = pcall(require, CONFIG.float_clamp)
if not ok then clamp = nil end

local WS_NAME = CONFIG.workspace
local WS      = "name:" .. WS_NAME

local PANEL = { w = preset.w, h = preset.h }
local GAME  = {
    x = math.floor((preset.w - preset.game_w) / 2),
    y = math.floor((preset.h - preset.game_h) / 2),
    w = preset.game_w,
    h = preset.game_h,
}
local GAP   = 0

local SIDE_W  = GAME.x - GAP
local RIGHT_X = GAME.x + GAME.w + GAP
local RIGHT_W = PANEL.w - RIGHT_X
local TOP_H   = CONFIG.bottom_right and CONFIG.right_split or PANEL.h
local BOTTOM_Y = TOP_H + GAP

local function make_slot(name, app, x, y, w, h)
    if not app then return nil end
    local match = app.match or function(win)
        if win.class ~= app.class then return false end
        return not app.title or (win.title or ""):find(app.title, 1, true) ~= nil
    end
    return {
        name    = name,
        match   = match,
        launch  = app.launch,
        on_exit = app.close and "close" or nil,
        x = x, y = y, w = w, h = h,
    }
end

local SLOTS = {}
local function add(slot)
    if slot then SLOTS[#SLOTS + 1] = slot end
end
add(make_slot("left", CONFIG.left, 0, 0, SIDE_W, PANEL.h))
add(make_slot("game", { match = function(w) return CONFIG.game_classes[w.class] end },
              GAME.x, GAME.y, GAME.w, GAME.h))
add(make_slot("top_right", CONFIG.top_right, RIGHT_X, 0, RIGHT_W, TOP_H))
add(make_slot("bottom_right", CONFIG.bottom_right, RIGHT_X, BOTTOM_Y, RIGHT_W, PANEL.h - BOTTOM_Y))

local function ws_selector(name)
    return tonumber(name) or ("name:" .. name)
end

local function slot_of(w)
    for _, slot in ipairs(SLOTS) do
        if slot.match(w) then return slot end
    end
end

local function find(addr)
    for _, w in ipairs(hl.get_windows()) do
        if w.address == addr then return w end
    end
end

local function geometry(w, x, y, ww, wh)
    -- resize first hyprland resizes arond the centre
    hl.dispatch(hl.dsp.window.resize({ x = ww, y = wh, window = w }))
    hl.dispatch(hl.dsp.window.move({ x = x, y = y, window = w }))
end

local active  = false
local back_ws = nil
local saved   = {}         -- already open windows => original workspace
local opened  = {}         -- windows opened during the mode => slot
local used    = {}         -- slot name => window address

local fixing  = {}
local faked   = {}

local function take(w, slot, was_open)
    if used[slot.name] then return end
    used[slot.name] = w.address
    if was_open then
        saved[w.address] = w.workspace and w.workspace.name or back_ws
    else
        opened[w.address] = slot
    end
    hl.dispatch(hl.dsp.window.move({ workspace = WS, window = w, follow = false }))
    if not w.floating then
        hl.dispatch(hl.dsp.window.float({ action = "enable", window = w }))
    end
    geometry(w, slot.x, slot.y, slot.w, slot.h)
    -- Some apps resize themselves after opening so apply again
    local addr = w.address
    hl.timer(function()
        local win = active and find(addr)
        if win then geometry(win, slot.x, slot.y, slot.w, slot.h) end
    end, { timeout = 600, type = "oneshot" })
end

local function enable()
    local cur = hl.get_active_workspace()
    back_ws = cur and cur.name or "1"
    saved, opened, used = {}, {}, {}
    active = true

    for _, w in ipairs(hl.get_windows()) do
        if w.mapped and not w.hidden then
            local slot = slot_of(w)
            if slot then take(w, slot, true) end
        end
    end
    for _, slot in ipairs(SLOTS) do
        if slot.launch and not used[slot.name] then
            hl.exec_cmd(slot.launch)
        end
    end
    hl.dispatch(hl.dsp.focus({ workspace = WS }))
end

local function disable()
    active = false
    local back = ws_selector(back_ws or "1")

    for addr, ws in pairs(saved) do
        local w = find(addr)
        if w then
            hl.dispatch(hl.dsp.window.move({ workspace = ws_selector(ws), window = w, follow = false }))
            hl.dispatch(hl.dsp.window.float({ action = "disable", window = w }))
        end
    end
    for addr, slot in pairs(opened) do
        local w = find(addr)
        if w and slot.on_exit == "close" then
            hl.dispatch(hl.dsp.window.close({ window = w }))
        end
    end

    -- bring back anything left so the workspace goes away
    for _, w in ipairs(hl.get_windows()) do
        if w.workspace and w.workspace.name == WS_NAME then
            hl.dispatch(hl.dsp.window.move({ workspace = back, window = w, follow = false }))
            hl.dispatch(hl.dsp.window.float({ action = "disable", window = w }))
        end
    end

    saved, opened, used = {}, {}, {}
    hl.dispatch(hl.dsp.focus({ workspace = back }))
end

hl.on("window.open", function(w)
    if not active or not w then return end
    local addr = w.address
    hl.timer(function()
        if not active then return end
        local win = find(addr)
        if not win or saved[addr] or opened[addr] then return end
        local slot = slot_of(win)
        if slot then take(win, slot, false) end
    end, { timeout = 400, type = "oneshot" })
end)

hl.on("window.close", function(w)
    if not w or not w.address then return end
    local addr = w.address
    for name, a in pairs(used) do
        if a == addr then used[name] = nil end
    end
    saved[addr], opened[addr] = nil, nil
    fixing[addr], faked[addr] = nil, nil
end)

-- the fake fullscreen real fullscreen would cover the whole panel and hide the floating side windows
-- The app is told it's fullscreen, but stays a floating window in the game frame, then goes back to how it was
hl.on("window.fullscreen", function(w)
    if not w or not w.workspace or w.workspace.name ~= WS_NAME then return end
    local addr = w.address
    if fixing[addr] then return end
    local mode = w.fullscreen or 0

    -- Ignore the events our own dispatches trigger
    local function settle(fn)
        fixing[addr] = true
        fn()
        hl.timer(function() fixing[addr] = nil end, { timeout = 400, type = "oneshot" })
    end

    -- float/tile, fullscreen state and size interfere apply twice
    local function later(a, fn)
        hl.timer(function()
            local win = find(a)
            if win then fn(win) end
        end, { timeout = 150, type = "oneshot" })
    end

    local before = faked[addr]
    if before then
        -- Any event on a faked window means it's leaving fullscreen
        faked[addr] = nil
        settle(function()
            local spot = before.floating and (slot_of(w) or before.spot) or nil
            local function apply(win)
                if not before.floating then
                    if win.floating then
                        hl.dispatch(hl.dsp.window.float({ action = "disable", window = win }))
                    end
                elseif spot then
                    geometry(win, spot.x, spot.y, spot.w, spot.h)
                end
                hl.dispatch(hl.dsp.window.fullscreen_state({ internal = 0, client = 0, window = win }))
            end
            apply(w)
            later(addr, apply)
        end)
        return
    end

    if mode == 0 then return end

    -- floating spot comes from float-clamp
    faked[addr] = {
        floating = w.floating,
        spot     = w.floating and clamp and clamp.last_geometry(addr) or nil,
    }
    settle(function()
        local function apply(win)
            if not win.floating then
                hl.dispatch(hl.dsp.window.float({ action = "enable", window = win }))
            end
            hl.dispatch(hl.dsp.window.fullscreen_state({ internal = 0, client = 2, window = win }))
            geometry(win, GAME.x, GAME.y, GAME.w, GAME.h)
        end
        apply(w)
        later(addr, apply)
    end)
end)

if CONFIG.bar then
    local bar_hidden = false

    hl.on("workspace.active", function()
        local ws = hl.get_active_workspace()
        local want = ws ~= nil and ws.name == WS_NAME
        if want ~= bar_hidden then
            bar_hidden = want
            local cmd = want and CONFIG.bar.hide or CONFIG.bar.show
            hl.exec_cmd(cmd:format(CONFIG.monitor))
        end
    end)
end

local function toggle()
    if active then disable() else enable() end
end

hl.bind(CONFIG.keybind, toggle)

-- Tiled windows land in the game frame
hl.workspace_rule({
    workspace   = WS,
    gaps_out    = {
        top    = GAME.y,
        right  = PANEL.w - GAME.x - GAME.w,
        bottom = PANEL.h - GAME.y - GAME.h,
        left   = GAME.x,
    },
    gaps_in     = 0,
    no_border   = true,
    no_rounding = true,
})

return { enable = enable, disable = disable, toggle = toggle }
