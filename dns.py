"""Per-profile DNS editor for the namiOS menu bar."""
import base64
from concurrent.futures import ThreadPoolExecutor
import fcntl
import html
import ipaddress
import json
import os
from pathlib import Path
import re
import secrets
import subprocess
import sys
import tempfile
import time
from urllib.parse import urlsplit

STATE = Path(os.getenv("XDG_STATE_HOME") or Path.home() / ".local/state") / "nami-dns"
FAMILIES = ("ipv4", "ipv6")
KEYS = [f"{family}.{key}" for family in FAMILIES for key in ("dns", "ignore-auto-dns")]
METHODS = [f"{family}.method" for family in FAMILIES]


class Error(Exception):
    pass


def nm(*args):
    try:
        p = subprocess.run(["nmcli", "-c", "no", "-e", "no", "-w", "25", *args],
                           env={**os.environ, "LC_ALL": "C"}, text=True,
                           capture_output=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise Error(str(exc)) from exc
    if p.returncode:
        raise Error(p.stderr.strip() or "NetworkManager rejected the request.")
    return p.stdout.rstrip("\n")


def dialog(kind, text, *args):
    # Zenity parses Pango markup in prompts. Never put network names in markup.
    prompt = html.escape(text) if kind in ("entry", "list") else text
    flags = [] if kind in ("entry", "list") else ["--no-markup"]
    p = subprocess.run(["zenity", "--" + kind, "--title=DNS servers",
                        "--width=450", "--text=" + prompt, *flags, *args],
                       text=True, stdout=subprocess.PIPE)
    if p.returncode:
        raise SystemExit(0 if p.returncode == 1 else 1)
    return p.stdout.rstrip("\n")


def choose(prompt, options):
    args = [v for pair in options.items() for v in pair]
    size = ["--height=420"] if len(options) > 5 else []
    key = dialog("list", prompt, "--hide-header", "--column=Key", "--column=Choice",
                 "--hide-column=1", "--print-column=1", "--ok-label=Continue", *size, *args)
    if key not in options:
        raise SystemExit(0)
    return key


def active():
    records = nm("-t", "-f", "UUID,TYPE,DEVICE", "connection", "show", "--active")
    result = []
    for line in records.splitlines():
        uid, kind, dev = line.split(":", 2)
        if kind not in {"wifi", "ethernet", "802-11-wireless", "802-3-ethernet"}:
            continue
        if (re.fullmatch(r"[a-fA-F0-9]{8}(?:-[a-fA-F0-9]{4}){3}-[a-fA-F0-9]{12}", uid)
                and re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]*", dev)):
            result.append((uid, dev))
    return result


def read(uid):
    raw = nm("-t", "-m", "multiline", "-f", ",".join(KEYS + METHODS),
             "connection", "show", "uuid", uid)
    data = {}
    for line in raw.splitlines():
        key, _, value = line.partition(":")
        data[key] = value.strip()
    if (not all(key in data for key in KEYS + METHODS)
            or any(data[f + ".ignore-auto-dns"] not in {"yes", "no"} for f in FAMILIES)):
        raise Error("Could not read the DNS settings for this profile.")
    return data


def supported(data):
    return [f for f in FAMILIES if data[f + ".method"] in {"auto", "manual", "dhcp"}]


def addresses(text):
    result = []
    for item in re.split(r"[,;\s]+", text.strip()):
        if not item:
            continue
        try:
            ip = ipaddress.ip_address(item)
        except ValueError:
            raise Error(f"Invalid DNS server address: {item}") from None
        if ip.is_multicast or ip.is_unspecified or "%" in item:
            raise Error(f"Use a unicast IP address without a zone ID: {item}")
        if ip not in result:
            result.append(ip)
    if not result:
        raise Error("Enter at least one DNS server address.")
    return result


def proposed(data, text=None):
    families = supported(data)
    if not families:
        raise Error("This profile has no supported IP configuration.")
    servers = addresses(text) if text is not None else []
    for ip in servers:
        if f"ipv{ip.version}" not in families:
            raise Error(f"IPv{ip.version} is not enabled for DNS on this profile.")
    updated = dict(data)
    for f in families:
        updated[f + ".dns"] = ",".join(str(ip) for ip in servers if f == f"ipv{ip.version}")
        updated[f + ".ignore-auto-dns"] = "yes" if servers else "no"
    return updated


def describe(data):
    lines = []
    for f in supported(data):
        servers = data[f + ".dns"]
        if data[f + ".ignore-auto-dns"] == "no" and data[f + ".method"] != "manual":
            servers = (servers + " + " if servers else "") + "automatic"
        lines.append(f"IPv{f[-1]}   " + (servers or "none"))
    return "\n".join(lines)


def save(path, data):
    with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as out:
        json.dump(data, out)
    os.replace(out.name, path)


def properties(data, keys):
    return [item for key in keys for item in (key, data[key])]


def equal(key, left, right):
    if key.endswith(".dns"):
        return left.replace(" ", "") == right.replace(" ", "")
    return left == right


def apply(uid, dev, old, new):
    keys = [k for k in KEYS if not equal(k, old[k], new[k])]
    if not keys:
        return "These settings are already saved."
    if (uid, dev) not in active() or read(uid) != old:
        raise Error("The connection changed. Open DNS again to review it.")
    path = STATE / (uid + ".json")
    previous = json.loads(path.read_text()) if path.exists() else None
    save(path, old)
    cmd = ["connection", "modify", "uuid", uid]
    try:
        nm(*cmd, *properties(new, keys))
        after = read(uid)
        if any(not equal(k, after[k], new[k]) for k in keys):
            raise Error("NetworkManager did not save the requested settings.")
        if (uid, dev) not in active():
            raise Error("The active network changed.")
        nm("device", "reapply", dev)
        if (uid, dev) not in active():
            raise Error("The active network changed.")
    except Error as exc:
        try:
            now = read(uid)
            if now != old:
                if any(not (equal(k, now[k], old[k]) or equal(k, now[k], new[k])) for k in keys):
                    raise Error("The profile was edited elsewhere.")
                nm(*cmd, *properties(old, keys))
                restored = read(uid)
                if any(not equal(k, restored[k], old[k]) for k in keys):
                    raise Error("The profile could not be restored.")
                if (uid, dev) in active():
                    nm("device", "reapply", dev)
        except Error as recovery:
            raise Error(f"{exc}\n\nCould not confirm recovery: {recovery}\nBackup: {path}") from exc
        if previous is not None:
            save(path, previous)
        else:
            path.unlink(missing_ok=True)
        raise Error(f"{exc}\n\nThe previous profile settings were retained or restored.") from exc
    return "NetworkManager accepted the DNS settings for " + dev + "."


# DNS-over-HTTPS is an active-device override. Never persist a temporary
# localhost listener in a NetworkManager connection profile.
PROVIDERS = {
    "Cloudflare": ("https://cloudflare-dns.com/dns-query",
                   ("1.1.1.1", "1.0.0.1", "2606:4700:4700::1111", "2606:4700:4700::1001")),
    "Quad9": ("https://dns.quad9.net/dns-query",
              ("9.9.9.9", "149.112.112.112", "2620:fe::fe", "2620:fe::9")),
    "Quad9-11": ("https://dns11.quad9.net/dns-query",
                 ("9.9.9.11", "149.112.112.11", "2620:fe::11", "2620:fe::fe:11")),
    "Quad9-10": ("https://dns10.quad9.net/dns-query",
                 ("9.9.9.10", "149.112.112.10", "2620:fe::10", "2620:fe::fe:10")),
    "Quad9-12": ("https://dns12.quad9.net/dns-query",
                 ("9.9.9.12", "149.112.112.12", "2620:fe::12", "2620:fe::fe:12")),
    "Google": ("https://dns.google/dns-query",
               ("8.8.8.8", "8.8.4.4", "2001:4860:4860::8888", "2001:4860:4860::8844")),
}

# Keep each Quad9 policy on its own hostname and matching backup addresses.
# https://docs.quad9.net/services/
QUAD9_LABELS = {
    "Quad9": "Quad9 · Threat blocking",
    "Quad9-11": "Quad9 · Threat blocking + ECS",
    "Quad9-10": "Quad9 · No threat blocking",
    "Quad9-12": "Quad9 · No threat blocking + ECS",
}


def provider_details(url):
    for key, label in QUAD9_LABELS.items():
        if PROVIDERS[key][0] == url:
            return f"{label}\n{url}"
    return url


def endpoint(url):
    if not url.isascii() or re.search(r'[\x00-\x20\x7f\\@?#%]', url):
        raise Error("Use an HTTPS URL without spaces, credentials, query parameters or fragments.")
    try:
        parts = urlsplit(url)
        if parts.scheme != "https" or not parts.hostname or parts.port not in (443, None):
            raise ValueError
        host = parts.hostname
        if not re.fullmatch(r"/[A-Za-z0-9._~/-]{0,254}", parts.path):
            raise ValueError
        if not 1 <= len(host) <= 253 or parts.netloc.endswith(":"):
            raise ValueError
        if ":" in host:
            ipaddress.IPv6Address(host)
        elif any(not re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", label)
                 for label in host.split(".")):
            raise ValueError
    except ValueError:
        raise Error("Enter a full HTTPS URL on port 443, including the DoH path.") from None
    return host, parts.path


def stamp(url, address):
    """RFC 8484 endpoint in the DNS stamp format supported by AdGuard dnsproxy."""
    host, path = endpoint(url)
    ips = addresses(address)
    if (len(ips) != 1 or ips[0].is_loopback or ips[0].is_link_local
            or getattr(ips[0], "ipv4_mapped", None) or str(ips[0]) == "255.255.255.255"):
        raise Error("Enter one reachable DNS provider IP address.")
    ip = ips[0]
    try:
        literal = ipaddress.ip_address(host)
    except ValueError:
        literal = None
    if literal and literal != ip:
        raise Error("The address must match the IP in the URL.")
    def lp(value):
        return bytes([len(value)]) + value.encode("ascii")
    # Explicit address avoids recursive bootstrapping via system DNS.
    # Empty certificate hash list uses normal TLS chain and hostname checks.
    addr = f"[{ip}]" if ip.version == 6 else str(ip)
    server = f"[{host}]" if ":" in host else host
    data = b"\x02" + bytes(8) + lp(addr) + b"\0" + lp(server) + lp(path)
    return "sdns://" + base64.urlsafe_b64encode(data).decode().rstrip("=")


def select_provider():
    choices = {k: QUAD9_LABELS.get(k, k) for k in PROVIDERS}
    choices["custom"] = "Custom HTTPS endpoint"
    key = choose("Choose a DNS over HTTPS provider.\n\n"
                 "Quad9 blocks known threats on its filtered profiles. "
                 "ECS shares part of your IP address to help locate nearby content servers.", choices)
    if key in PROVIDERS:
        return PROVIDERS[key]
    url = dialog("entry", "Full DoH URL, including the path. Do not enter passwords or secret tokens.",
                 "--entry-text=https://").strip()
    host, _ = endpoint(url)
    try:
        ipaddress.ip_address(host)
        addr = ""
    except ValueError:
        addr = dialog("entry", f"Enter IPv4 and IPv6 addresses for {host}, separated by commas. "
                      "Supply both for dual-stack DoH. TLS verifies the hostname.").strip()
    return custom_provider(url, addr)


def custom_provider(url, addr):
    host, _ = endpoint(url)
    try:
        addr = str(ipaddress.ip_address(host))
    except ValueError:
        pass
    candidates = tuple(str(ip) for ip in addresses(addr))
    for candidate in candidates:
        stamp(url, candidate)
    return url, candidates


def link_versions(dev, profile):
    """A profile may enable IPv6 auto even on Wi-Fi with only a link-local address."""
    raw = nm("-g", "IP4.ADDRESS,IP6.ADDRESS", "device", "show", dev)
    versions = set()
    for field in re.split(r"[,\s]+", raw):
        try:
            ip = ipaddress.ip_interface(field).ip
        except ValueError:
            continue
        if not (ip.is_loopback or ip.is_link_local or ip.is_unspecified or ip.is_multicast):
            if f"ipv{ip.version}" in supported(profile):
                versions.add(ip.version)
    if not versions:
        raise Error(f"No usable IPv4 or IPv6 address on {dev}. Check the connection.")
    return versions


def group_by_family(candidates):
    groups = {4: [], 6: []}
    for address in candidates:
        groups[ipaddress.ip_address(address).version].append(address)
    return groups


def provider_summary(candidates, versions):
    lines = []
    for version, addrs in group_by_family(candidates).items():
        value = ", ".join(addrs) or "No provider address supplied"
        if version not in versions:
            value = "No usable address on this link" + (f" (skipping {value})" if addrs else "")
        lines.append(f"IPv{version} DoH   {value}")
    return "\n".join(lines)


def fallback_address(text):
    try:
        ip = ipaddress.ip_address(text.strip())
    except ValueError:
        raise Error("Enter a single IPv4 or IPv6 address, without a port.") from None
    if (ip.is_loopback or ip.is_unspecified or ip.is_multicast or ip.is_link_local
            or getattr(ip, "ipv4_mapped", None) or "%" in text or str(ip) == "255.255.255.255"):
        raise Error("Choose a reachable DNS server outside this computer.")
    return str(ip)


def select_fallback():
    choice = choose("If the HTTPS resolver cannot be reached, what should the relay do?", {
        "off": "Keep DNS encrypted only (default)",
        "plain": "Allow plaintext fallback to a server I specify",
    })
    if choice == "off":
        return None
    prompt = ("Enter one trusted IPv4 or IPv6 DNS server for port 53. "
              "On HTTPS failure, the network can read or alter these queries. "
              "A network can also block HTTPS to force fallback.")
    text = ""
    while True:
        text = dialog("entry", prompt, "--entry-text=" + text, "--ok-label=Review")
        try:
            return fallback_address(text)
        except Error as exc:
            prompt = str(exc) + " Plaintext DNS can be read or altered by the network."


def fallback_status(fallback):
    return "Plaintext fallback   " + (f"Allowed to {fallback} on port 53" if fallback else "Off")


def test_result(fallback):
    if fallback:
        return ("DNS resolution succeeded. With fallback enabled, this test cannot tell "
                "whether HTTPS or plaintext answered.")
    return "DNS resolution succeeded through the HTTPS-only relay."


def open_network_settings():
    run("/nami/bin/nami", "desktop", "settings", "network")


def run(*args, timeout=60):
    try:
        p = subprocess.run(args, text=True, capture_output=True, timeout=timeout,
                           env={**os.environ, "LC_ALL": "C"})
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise Error(f"Could not run {Path(args[0]).name}.") from exc
    if p.returncode:
        raise Error(p.stderr.strip()[:500] or f"{Path(args[0]).name} failed.")
    return p.stdout.strip()


def proxy_path():
    for path in [Path.home()/".local/state/nami/profile/bin/dnsproxy",
                 Path("/nami/profiles/per-user")/Path.home().name/"default/bin/dnsproxy",
                 Path("/run/current-system/sw/bin/dnsproxy")]:
        binary = path.resolve()
        if (re.fullmatch(r"/nix/store/[a-z0-9]+-dnsproxy-[^/]+/bin/dnsproxy", str(binary))
                and os.access(binary, os.X_OK)):
            return str(binary)
    return None


def confirm_dialog(text, action):
    dialog("question", text, "--default-cancel", "--ok-label=" + action)


def require_proxy(confirm=confirm_dialog):
    binary = proxy_path()
    if not binary:
        confirm("DoH uses AdGuard dnsproxy. Install the dnsproxy package in your "
               "personal nami profile? This requires an internet connection.",
               "Install dnsproxy")
        run("/nami/bin/nami", "install", "--user", "dnsproxy", timeout=240)
        binary = proxy_path()
    if not binary:
        raise Error("Could not locate dnsproxy in the nami profile. No DNS settings changed.")
    return binary


def proxy_command(binary, unit, listeners, upstreams, fallback=None):
    # systemd runs only the store binary, under a fresh unprivileged user.
    command = ["systemd-run", "--system", "--unit=" + unit, "--collect", "--service-type=exec",
               "--expand-environment=no", "-p", "DynamicUser=yes", "-p", "NoNewPrivileges=yes",
               "-p", "ProtectHome=yes", "-p", "ProtectSystem=strict", "-p", "PrivateTmp=yes",
               "-p", "CapabilityBoundingSet=CAP_NET_BIND_SERVICE",
               "-p", "AmbientCapabilities=CAP_NET_BIND_SERVICE", "-p", "Restart=on-failure",
               "-p", "RestartSec=2", binary, "--port=53", "--timeout=6s"]
    command.extend("--listen=" + ip for ip in listeners)
    command.extend("--upstream=" + upstream for upstream in upstreams)
    if len(upstreams) > 1:
        # Send the query to the same provider over both encrypted transports.
        command.append("--upstream-mode=parallel")
    if fallback is not None:
        address = fallback_address(fallback)
        server = f"[{address}]:53" if ":" in address else address + ":53"
        command.append("--fallback=" + server)
    return command


def has_answer(result, version):
    for line in result.splitlines():
        try:
            if ipaddress.ip_address(line.strip()).version == version:
                return True
        except ValueError:
            continue
    return False


def probe(ip, port=53, *, preflight=False):
    """Check record content separately from the family of the transport."""
    for qtype, version in (("A", 4), ("AAAA", 6)):
        for attempt in range(2 if preflight else 3):
            if attempt:
                time.sleep(0.25)
            try:
                result = run("dig", "-r", "@" + ip, "-p", str(port), "example.com.",
                             qtype, "+short", "+time=4" if preflight else "+time=13",
                             "+tries=1", timeout=6 if preflight else 15)
            except Error:
                continue
            if has_answer(result, version):
                break
        else:
            raise Error(f"The relay at {ip} could not resolve example.com ({qtype}).")


def test_transport(binary, url, address):
    # Use the same binary and single-address HTTPS stamp as the final relay.
    # No other upstream, plaintext fallback or system DNS can answer this test.
    ip = "::1" if ipaddress.ip_address(address).version == 6 else "127.0.0.1"
    port = 49152 + secrets.randbelow(16384)
    command = [binary, "--listen=" + ip, f"--port={port}", "--timeout=3s",
               "--upstream=" + stamp(url, address)]
    with subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                          stderr=subprocess.DEVNULL) as child:
        try:
            time.sleep(0.15)
            if child.poll() is not None:
                return False
            probe(ip, port, preflight=True)
            return child.poll() is None
        except Error:
            return False
        finally:
            if child.poll() is None:
                child.terminate()
                try:
                    child.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    child.kill()


def check_transports(binary, url, candidates, fallback, *, retest=False, confirm=confirm_dialog):
    groups = [items for items in group_by_family(candidates).values() if items]
    if not groups:
        raise Error("No provider addresses match this connection.")

    def first_working(items):
        return next((ip for ip in items if test_transport(binary, url, ip)), None)

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(first_working, groups))
    failed = [f"IPv{ipaddress.ip_address(items[0]).version}"
              for items, result in zip(groups, results) if not result]
    if failed:
        reason = "HTTPS-only test failed for " + " and ".join(failed) + "."
        if retest or not (any(results) or fallback):
            raise Error(reason + (" No DNS settings changed." if not retest else ""))
        note = ("Only the working encrypted path is confirmed." if any(results)
                else "DNS queries could use your plaintext fallback immediately.")
        confirm(reason + " " + note +
               " Continue with the selected servers and retry the failed path during use?",
               "Continue")
    # Keep one endpoint per family. Failed paths can recover without a restart.
    return [result or items[0] for result, items in zip(results, groups)], failed


def test_link(dev):
    for qtype in ("A", "AAAA"):
        run("resolvectl", "--cache=no", "--protocol=dns", "--interface=" + dev,
            "--type=" + qtype, "query", "example.com.", timeout=15)


def link_servers(dev):
    text = run("resolvectl", "dns", dev)
    label, sep, values = text.partition(":")
    if not sep or f"({dev})" not in label:
        raise Error("Could not verify the DNS servers for " + dev)
    return values.split()


def wait_for_link(dev, listeners, enabled):
    # NetworkManager can return before resolved receives its updated server list.
    expected = set(listeners)
    for attempt in range(12):
        servers = set(link_servers(dev))
        if (servers == expected if enabled else servers.isdisjoint(expected)):
            return
        if attempt < 11:
            time.sleep(0.25)
    if enabled:
        raise Error("The link did not switch exclusively to the local DNS relay.")
    raise Error("The relay is still in use. Reconnect this network before stopping it.")


def unit_name(ip):
    if not re.fullmatch(r"127\.76\.\d{1,3}\.\d{1,3}", ip):
        raise Error("Unrecognized local DNS relay.")
    return "nami-doh-" + ip.replace(".", "-") + ".service"


def session_file(uid):
    return STATE / (uid + ".doh.json")


def relay_info(session):
    # Older sessions used the IPv4 listener as the service identifier.
    key = session.get("key") or session["ip"]
    return unit_name(key), session.get("listeners") or [key]


def boot_id():
    return Path("/proc/sys/kernel/random/boot_id").read_text().strip()


def finish_doh(uid, dev, session):
    unit, listeners = relay_info(session)
    if (uid, dev) not in active():
        raise Error("The network changed. Reopen DNS Servers to check the connection.")
    if session["dev"] != dev and (uid, session["dev"]) in active():
        raise Error("Open the editor for the original device to stop its relay.")
    if set(listeners).intersection(link_servers(dev)):
        nm("device", "reapply", dev)
        wait_for_link(dev, listeners, False)
    if run("systemctl", "show", unit, "-p", "LoadState", "--value") == "loaded":
        run("systemctl", "stop", unit)
    session_file(uid).unlink(missing_ok=True)


def start_doh(uid, dev, old, url, candidates, fallback=None, *, confirm=confirm_dialog):
    versions = link_versions(dev, old)
    for address in candidates:
        stamp(url, address)
        if ipaddress.ip_address(address).version not in versions:
            raise Error("The network changed. Review the provider addresses again.")
    if fallback is not None:
        fallback = fallback_address(fallback)
        if ipaddress.ip_address(fallback).version not in versions:
            raise Error("Choose a fallback address reachable on this connection.")
    binary = require_proxy(confirm)
    if (uid, dev) not in active() or read(uid) != old:
        raise Error("The network changed. Reopen DNS Servers.")
    selected, failed = check_transports(binary, url, candidates, fallback, confirm=confirm)
    upstreams = [stamp(url, address) for address in selected]
    key = f"127.76.{secrets.randbelow(254)+1}.{secrets.randbelow(254)+1}"
    unit = unit_name(key)
    listeners = [key if version == 4 else "::1" for version in sorted(versions)]
    session = {"key": key, "listeners": listeners, "url": url, "dev": dev,
               "fallback": fallback, "upstreams": selected, "boot": boot_id()}
    change = proposed(old, ",".join(listeners))
    keys = [k for k in KEYS if k.split(".")[0] in supported(old)]
    run(*proxy_command(binary, unit, listeners, upstreams, fallback))
    attempted = False
    try:
        for ip in listeners:
            probe(ip)
        if run("systemctl", "is-active", unit) != "active":
            raise Error("The DNS relay failed to start. Check whether another service uses port 53.")
        if (uid, dev) not in active() or read(uid) != old or link_versions(dev, old) != versions:
            raise Error("The network changed while testing the resolver.")
        save(session_file(uid), session)
        attempted = True
        nm("device", "modify", dev, *properties(change, keys))
        if (uid, dev) not in active():
            raise Error("The network changed while applying DNS.")
        wait_for_link(dev, listeners, True)
        test_link(dev)
    except (Error, OSError) as exc:
        try:
            if attempted:
                if (uid, dev) not in active():
                    raise Error("Connection changed during activation.")
                nm("device", "reapply", dev)
                wait_for_link(dev, listeners, False)
            run("systemctl", "stop", unit)
            session_file(uid).unlink(missing_ok=True)
        except Error as recovery:
            raise Error(f"{exc}\n\nCheck DNS on {dev}. Cleanup failed: {recovery}\nUnit: {unit}") from exc
        raise Error(f"{exc}\nNo saved DNS settings were changed.") from exc
    return selected, failed


def transport_status(selected, failed):
    lines = []
    for ip in selected:
        family = f"IPv{ipaddress.ip_address(ip).version}"
        result = "failed" if family in failed else "passed"
        lines.append(f"{family} HTTPS test {result}   {ip}")
    return "\n".join(lines)


def doh_menu(uid, dev, old, name):
    url, candidates = select_provider()
    versions = link_versions(dev, old)
    possible = tuple(ip for ip in candidates if ipaddress.ip_address(ip).version in versions)
    if not possible:
        raise Error("No provider addresses match this connection.")
    fallback = select_fallback()
    warning = ("The network could read or alter fallback DNS traffic. "
               "The fallback server may use different filters. " if fallback else "")
    dual = all(group_by_family(possible).values())
    mode = ("Test both HTTPS paths with example.com and use them in parallel." if dual
            else "Test the available HTTPS path with example.com before switching.")
    dialog("question", f"{name}\n\n{provider_details(url)}\n{provider_summary(candidates, versions)}\n"
           f"{fallback_status(fallback)}\n\n{warning}"
           f"{mode} "
           "This affects all users of the link until reconnect, reboot or Stop DoH. "
           "VPN rules can take priority.",
           "--default-cancel", "--ok-label=Enable DoH")
    selected, failed = start_doh(uid, dev, old, url, possible, fallback)
    dialog("info", transport_status(selected, failed) + "\n\n" + test_result(fallback) +
           "\n" + fallback_status(fallback))


def retest_session(dev, session, confirm=confirm_dialog):
    unit, listeners = relay_info(session)
    if set(link_servers(dev)) != set(listeners) or run("systemctl", "is-active", unit) != "active":
        raise Error("The relay is not the exclusive DNS server for this link.")
    results = ([], [])
    if session.get("upstreams"):
        results = check_transports(require_proxy(confirm), session["url"], session["upstreams"],
                                   session.get("fallback"), retest=True, confirm=confirm)
    for ip in listeners:
        probe(ip)
    test_link(dev)
    return results


def restored(backup, old):
    saved = json.loads(backup.read_text())
    if set(saved) != set(old) or any(saved[k] != old[k] for k in METHODS):
        raise Error("The backup does not match this profile's current IP configuration.")
    return saved


def manage_session(uid, dev, name):
    session = json.loads(session_file(uid).read_text())
    # A previous boot's transient services are gone. ::1 may have a new owner.
    if "boot" in session and session["boot"] != boot_id():
        session_file(uid).unlink()
        return False
    unit, listeners = relay_info(session)
    servers = set(link_servers(dev))
    routed = not servers.isdisjoint(listeners)
    fallback = session.get("fallback")
    upstreams = session.get("upstreams", [])
    if routed:
        status = "This link points to the DNS relay.\n" + fallback_status(fallback)
        if upstreams:
            status += "\n" + provider_summary(upstreams, {ipaddress.ip_address(a).version for a in listeners})
        else:
            status += "\nLegacy session. Stop and re-enable DoH to use dual stack."
        options = {"test": "Test DNS resolution", "stop": "Stop DoH and reapply saved profile"}
    else:
        status = "The temporary override has ended."
        options = {"stop": "Clean up relay and continue"}
    options["network"] = "Open Wi-Fi & Network settings"
    action = choose(name + "\n" + provider_details(session["url"]) + "\n" + status, options)
    if action == "network":
        open_network_settings()
        return True
    if action == "test":
        selected, failed = retest_session(dev, session)
        status = transport_status(selected, failed) + "\n\n" if selected else ""
        dialog("info", status + test_result(fallback))
        return True
    if routed:
        dialog("question", "Stop DNS over HTTPS and reapply the saved profile? "
               "This also resets other temporary changes on this device.",
               "--default-cancel", "--ok-label=Stop DoH")
    finish_doh(uid, dev, session)
    return False


def main():
    links = active()
    if not links:
        dialog("question", "Connect to Wi-Fi or Ethernet to edit DNS.",
               "--ok-label=Open Network settings")
        return open_network_settings()
    names = [nm("-g", "connection.id", "connection", "show", "uuid", u) + "  ·  " + d
             for u, d in links]
    i = 0 if len(links) == 1 else int(choose("Select an active network",
        {str(i): name for i, name in enumerate(names)}))
    uid, dev = links[i]
    if session_file(uid).exists() and manage_session(uid, dev, names[i]):
        return
    old = read(uid)
    if not supported(old):
        raise Error("This connection has no supported IP configuration.")
    backup = STATE / (uid + ".json")
    options = {"doh": "DNS over HTTPS (DoH)"}
    options["custom"] = "Set custom IP addresses"
    if any(old[f + ".method"] != "manual" for f in supported(old)):
        options["auto"] = "Use automatic DNS"
    if backup.exists():
        options["undo"] = "Restore previous settings"
    options["network"] = "Open Wi-Fi & Network settings"
    action = choose(names[i] + "\n\nSaved DNS settings\n" + describe(old), options)
    if action == "network":
        return open_network_settings()
    if action == "doh":
        return doh_menu(uid, dev, old, names[i])
    if action == "undo":
        new = restored(backup, old)
    elif action == "auto":
        new = proposed(old)
    else:
        text = ", ".join(old[f + ".dns"] for f in supported(old) if old[f + ".dns"])
        prompt = "Enter IPv4 or IPv6 addresses separated by commas or spaces."
        while True:
            text = dialog("entry", prompt, "--entry-text=" + text, "--ok-label=Review")
            try:
                new = proposed(old, text)
                break
            except Error as exc:
                prompt = str(exc) + "\nEnter IPv4 or IPv6 addresses separated by commas or spaces."
    if old == new:
        dialog("info", "These settings are already saved.")
        return
    notice = ("\n\nThis saves the profile for future connections and can affect other users. "
              "VPN and Tailscale DNS rules may still take precedence.")
    if action == "custom":
        notice += " Automatic DNS servers and search domains will be ignored for both enabled IP families."
    elif action == "auto" and any(old[f + ".method"] == "manual" for f in supported(old)):
        notice += " A manually addressed connection may have no automatic DNS servers."
    dialog("question", names[i] + "\n\n" + describe(old) + "\n\nChange to\n" +
           describe(new) + notice, "--default-cancel", "--ok-label=Apply DNS")
    dialog("info", apply(uid, dev, old, new))


def launch():
    # The launchers use Python isolated mode. Only add the installed plugin folder.
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    sys.modules.setdefault("dns", sys.modules[__name__])
    try:
        import editor
    except ImportError as exc:
        print(f"DNS editor unavailable ({exc}), using Zenity.", file=sys.stderr)
        return main()
    editor.run()


if __name__ == "__main__":
    try:
        STATE.mkdir(mode=0o700, parents=True, exist_ok=True)
        with (STATE / "lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            launch()
    except BlockingIOError:
        sys.exit("DNS editor is already open.")
    except (Error, OSError, ValueError) as exc:
        dialog("error", str(exc))
