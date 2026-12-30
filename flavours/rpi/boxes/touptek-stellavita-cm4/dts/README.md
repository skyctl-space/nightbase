# boxes/touptek-stellavita-cm4/dts/ (GPL-2.0)

Everything in this folder is licensed GPL-2.0 (`LICENSE`), not MIT.

`nightbase-touptek-stellavita.dts` is the overlay the image build compiles to
`overlays/nightbase-touptek-stellavita.dtbo` on the boot partition: four `pwm-gpio`
nodes (`pwm-dc1` to `pwm-dc4`) for the 12 V outputs, all low until user space
decides. It is written for Nightbase from the kernel's `pwm-gpio` binding; it
contains nothing from open-astro's repository. Not run on a real unit.
