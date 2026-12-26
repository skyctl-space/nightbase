# kernel/ (GPL-2.0)

Everything in this folder is licensed GPL-2.0 (`LICENSE`), not MIT.

Kernel configuration fragments and patches for Nightbase boxes go here. There
are none yet: the ASIAIR Plus (RK3568) uses Armbian's
`linux-image-current-rockchip64` package as built, pinned by version and
SHA-256 in `boxes/asiair-plus-rk3568/pins.env`.

Planned (unverified, nothing built): the kernel's own `pwm-gpio` driver
(Linux 6.11 and later, `CONFIG_PWM_GPIO`) for the 12 V ports, `gpio-leds`,
`gpio-keys`, `pwm-beeper`. Whether Armbian's build has each of these enabled
must be checked from the package's `config-*` file before the device tree
relies on it.
