# eero for OPNsense

See what your eero mesh Wi-Fi is doing from the OPNsense GUI: every eero unit, every client and
which unit it's on, and the network's settings.

![A unit's page: its clients, radios, ports, status changes and the clients that moved on and off it](docs/images/unit.png)

## What it shows

- **Units**: each eero unit: online or not, model, IP, wired or wireless backhaul (and which
  unit it hangs off), mesh quality, clients and uptime. Each unit has its own page: the clients on
  it now, its radios (channel and width), its ports and what is seen on them, firmware,
  power and serial number, and when it went offline, came back or became primary. Rename a unit
  with the pencil next to its name, or reboot it from its page.
- **Clients**: every Wi-Fi client: name, which unit it's on, band and channel, signal, connection
  quality (eero's 0-5 bars), address, and when it was last seen. Each client has its own page with
  the time it spent on each unit and its moves between them, and pauses or resumes its internet;
  *Recent moves* lists the latest moves across all clients.
- **Overview**: the eero network's settings and health, and which unit is primary: bridge or
  router mode, DHCP and DNS, band steering, WPA3, firmware and updates, last speed test. Reboot all
  units from here; a waiting firmware update's version opens eero's release notes, with *Update now*.
- **Guest network**: the Overview tab shows whether it's on, its Wi-Fi name and the guests on it now
  (marked *Guest* on the Clients tab too). Its own section on the Settings tab turns it on or off,
  renames it and sets a new password, saved to eero at once; *Show password and QR code* asks eero for
  the password and shows it with a code phones join by camera, and prints a card for the guest room.
- **Dashboard widget**: status, units online and Wi-Fi clients.

Looking is one privilege (*eero*). Settings and the eero account (*eero: settings and account*), renaming
(*eero: rename units*), rebooting or updating (*eero: reboot and update units*), pausing clients
(*eero: pause clients*) and the guest network (*eero: guest network*) each have their own, under
System → Access → Users or Groups. Every change is logged with the user who asked, and so is every
look at the guest password (never the password itself).

## Screenshots

All from a real home network, with people's names, the network's name and the router's host name
blurred or kept out of the pictures.

**Units**: every eero unit, its backhaul, mesh quality and clients.

![Units list](docs/images/units.png)

**Clients**: every Wi-Fi client, the unit it's on, band, signal and quality, named and typed by
[Loupe](https://github.com/alokdhir/os-loupe) when it's installed.

![Clients list](docs/images/clients.png)

**A client**: its time on each unit and its moves between them.

![A phone's page: time on each unit over the last day, and its moves](docs/images/client.png)

**Overview**: the network's settings, health and firmware.

![Overview](docs/images/overview.png)

**Dashboard widget** (here next to Loupe's) and **Settings**.

![The OPNsense dashboard with the eero widget](docs/images/dashboard.png)

![Settings: enable, history to keep, the eero account, and the guest network's name, password and QR code](docs/images/settings.png)

## Better with Loupe

[Loupe](https://github.com/alokdhir/os-loupe) is a companion plugin for OPNsense: it shows which
device on your network talked to which site or service, how much data moved each way, and when.
It identifies each device from what the device says about itself (its Bonjour model, host name,
DHCP fingerprint, MAC vendor and the services it uses), so you see *Apple TV 4K*, *Smart plug* or
*Window shade* instead of an IP address or a chip maker.

eero only knows many devices by the maker of their Wi-Fi chip ("Tuya Smart Inc.", "Espressif
Inc."), so a house full of smart plugs, shades and fans shows up as rows of identical names. With
Loupe installed, this plugin uses what Loupe knows:

- **Names**: Loupe's name for each client: the name you gave it in the router's DHCP settings or in
  Loupe, or else what the device announces. A name set in the eero app still comes first.
- **Types and icons**: Loupe's device type and icon, which are more specific than eero's
  (often just "generic").
- **Makers**: the product's maker rather than its Wi-Fi module's ("Fanimation", not "Shenzhen
  Phaten Tech.").

Neither plugin needs the other. Without Loupe, this plugin shows what eero knows. Loupe works with
any network, eero or not, and does far more on its own: per-device traffic by service and site,
history over hours to a year, and searching which devices talked to a service or address.

## How it works

A small service on the router polls eero's cloud API, the same one the eero app uses, at a
gentle, rate-limited pace, and keeps the results in SQLite under `/var/db/eero/`. The GUI only
reads that copy, so opening a page never calls eero. From consecutive copies it records client
moves and units going offline, coming back or becoming primary; *Keep history* in Settings sets how
long (7 days unless changed).

You log in once from the GUI: enter your eero account's email or phone, then the code eero
sends. The session is stored on the router in `/var/db/eero/` (readable by the plugin's `eero` user only), not in
the OPNsense configuration, so it isn't in config backups. Your email or phone isn't stored.
Wi-Fi and Thread passwords that the API returns are dropped before anything is saved.

eero's API isn't public or documented, and eero can change it without notice. See
[docs/API.md](docs/API.md) for what the plugin uses.

## Security

The plugin talks only to eero, over HTTPS with certificates checked: its API, and, when a firmware update is waiting, the release notes eero links to on eeroassets.com (a public file, fetched without your session). It listens on no network port. Its pages are behind OPNsense's login and privileges. Since 1.1 the service and the scripts behind the GUI run as a dedicated `eero` user, not root. That user owns the session and the database and can't read OPNsense's configuration.

## Install

The eero plugin installs from a package repository (it isn't in the official plugin list: [plugins there wrap FreeBSD ports](https://github.com/opnsense/plugins/issues/5855)). Add the repository once, on the router as root:

```sh
fetch -o /usr/local/etc/ssl/dhir-os-plugins.pub https://alokdhir.github.io/os-plugins/dhir-os-plugins.pub
fetch -o /usr/local/etc/pkg/repos/dhir-os-plugins.conf https://alokdhir.github.io/os-plugins/dhir-os-plugins.conf
pkg update
```

Then install **os-eero** from **System → Firmware → Plugins**; OPNsense shows its standard *Third party software* notice first, as it does for any package not from OPNsense. Updates arrive with OPNsense's own, under **System → Firmware → Updates**. The repository is signed: `pkg` checks everything it installs from it against the public key fetched above. It also has [Loupe](https://github.com/alokdhir/os-loupe), per-device traffic.

Once installed, open **Reporting → Eero → Settings**, tick *Enable*, and log in with your eero account (its email or phone, then the code eero sends).

**"No account with that email address"?** If eero answers that it has no account with your email address or phone number although the eero app signs you in (as happens with accounts that sign in with Amazon), the plugin can't use that account: it signs in with eero's email or phone code only. What has worked: create a new eero account with a plain email address, add it to your network, and transfer the network's ownership to it in the eero app; then log in to the plugin with the new account (thanks to [u/Gandizzle91](https://www.reddit.com/user/Gandizzle91/) for working this out).

Removing the plugin (or `pkg delete os-eero`) keeps the history and the eero session in `/var/db/eero/` until you delete them. Requires OPNsense 26.x, on any architecture (the package holds no compiled code).

For development, from a checkout on a machine that can SSH to the router:

```sh
ROUTER=admin@192.168.1.1 tools/deploy.sh             # install or update
ROUTER=admin@192.168.1.1 tools/deploy.sh uninstall   # remove
```

Packages are built and published by `tools/publish.sh` in [os-plugins](https://github.com/alokdhir/os-plugins); a changed plugin needs a new `PLUGIN_VERSION` or `PLUGIN_REVISION`.

## Credits

eero has never published its API. This plugin builds on the people who worked it out from the
eero app's traffic and shared what they found:

- [fulviofreitas/eero-api](https://github.com/fulviofreitas/eero-api) (MIT): the most complete
  and actively maintained client. Our reference for endpoints, fields, errors and the login
  flow. Its [Prometheus exporter](https://github.com/fulviofreitas/eero-prometheus-exporter)
  helped decide which fields are worth showing.
- [343max/eero-client](https://github.com/343max/eero-client) and
  [yepher/eeroMonitor](https://github.com/yepher/eeroMonitor): the early work that first
  documented the API and its login.

The plugin doesn't use eero-api directly: OPNsense plugins can only depend on FreeBSD packages,
and its dependencies aren't packaged. It talks to the API with Python's standard library and
`requests`, which OPNsense already ships.

eero is a trademark of eero LLC, an Amazon company. This project isn't affiliated with or
endorsed by eero or Amazon.

## License

BSD 2-Clause, see [LICENSE](LICENSE).
