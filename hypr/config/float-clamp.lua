-- Floating windows: keep them on screen + magnetic centring
--
-- Hyprland has no "clamp to monitor" option (general:snap only sticks to edges), and the Lua API has no drag-end event
-- So a light timer watches the
-- floating windows: once a window has stopped moving (same geometry for STABLE_TICKS ticks, after it was dropped)
--   1. centred on each axis where its centre is within CENTER_SNAP px of the
--      monitor centre (magnetic centring, per axis),
--   2. pulled back inside its monitor if it overflows

local TICK_MS      = 150
local STABLE_TICKS = 2     -- ~300 ms without movement = dropped
local CENTER_SNAP  = 48    -- in px
local MIN_SIZE     = 50    -- smaller = popup/tooltip, ignored

-- Classes that may leave the screen / must not be touched
local IGNORED = {
    -- ["some-class"] = true,
}

local last = {}            -- address format = { x, y, w, h, n }

local function xy(v)
    if type(v) == "table" then return v.x or v[1], v.y or v[2] end
    return v, v
end

local function adjust(w)
    local m = w.monitor
    if not m then return end
    local x, y = xy(w.at)
    local ww, wh = xy(w.size)
    local mx, my = xy(m.position or { m.x, m.y })
    local mw, mh = m.width, m.height
    if not (x and ww and mx and mw) then return end

    local nx, ny = x, y

    -- 1. Magnetic centring, per axis
    local cx, cy = mx + (mw - ww) / 2, my + (mh - wh) / 2
    if math.abs(x - cx) <= CENTER_SNAP then nx = math.floor(cx) end
    if math.abs(y - cy) <= CENTER_SNAP then ny = math.floor(cy) end

    -- 2. Clamp inside the monitor (top-left wins if the window is bigger)
    nx = math.max(mx, math.min(nx, mx + mw - ww))
    ny = math.max(my, math.min(ny, my + mh - wh))

    if nx ~= x or ny ~= y then
        hl.dispatch(hl.dsp.window.move({ x = nx, y = ny, window = w }))
    end
end

local function tick()
    local seen = {}
    for _, w in ipairs(hl.get_windows()) do
        local addr = w.address
        if addr and w.floating and w.mapped and not w.hidden
            and (w.fullscreen or 0) == 0 and not IGNORED[w.class] then
            local x, y = xy(w.at)
            local ww, wh = xy(w.size)
            if ww and ww >= MIN_SIZE and wh >= MIN_SIZE then
                seen[addr] = true
                local p = last[addr]
                if p and p.x == x and p.y == y and p.w == ww and p.h == wh then
                    p.n = p.n + 1
                    if p.n == STABLE_TICKS then adjust(w) end
                else
                    last[addr] = { x = x, y = y, w = ww, h = wh, n = 0 }
                end
            end
        end
    end
    for addr in pairs(last) do
        if not seen[addr] then last[addr] = nil end
    end
end

hl.timer(tick, { timeout = TICK_MS, type = "repeat" })

-- Last known spot of a floating window, from before anything else touched it
-- (stream-layout uses it to put a window back after its fake fullscreen)
local function last_geometry(addr)
    local p = last[addr]
    if p then return { x = p.x, y = p.y, w = p.w, h = p.h } end
end

return { last_geometry = last_geometry }
