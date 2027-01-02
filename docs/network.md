# Network and login

**Not verified on hardware.**

## Hotspot

The base hotspot is a NetworkManager profile, `nightbase-hotspot`, written at
first boot from the seed's `hotspot` settings: the name and password the
person chose in the installer. **There is no default name or password: no
seed hotspot, no hotspot.**

- Address `10.42.0.1/24` on the box; DHCP from dnsmasq gives out
  `10.42.0.10` to `10.42.0.250`.
- **No routing**: no default route and no DNS server are offered, and nothing
  is forwarded, so a phone keeps its mobile data for the internet. The box is
  reached as `10.42.0.1` or `<hostname>.local`.
- The radio's country comes from the seed (`iw reg set`), so only the
  channels legal there are used.
- `nightbase-hotspot.service` starts it; NetworkManager never starts the
  profile on its own (`autoconnect=false`).

**For a layer with its own Wi-Fi manager**: write `false` to
`/etc/nightbase/network.d/hotspot.enabled` (or mask
`nightbase-hotspot.service`), then take over the radio. The seed's values stay
readable in the profile (root only), and **the layer must carry them over**: a
person who turned the hotspot on in the installer expects it at first boot, and
with the switch off Nightbase never starts it, so the profile is the only record
of that request. Adopt it once (read `ssid`, `psk`, `band` and `channel` as root,
store them as the layer's own hotspot settings, switch the layer's hotspot on,
delete `nightbase-hotspot` so there are never two) and never write the password
to a log. SkyCtl's Wi-Fi helper does this at its first start (`skyctl-wifi-helper
start`, when it has no hotspot of its own).

Ethernet uses DHCP (a wired NetworkManager profile, `nightbase-ethernet`, is in
the image). Avahi answers for `<hostname>.local`, and `libnss-mdns` (`mdns4_minimal` in
`/etc/nsswitch.conf`) lets the box resolve **other** `.local` names too (a layer
finds mounts and cameras that way).

## First boot over Ethernet

**Not verified on hardware.** The first boot is built to be reachable over
Ethernet whatever the seed holds, and independent of Wi-Fi and the hotspot.

What to expect:

- Plug the box into a network with a DHCP server (a router) and power it on.
  The image has a wired profile for any Ethernet port (DHCP, retried for
  ever), `avahi-daemon` and `ssh` enabled; nothing in them waits for the seed,
  the hotspot or Wi-Fi.
- The host name is `nightbase`, or the seed's `hostname`: reach the box at
  `<hostname>.local` (mDNS: macOS, most Linux and current Windows resolve it;
  otherwise look the address up in the router's list of clients).
- SSH is on, port 22, as user `astro`. **With no seed (or an invalid one) login
  stays locked**: no password, no key, root cannot log in. The box is then
  reachable on the network but nobody can log in until you write a good seed
  to the seed partition again (an invalid one is read again at every boot,
  `docs/seed-format.md`) or put an SSH key on the boot partition (below). With a
  valid seed the password and/or keys from it work from the first boot.
- The first boot takes longer: SSH host keys are made, the seed is applied
  (before the network starts, at most 60 s) and the data partition is grown.
- `nightbase-seed`, `nightbase-hotspot` and `nightbase-data` fail soft: a
  failure in one is logged (`journalctl -u nightbase-seed`, and
  `/var/lib/nightbase/seed.json`) and never stops Ethernet or SSH.

What happens to Wi-Fi:

- **No seed hotspot and no seed home network: no hotspot and no Wi-Fi
  connection of any kind.** The radio is not joined to any network. (The CM4's
  radio may be soft-blocked until a country is set.)
- **Home Wi-Fi from the seed** (`wifi.networks`, exactly one network, `docs/seed-format.md`): a NetworkManager
  profile `nightbase-wifi-1` (root, 0600, autoconnect), written once at first boot and never again, which NetworkManager joins
  by itself, with the country applied first. The radio is one, so with a hotspot
  too the home network is preferred: `nightbase-hotspot.service` waits up to 45 s for
  a connection and starts the hotspot only if none came up (the fallback away from home).
  If the hotspot took the radio, it stays until `nightbase-hotspot down` or a reboot;
  the box does not switch back by itself when the home network comes into range.
- With a seed hotspot, `nightbase-hotspot.service` starts it after the network
  manager is up; if it cannot (no radio, no firmware), it logs, retries every
  10 s and Ethernet is not affected.
- Wi-Fi stays soft-blocked by rfkill on Raspberry Pi OS until a regulatory
  country is set, and Nightbase does not guess one. When the seed gave a country
  (`/etc/nightbase/network.d/country`), `nightbase-radio.service` applies it
  (`iw reg set`) and runs `rfkill unblock wifi` at every boot, **whether or not
  the hotspot is switched on**, so a layer with its own Wi-Fi manager gets a
  usable radio. With no country the radio is left blocked (a layer sets a
  country, `iw reg set XX`, then `rfkill unblock wifi`). The image ships no
  saved wlan block state in `/var/lib/systemd/rfkill/`.
  NetworkManager has its own Wi-Fi switch (`WirelessEnabled` in
  `/var/lib/NetworkManager/NetworkManager.state`) and drives rfkill from it when it
  starts, which undoes an unblock made before it. So with a country,
  `nightbase-radio.service` (before NetworkManager) also sets that switch to
  true, and `nightbase-radio-late.service` (after NetworkManager) runs
  `rfkill unblock wifi` and `nmcli radio wifi on`. The image ships no
  NetworkManager state file. With no country nothing here touches either.
- Bluetooth is not part of the hotspot: on boxes with a Bluetooth chip
  (`radio.bluetooth_chip` in `box.json`) `nightbase-radio.service` runs
  `rfkill unblock bluetooth` at every boot (fail soft), before `bluetooth.service`
  starts (BlueZ is installed and enabled in the `rpi` images).
- A layer that wants Wi-Fi as a client adds its own profile with NetworkManager
  (`nmcli`); the hotspot and a client connection use the same radio, so switch
  the hotspot off first (above).

## Login

- One user, **`astro`**, in the groups `sudo`, `power`, `dialout`, `plugdev`,
  `netdev`, `bluetooth`, `video`.
- **It is locked until the seed gives it a password hash and/or SSH keys.**
  There is no default password, and root cannot log in.
- **Locked out (no seed, or a seed without a login)?** Put a file named
  `ssh_authorized_keys` on the FAT boot partition (`/boot/firmware/`), from any
  computer, with one OpenSSH public key per line (`ssh-ed25519 AAAA... you@host`).
  At the next boot `nightbase-ssh-recovery.service` (before `ssh`) appends the
  valid lines to `~astro/.ssh/authorized_keys` (0700 / 0600, owned by `astro`),
  skips and logs invalid ones (`journalctl -u nightbase-ssh-recovery`) and deletes
  the file. It works at every boot while the file is there, not only the first.
  It allows **key login only**: it never sets a password. **Not verified on
  hardware.**
- SSH is on. Each box makes its own host keys at first boot
  (`nightbase-ssh-hostkeys.service`); the image carries none.
