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
    },
    render = {
        direct_scanout = 2,
        cm_sdr_eotf    = "gamma2.2",
    },
})
