# kernel/ (GPL-2.0)

Everything in this folder is licensed GPL-2.0 (`LICENSE`), not MIT.

Kernel configuration fragments and patches for Nightbase boxes go here. There
are none yet: the ASIAIR Plus (RK3568) uses Armbian's
`linux-image-current-rockchip64` package as built, pinned by version and
SHA-256 in `boxes/asiair-plus-rk3568/pins.env`.

Read from the pinned package's `boot/config-6.18.43-current-rockchip64`
(2026-12-26): `CONFIG_PWM_GPIO=m` (the 12 V ports, as a module),
`CONFIG_LEDS_GPIO=y`, `CONFIG_KEYBOARD_GPIO=y`, `CONFIG_BRCMFMAC=m`,
`CONFIG_BT_HCIUART=m` with `CONFIG_BT_HCIUART_BCM=y`, `CONFIG_MEMCG=y`;
`CONFIG_INPUT_PWM_BEEPER` is **not set** (the buzzer would be driven through
its PWM channel instead). Whether any of this works on the box is
unverified: nothing has booted.
