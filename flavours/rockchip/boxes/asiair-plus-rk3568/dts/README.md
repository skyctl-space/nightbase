# boxes/asiair-plus-rk3568/dts/ (GPL-2.0)

Everything in this folder is licensed GPL-2.0 (`LICENSE`), not MIT.

The device tree for the ASIAIR Plus (RK3568) goes here. **There is none
yet.** It will describe the four 12 V ports as one `pwm-gpio` node each
(`pwm-dc1` to `pwm-dc4`, the node names `box.json` looks for), the LEDs
(`gpio-leds`, labels `airplus:*`), the button (`gpio-keys`), the buzzer and
the USB power enables, keeping every 12 V port off until user space decides.

It will be derived from the device tree that OpenAstro recovered from a
working unit (GPL-2.0,
[open-astro/araos-zwo-asiair-plus-rk3568](https://github.com/open-astro/araos-zwo-asiair-plus-rk3568)),
with that file's header and attribution kept. Until a tree here has booted on
a real unit, nothing in `box.json` about nodes is verified.
