hl.config({
    general = {
        gaps_in  = 10,
        gaps_out = 10,

        border_size = 4,

        col = {
            active_border   = "rgba(883696ff)",
            inactive_border = "rgba(595959aa)",
        },

        allow_tearing = false,

        layout = "dwindle",

        -- Magnetic edges for floating windows (see float-clamp.lua for keep-on-screen + magnetic centring)
        snap = {
            enabled = true,
            monitor_gap = 20,
            window_gap = 10,
        }
    },
    render = {
        direct_scanout = 2,
        cm_sdr_eotf    = "gamma2.2",
    },
})
