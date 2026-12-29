-- Steam Big Picture : fix fullscreen after a game exit

local function is_big_picture(w)
    if not w or w.class ~= "steam" then
        return false
    end
    local title = (w.title or ""):lower()
    return title:find("big", 1, true) ~= nil and title:find("picture", 1, true) ~= nil
end

local function restore_fullscreen()
    local w = hl.get_active_window()
    if is_big_picture(w) and (w.fullscreen or 0) == 0 then
        hl.dispatch(hl.dsp.window.fullscreen({ mode = 0, window = w }))
    end
end

local RETRIES_MS = { 120, 600, 1500 }

local function schedule_restore()
    for _, timeout in ipairs(RETRIES_MS) do
        hl.timer(restore_fullscreen, { timeout = timeout, type = "oneshot" })
    end
end

hl.on("window.active", function(w)
    if is_big_picture(w) then
        schedule_restore()
    end
end)

hl.on("window.close", function()
    schedule_restore()
end)
