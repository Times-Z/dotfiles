-- Stream mode, toggled with SUPER + SHIFT + S or hyprctl dispatch 'require("config.stream-layout").toggle'
--
-- Streaming a 32:9 screen doesn't work, so when I go live everything I need
-- gets gathered on a temporary "stream" workspace:
-- the game in the middle at a proper 16:9, and the tools I keep an eye on in the two side columns
-- If OBS, Sone or the Twitch stream manager aren't open yet, they're started and dropped in their spot as soon as their window shows up
--
--   0          1280                          3840       5120
--   ┌──────────┬─────────────────────────────┬──────────┐
--   │  Brave   │                             │   OBS    │ 898
--   │ (Twitch  │     Game 2k 2560x1440       ├──────────┤
--   │ manager) │      (16:9, captured)       │   Sone   │ 542
--   └──────────┴─────────────────────────────┴──────────┘
--

local clamp = require("config.float-clamp")

local WS_NAME = "stream"
local WS      = "name:" .. WS_NAME

local PANEL = { w = 5120, h = 1440 }
local GAME  = { x = 1280, y = 0, w = 2560, h = 1440 }
local GAP   = 0

local SIDE_W  = GAME.x - GAP                 -- 1280
local RIGHT_X = GAME.x + GAME.w + GAP        -- 3840
local OBS_H   = 898
local SONE_Y  = OBS_H + GAP                  -- 898

local TWITCH_URL = ""
local BRAVE_APP  = ""

-- Windows that count as "the game" and go in the middle
local GAME_CLASSES = {
    ["com-ankamagames-wakfu-client-WakfuClient"] = true,
    ["gamescope"] = true,
}

local SLOTS = {
    {
        name   = "brave",
        match  = function(w)
            return w.class == BRAVE_APP
                or (w.class == "brave-browser" and (w.title or ""):find("Twitch", 1, true))
        end,
        launch  = "brave --app=" .. TWITCH_URL,
        on_exit = "close",
        x = 0, y = 0, w = SIDE_W, h = PANEL.h,
    },
    {
        name    = "game",
        match   = function(w) return GAME_CLASSES[w.class] end,
        x = GAME.x, y = GAME.y, w = GAME.w, h = GAME.h,
    },
    {
        name    = "obs",
        match   = function(w) return w.class == "com.obsproject.Studio" end,
        launch  = "obs",
        x = RIGHT_X, y = 0, w = PANEL.w - RIGHT_X, h = OBS_H,
    },
    {
        name    = "sone",
        match   = function(w) return w.class == "sone" end,
        launch  = "sone",
        on_exit = "close",
        x = RIGHT_X, y = SONE_Y, w = PANEL.w - RIGHT_X, h = PANEL.h - SONE_Y,
    },
}

-- Small helpers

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
    -- Resize before moving: Hyprland resizes around the centre, which would
    -- push the window off the spot we just moved it to.
    hl.dispatch(hl.dsp.window.resize({ x = ww, y = wh, window = w }))
    hl.dispatch(hl.dsp.window.move({ x = x, y = y, window = w }))
end

-- What the mode remembers while it's on

local active  = false
local back_ws = nil        -- where I was before turning it on
local saved   = {}         -- windows that were already open, and the workspace they came from
local opened  = {}         -- windows that showed up while the mode was on
local used    = {}         -- which spots are already taken

-- Fake fullscreen bookkeeping (see the fullscreen handler further down)
local fixing    = {}       -- windows we're adjusting right now (ignore our own events)
local faked     = {}       -- windows in our fake fullscreen, and how they were before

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
    -- Some apps (Brave especially) tweak their own size right after opening, so the layout gets applied a second time once they've settled
    local addr = w.address
    hl.timer(function()
        local win = active and find(addr)
        if win then geometry(win, slot.x, slot.y, slot.w, slot.h) end
    end, { timeout = 600, type = "oneshot" })
end

-- Turning it on and off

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

    -- Windows that were already open go home, tiled
    for addr, ws in pairs(saved) do
        local w = find(addr)
        if w then
            hl.dispatch(hl.dsp.window.move({ workspace = ws_selector(ws), window = w, follow = false }))
            hl.dispatch(hl.dsp.window.float({ action = "disable", window = w }))
        end
    end
    -- The ones the mode opened and doesn't want to keep get closed
    for addr, slot in pairs(opened) do
        local w = find(addr)
        if w and slot.on_exit == "close" then
            hl.dispatch(hl.dsp.window.close({ window = w }))
        end
    end

    -- Everything else still on "stream" (OBS, the game, anything I opened there by hand) comes back with me, otherwise the workspace would never empty and go away
    for _, w in ipairs(hl.get_windows()) do
        if w.workspace and w.workspace.name == WS_NAME then
            hl.dispatch(hl.dsp.window.move({ workspace = back, window = w, follow = false }))
            hl.dispatch(hl.dsp.window.float({ action = "disable", window = w }))
        end
    end

    saved, opened, used = {}, {}, {}
    hl.dispatch(hl.dsp.focus({ workspace = back }))
end

-- A window opening while the mode is on (one the mode launched, or a game I start afterwards) gets put in its spot, after a short wait so it has time to settle on its own size first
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

-- Real fullscreen would cover the whole 32:9 panel, and even a maximized
-- window makes Hyprland treat the workspace as fullscreen and hide every
-- floating window (Brave, OBS, Sone...). So on "stream", fullscreen is faked:
-- the app is told it's fullscreen (no title bar, games keep their fullscreen
-- behaviour), but for Hyprland it stays a normal window, which we float into
-- the middle column ourselves. When it leaves fullscreen it goes back to how
-- it was: tiled, or floating in its previous spot.

hl.on("window.fullscreen", function(w)
    if not w or not w.workspace or w.workspace.name ~= WS_NAME then return end
    local addr = w.address
    if fixing[addr] then return end
    local mode = w.fullscreen or 0

    -- Our own dispatches fire this event again, so the window is left alone
    -- for a moment while we rearrange it.
    local function settle(fn)
        fixing[addr] = true
        fn()
        hl.timer(function() fixing[addr] = nil end, { timeout = 400, type = "oneshot" })
    end

    -- Switching between floating and tiled, the fullscreen state and the size
    -- all step on each other's toes, so everything is applied a second time
    -- once the window has caught up.
    local function later(a, fn)
        hl.timer(function()
            local win = find(a)
            if win then fn(win) end
        end, { timeout = 150, type = "oneshot" })
    end

    local before = faked[addr]
    if before then
        -- Any fullscreen event on a faked window means it's on its way out:
        -- the app dropping fullscreen itself, or the toggle key pressed again.
        faked[addr] = nil
        settle(function()
            -- Switching floating/tiled resets the fullscreen state, so that
            -- comes first and the state is set afterwards.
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

    -- Remember how it was. If it was floating, its spot comes from
    -- float-clamp: by now Hyprland has already blown the window up.
    faked[addr] = {
        floating = w.floating,
        spot     = w.floating and clamp.last_geometry(addr) or nil,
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

-- The Wayle bar would eat 50 px at the top, so it hides itself whenever I'm looking at "stream" and comes back as soon as I switch elsewhere
local MONITOR  = "DP-1"
local bar_hidden = false

local function sync_bar()
    local ws = hl.get_active_workspace()
    local want = ws ~= nil and ws.name == WS_NAME
    if want ~= bar_hidden then
        bar_hidden = want
        hl.exec_cmd("wayle panel " .. (want and "hide " or "show ") .. MONITOR)
    end
end

hl.on("workspace.active", sync_bar)

local function toggle()
    if active then disable() else enable() end
end

hl.bind("SUPER + SHIFT + S", toggle)

-- Rules for the "stream" workspace itself
hl.workspace_rule({
    workspace   = WS,
    gaps_out    = { top = 0, right = PANEL.w - GAME.x - GAME.w, bottom = 0, left = GAME.x },
    gaps_in     = 0,
    no_border   = true,
    no_rounding = true,
})

return { enable = enable, disable = disable, toggle = toggle }
