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
readable in the profile (root only) if the layer wants to keep the same name
and password.

Ethernet uses DHCP (a wired NetworkManager profile, `nightbase-ethernet`, is in
the image). Avahi answers for `<hostname>.local`.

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
  reachable on the network but nobody can log in; re-flash the image and write
  a seed with a password hash or a public key (`docs/seed-format.md`). With a
  valid seed the password and/or keys from it work from the first boot.
- The first boot takes longer: SSH host keys are made, the seed is applied
  (before the network starts, at most 60 s) and the data partition is grown.
- `nightbase-seed`, `nightbase-hotspot` and `nightbase-data` fail soft: a
  failure in one is logged (`journalctl -u nightbase-seed`, and
  `/var/lib/nightbase/seed.json`) and never stops Ethernet or SSH.

What happens to Wi-Fi:

- **No seed hotspot: no hotspot and no Wi-Fi connection of any kind.** The
  radio is not joined to any network; the base never stores Wi-Fi client
  credentials. (The CM4's radio may be soft-blocked until a country is set.)
- With a seed hotspot, `nightbase-hotspot.service` starts it after the network
  manager is up; if it cannot (no radio, no firmware), it logs, retries every
  10 s and Ethernet is not affected.
- A layer that wants Wi-Fi as a client adds its own profile with NetworkManager
  (`nmcli`); the hotspot and a client connection use the same radio, so switch
  the hotspot off first (above).

## Login

- One user, **`astro`**, in the groups `sudo`, `power`, `dialout`, `plugdev`,
  `netdev`, `bluetooth`, `video`.
- **It is locked until the seed gives it a password hash and/or SSH keys.**
  There is no default password, and root cannot log in.
- SSH is on. Each box makes its own host keys at first boot
  (`nightbase-ssh-hostkeys.service`); the image carries none.
