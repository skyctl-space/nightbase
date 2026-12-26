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

Ethernet uses DHCP (NetworkManager's default). Avahi answers for
`<hostname>.local`.

## Login

- One user, **`astro`**, in the groups `sudo`, `power`, `dialout`, `plugdev`,
  `netdev`, `bluetooth`, `video`.
- **It is locked until the seed gives it a password hash and/or SSH keys.**
  There is no default password, and root cannot log in.
- SSH is on. Each box makes its own host keys at first boot
  (`nightbase-ssh-hostkeys.service`); the image carries none.
