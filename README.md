# DNS for namiOS

A menu bar plugin and application for DNS over HTTPS and conventional DNS on Wi-Fi and Ethernet. It uses Python 3, Qt 5 via PyQt5 and nmcli. Zenity is a compatibility fallback if the Qt modules are unavailable. Opening it does not change settings.

## Use

Search for **DNS Servers** in the app launcher. You can also run `python3 -I ~/.local/share/nami/plugins/dns/dns.py`.

To use the menu bar, search namiOS Settings for **Developer Mode** and turn it on. Reopen Settings if the sidebar was already open. Select **Plugins**, enable **DNS**, then click **DNS** in the bar. If more than one network is active, choose the one to edit. The first screen shows the saved profile settings. “Automatic” means the network can supply DNS servers.

The editor follows the step-by-step flow of the [namiOS installer](https://namios.dev/namios). Choose a mode, pick a provider, decide whether to allow fallback, then review the network and both IP families. **Back** or Escape returns to the previous step with your entries intact. **Enable DoH** starts the setup. Installing a missing relay and continuing with failed HTTPS tests each require an additional choice. The system may show its own authorization prompt.

[Choose DNS](previews/01.png) · [Provider](previews/02.png) · [Fallback](previews/03.png) · [Review](previews/04.png) · [Dark mode](previews/08.png)

These are offscreen renders of the editor with simulated network data.

**Open Wi-Fi & Network settings** opens the built-in network page through `nami desktop settings network`. The DNS editor remains a separate application. In namiOS 0.34.0 the built-in Tailscale page is compiled into `nami-gui`. Its system package starts services, and the page communicates with the local Tailscale daemon. The installed plugin manifests provide bar or widget commands. I found no equivalent way to register a Network settings row through those manifests.

## DNS over HTTPS

Select **DNS over HTTPS** on an IPv4, IPv6 or dual-stack connection. The confirmation shows both provider address families. A family without a usable address on the selected link is marked as skipped. An IPv6 link-local address alone does not qualify.

| Provider | IPv4 candidates | IPv6 candidates |
|---|---|---|
| [Cloudflare](https://developers.cloudflare.com/1.1.1.1/infrastructure/network-operators/) | `1.1.1.1`, `1.0.0.1` | `2606:4700:4700::1111`, `2606:4700:4700::1001` |
| [Quad9 · Threat blocking](https://docs.quad9.net/services/) | `9.9.9.9`, `149.112.112.112` | `2620:fe::fe`, `2620:fe::9` |
| Quad9 · Threat blocking + ECS | `9.9.9.11`, `149.112.112.11` | `2620:fe::11`, `2620:fe::fe:11` |
| Quad9 · No threat blocking | `9.9.9.10`, `149.112.112.10` | `2620:fe::10`, `2620:fe::fe:10` |
| Quad9 · No threat blocking + ECS | `9.9.9.12`, `149.112.112.12` | `2620:fe::12`, `2620:fe::fe:12` |
| [Google](https://developers.google.com/speed/public-dns/docs/using) | `8.8.8.8`, `8.8.4.4` | `2001:4860:4860::8888`, `2001:4860:4860::8844` |

Choose **Quad9 · Threat blocking** to block [known malicious domains](https://docs.quad9.net/) without sharing an IP prefix through ECS. The two filtered profiles provide the same threat protection. [EDNS Client Subnet (ECS)](https://docs.quad9.net/FAQs/#what-is-edns-client-subnet-ecs) shares part of your IP address with authoritative servers to help select nearby content servers. Each Quad9 profile uses its own HTTPS hostname and matching backup addresses. A separately enabled plaintext fallback may apply different filters.

For a custom provider, supply its full HTTPS URL on port 443 and comma-separated bootstrap addresses. Include at least one reachable IPv4 and IPv6 address to use both transports. The endpoint must support wire-format DoH. Credentials, query strings, percent-encoded paths and fragments are unsupported. Avoid secret URLs because the path can appear in the system service arguments and local state.

On first use the editor offers to install [AdGuard dnsproxy](https://github.com/AdguardTeam/dnsproxy) via `nami install --user dnsproxy`. Accept the system authorization prompt to start a temporary service. The relay runs as a dynamic system user. It listens only on local loopback addresses for the usable families, a dedicated 127.76.x.x address for IPv4 and `::1` for IPv6. IPv6 requires port 53 on `::1` to be free, so only one IPv6 relay can run at a time. Stop an existing relay before switching networks. A [DNS stamp](https://dnscrypt.info/stamps-specifications/) supplies each upstream's IP address and TLS hostname.

The editor runs an isolated HTTPS-only test for each family, trying the next candidate if needed. Each temporary test relay has exactly one upstream and no fallback. It asks for A and AAAA records through that endpoint. With both families available, the main relay sends queries in parallel to one IPv4 and one IPv6 endpoint of the chosen provider. Either can supply the answer. The tests verify address families using the system's network routing, so a VPN may carry the HTTPS connections. They do not prove which physical interface carried a packet.

If one family fails, you can cancel or explicitly continue with retries on that family. If neither succeeds, continuing requires a previously approved fallback and a second confirmation. Reopen the editor and select **Test DNS** to retest the selected HTTPS endpoints independently.

Choose a fallback policy each time you enable DoH.

- **Keep DNS encrypted only** is the default. The relay has no plaintext fallback. If startup fails, the editor leaves or restores the previous network configuration, which may itself use plaintext DNS.
- **Allow plaintext fallback** asks for one trusted IPv4 or IPv6 resolver. The relay can retry a failed upstream exchange using that address on port 53. This can expose queries to observation and tampering, including on a network that deliberately blocks HTTPS. Fallback requires a running relay. It does not handle captive portal login or a stopped relay.

The confirmation and active session show your choice. With fallback allowed, the separate HTTPS tests still run without fallback. A successful query through the main relay cannot identify which transport answered. Stop the relay and re-enable DoH to change the policy.

The editor checks A and AAAA records for example.com on each local listener before applying a temporary NetworkManager device override. It suppresses automatic DNS for both managed IP families. It then checks that the link lists only the expected listeners and runs fresh A and AAAA queries through systemd-resolved. If the switch fails, it attempts to reapply the saved profile and stop the relay. The saved DNS fields stay unchanged.

**DoH lasts for this connection.** A reconnect, reboot, profile reapplication or another network tool may reset it. Reopen DNS Servers to test or stop it. Stopping reapplies the saved profile and may reset other temporary network changes. If you disconnect first, the unused relay may remain running until cleanup or reboot. When you reopen the same profile the editor offers cleanup. If recovery fails, reconnect that network to return to its saved DNS settings. VPN, Tailscale, other links and applications with their own resolvers may route queries separately. This does not enforce device-wide DoH.

## Saved DNS profiles

- **Custom DNS servers** accepts literal IPv4 and IPv6 addresses separated by spaces or commas. Enter addresses for each IP family you want to use for DNS. This suppresses automatic servers and search domains for both supported IP families on that connection.
- **Automatic DNS** removes explicit DNS servers and allows network-provided DNS again. It appears when the profile has a dynamic IP family.
- **Restore previous settings** appears after a change. It restores the last saved DNS fields for that profile, even if the previous settings were custom.

Review the change and select **Apply DNS**. NetworkManager may prompt for authorization. Changes persist across reconnects and affect anyone using that profile. A managed profile may be overwritten by a later system configuration update. A successful response means NetworkManager accepted the request. Check the actual per-link servers with `resolvectl dns`. VPN and Tailscale policies can still determine which resolver handles individual domains.

Only DNS and ignore-auto-dns fields are edited. NetworkManager's device reapply can pick up other pending profile edits too. The tool does not disconnect the device or write resolv.conf. If reapplying fails, the editor attempts to restore the previous fields. A recovery error shows the backup path. Backups are per profile under `$XDG_STATE_HOME/nami-dns` (default `~/.local/state/nami-dns`).

## Local installation

The graphical editor is a standalone Qt window with its own artwork. The installer and Settings use a different toolkit. When PyQt5 is missing from the isolated Python path, `qt_runtime.py` reads the Qt module and plugin paths already referenced by this namiOS generation’s HPLIP package. It does not launch a printer tool. A system update that removes that runtime may bring back the Zenity flow.

The launchers in this checkout target /home/charles on namiOS. Adjust both paths before using a different account.

```sh
install -d "$HOME/.local/share/nami/plugins/dns"
install -m 644 dns.py editor.py appearance.py qt_runtime.py plugin.nami.yaml "$HOME/.local/share/nami/plugins/dns/"
install -Dm644 nami-dns.desktop "$HOME/.local/share/applications/nami-dns.desktop"
```

Run the tests from the project directory with `python3 -B -m unittest -v`. They use Qt’s offscreen platform, simulated network state and dialogs, and real nmcli in offline mode.
