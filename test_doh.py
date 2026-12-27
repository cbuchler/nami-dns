"""DoH tests. Never call systemd or modify any device."""
import base64
import configparser
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import dns
from test_dns import UID, DEV, OLD
dns_test_transport = dns.test_transport


class TestDoH(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.enterContext(patch.object(dns, "STATE", Path(temp.name)))
        self.command = []
        self.routing = ["192.0.2.1"]
        self.relay = None
        self.nm = self.enterContext(patch.object(dns, "nm", side_effect=self.network))
        self.run = self.enterContext(patch.object(dns, "run", side_effect=self.execute))
        self.enterContext(patch.object(dns, "active", return_value=[(UID, DEV)]))
        self.profile = OLD.copy()
        self.enterContext(patch.object(dns, "read", return_value=self.profile))
        self.link = "192.0.2.4/24\nfe80::a/64\n2001:db8::1/64"
        self.transport = self.enterContext(patch.object(dns, "test_transport", return_value=True))
        self.enterContext(patch.object(dns, "proxy_path", return_value="/test/bin/dnsproxy"))
        self.enterContext(patch.object(dns.time, "sleep"))
        self.url, self.candidates = dns.PROVIDERS["Cloudflare"]

    def network(self, *args):
        if args[:2] == ("-g", "IP4.ADDRESS,IP6.ADDRESS"):
            return self.link
        self.command.append(args)
        if args[:2] == ("-g", "connection.id"):
            return "Home"
        self.assertEqual(args[0], "device")
        self.assertEqual(args[2], DEV)
        if args[1] == "modify":
            fields = dict(zip(args[3::2], args[4::2]))
            for f in dns.supported(self.profile):
                self.assertEqual(fields[f + ".ignore-auto-dns"], "yes")
            self.routing = [fields[f + ".dns"] for f in dns.supported(self.profile) if fields[f + ".dns"]]
            self.assertEqual(self.routing, self.listeners)
        elif args[1] == "reapply":
            self.routing = ["192.0.2.1"]
        else:
            self.fail("Unexpected nmcli operation")

    def execute(self, *args, **kwargs):
        self.command.append(args)
        if args[0] == "systemd-run":
            self.listeners = [x.split("=")[1] for x in args if x.startswith("--listen=")]
            self.relay = self.listeners[0]
            self.assertTrue(all(x.startswith("127.76.") or x == "::1" for x in self.listeners))
            self.assertIn("DynamicUser=yes", args)
            self.assertFalse(any("insecure" in arg for arg in args))
        elif args[0] == "dig":
            self.assertTrue(any("@" + addr in args for addr in self.listeners))
            return "2001:db8::8" if "AAAA" in args else "192.0.2.8"
        elif args[:2] == ("resolvectl", "dns"):
            return f"Link 2 ({DEV}): " + " ".join(self.routing)
        elif args[0] == "resolvectl":
            self.assertEqual(args[-2:], ("query", "example.com."))
            self.assertIn("--interface=" + DEV, args)
            self.assertIn("--cache=no", args)
            self.assertIn("--protocol=dns", args)
        elif args[:2] == ("systemctl", "show"):
            return "loaded"
        elif args[:2] == ("systemctl", "is-active"):
            return "active"
        return ""

    def start(self):
        return dns.start_doh(UID, DEV, self.profile, self.url, self.candidates)

    def test_late_link_update(self):
        with patch.object(dns, "link_servers", side_effect=[["192.0.2.1"],["127.76.1.1"]]):
            dns.wait_for_link(DEV, ["127.76.1.1"], True)

    def test_activation_and_retest_query_both_record_types(self):
        self.start()
        session = json.loads(dns.session_file(UID).read_text())
        dns.retest_session(DEV, session)
        queries = [cmd[-3:] for cmd in self.command if cmd[0] == "resolvectl" and cmd[1] != "dns"]
        self.assertEqual(queries, [("--type=" + t, "query", "example.com.")
                                   for t in ("A", "AAAA")] * 2)

    def test_final_query_failure_restores_link(self):
        def fail_aaaa(*args, **kwargs):
            if args[0] == "resolvectl" and "--type=AAAA" in args:
                raise dns.Error("AAAA query failed")
            return self.execute(*args, **kwargs)

        self.run.side_effect = fail_aaaa
        with self.assertRaisesRegex(dns.Error, "AAAA query failed"):
            self.start()
        self.assertEqual(self.routing, ["192.0.2.1"])
        self.assertIn(("systemctl", "stop", dns.unit_name(self.relay)), self.command)
        self.assertFalse(dns.session_file(UID).exists())

    def test_nami_menu(self):
        with patch.object(dns, "dialog", side_effect=["doh", "Quad9", "off", "", ""]), patch.object(dns, "start_doh", return_value=(["9.9.9.9","2620:fe::fe"], [])) as start:
            dns.main()
        start.assert_called_once_with(UID, DEV, OLD, *dns.PROVIDERS["Quad9"], None)
        self.assertEqual(set(dns.PROVIDERS), {"Cloudflare", "Google", *dns.QUAD9_LABELS})

    def test_quad9_profiles_keep_their_own_filter_on_either_family(self):
        cases = {
            "Quad9": ("dns", "Threat blocking", "9.9.9.9", "149.112.112.112",
                      "2620:fe::fe", "2620:fe::9"),
            "Quad9-10": ("dns10", "No threat blocking", "9.9.9.10", "149.112.112.10",
                         "2620:fe::10", "2620:fe::fe:10"),
            "Quad9-11": ("dns11", "Threat blocking + ECS", "9.9.9.11", "149.112.112.11",
                         "2620:fe::11", "2620:fe::fe:11"),
            "Quad9-12": ("dns12", "No threat blocking + ECS", "9.9.9.12", "149.112.112.12",
                         "2620:fe::12", "2620:fe::fe:12"),
        }
        self.assertEqual(set(cases), set(dns.QUAD9_LABELS))
        for key, (host, policy, v4, v4_alt, v6, v6_alt) in cases.items():
            with self.subTest(key=key):
                url = f"https://{host}.quad9.net/dns-query"
                label = f"Quad9 · {policy}"
                self.assertEqual(dns.PROVIDERS[key], (url, (v4, v4_alt, v6, v6_alt)))
                self.transport.side_effect = lambda binary, url, ip: ip in (v4_alt, v6_alt)
                with patch.object(dns, "dialog", side_effect=["doh", key, "off", "", ""]) as ui:
                    dns.main()
                self.assertIn(label, ui.call_args_list[1].args)
                self.assertIn(label, ui.call_args_list[-2].args[1])
                self.assertIn(url, ui.call_args_list[-2].args[1])
                relay = next(c for c in reversed(self.command) if c[0] == "systemd-run")
                self.assertEqual([x for x in relay if x.startswith("--upstream=")],
                                 ["--upstream=" + dns.stamp(url, ip) for ip in (v4_alt, v6_alt)])
                self.assertFalse(any(x.startswith("--fallback=") for x in relay))
                with patch.object(dns, "dialog", side_effect=["stop", ""]) as ui:
                    dns.manage_session(UID, DEV, "Home")
                self.assertIn(label, ui.call_args_list[0].args[1])

    def test_strict_by_default_and_legacy_session(self):
        self.start()
        self.assertFalse(any(arg.startswith("--fallback") for arg in self.command[0]))
        path = dns.session_file(UID)
        session = json.loads(path.read_text())
        self.assertIsNone(session.pop("fallback"))
        self.routing = [self.relay]
        self.listeners = self.routing
        dns.save(path, {"ip": self.relay, "dev": DEV, "url": self.url})
        with patch.object(dns, "dialog", side_effect=["test", ""]) as ui:
            dns.manage_session(UID, DEV, "Home")
        self.assertIn("fallback   Off", ui.call_args_list[0].args[1])
        self.assertIn("HTTPS-only", ui.call_args.args[1])

    def test_plaintext_is_explicit_separate_and_visible(self):
        answers = ["doh", "Cloudflare", "plain", "bad", "192.0.2.9", "", ""]
        with patch.object(dns, "dialog", side_effect=answers) as ui:
            dns.main()
        cmd = next(command for command in self.command if command[0] == "systemd-run")
        self.assertEqual([x for x in cmd if x.startswith("--fallback")], ["--fallback=192.0.2.9:53"])
        self.assertEqual(len([x for x in cmd if x.startswith("--upstream=")]), 2)
        self.assertNotIn("192.0.2.9", self.routing)
        self.assertIn("192.0.2.9", ui.call_args_list[-2].args[1])
        self.assertIn("cannot tell", ui.call_args.args[1])
        self.assertEqual(json.loads(dns.session_file(UID).read_text())["fallback"], "192.0.2.9")
        with patch.object(dns, "dialog", side_effect=["test", ""]) as ui:
            dns.manage_session(UID, DEV, "Home")
        self.assertIn("192.0.2.9", ui.call_args_list[0].args[1])
        self.assertIn("cannot tell", ui.call_args.args[1])

    def test_fallback_ipv6_and_invalid_inputs(self):
        args = ("dnsproxy", "unit", ["127.76.1.1"], ["sdns://example"])
        self.assertIn("--fallback=[2001:db8::1]:53", dns.proxy_command(*args, "2001:db8:0::1"))
        for bad in ["", "dns.example", "127.0.0.53", "::1", "fe80::1%eth0", "224.0.0.1",
                    "::ffff:127.0.0.1", "0.0.0.0", "192.0.2.1:53", "--insecure", "192.0.2.1 192.0.2.2"]:
            with self.subTest(bad=bad), self.assertRaises(dns.Error):
                dns.proxy_command(*args, bad)

    def test_cancel_plaintext_confirmation_is_inert(self):
        with patch.object(dns, "dialog", side_effect=["Cloudflare","plain","192.0.2.1",SystemExit(0)]):
            with self.assertRaises(SystemExit):
                dns.doh_menu(UID, DEV, OLD, "Test")
        self.assertFalse(self.run.called)
        self.assertFalse(any(cmd[0] == "device" for cmd in self.command))
        self.assertFalse(dns.session_file(UID).exists())

    def test_network_shortcut_does_not_change_dns(self):
        with patch.object(dns, "dialog", return_value="network"):
            dns.main()
        shortcut = ("/nami/bin/nami", "desktop", "settings", "network")
        self.assertEqual(self.command[-1], shortcut)
        self.assertFalse(any(args[0] == "device" for args in self.command))
        self.start()
        routing = self.routing.copy()
        before = len(self.command)
        with patch.object(dns, "dialog", return_value="network"):
            dns.main()
        self.assertEqual(self.command[-1], shortcut)
        self.assertFalse(any(args[0] == "device" for args in self.command[before:]))
        self.assertEqual(self.routing, routing)

    def test_preset_wire_format(self):
        for url, addr in ((url, ip) for url, ips in dns.PROVIDERS.values() for ip in ips):
            with self.subTest(url=url, addr=addr):
                s = dns.stamp(url, addr)
                self.assertTrue(s.startswith("sdns://"))
                raw = base64.urlsafe_b64decode(s[7:] + "===")
                self.assertEqual(raw[:9], b"\x02" + bytes(8))
                self.assertEqual(raw[10:10+raw[9]].decode(), f"[{addr}]" if ":" in addr else addr)
                self.assertEqual(raw[10+raw[9]], 0)
                offset = 11 + raw[9]
                self.assertEqual(raw[offset+1:offset+1+raw[offset]].decode(), dns.endpoint(url)[0])
                self.assertTrue(raw.endswith(b'\x0a/dns-query'))

    def test_custom_path(self):
        with patch.object(dns, "dialog", side_effect=["custom", "https://dns.example.org/abc", "2001:db8::1"]):
            url, (ip,) = dns.select_provider()
        self.assertEqual(ip, "2001:db8::1")
        self.assertTrue(dns.stamp(url, ip).startswith("sdns://"))

    def test_bad_url_and_ips(self):
        for url in ["http://dns.test/query", "tls://dns.test", "https://x", "https://x:53/a",
                    "https://user:secret@x/dns-query", "https://host/query?token=x",
                    "https://bad name/a", "https://x/a#b", "https://x/\n"]:
            with self.subTest(url=url), self.assertRaises(dns.Error):
                dns.stamp(url, self.candidates[0])
        for ip in ["127.0.0.1", "::", "example.com", "ff02::1", "1.1.1.1 1.0.0.1"]:
            with self.subTest(ip=ip), self.assertRaises(dns.Error):
                dns.stamp(self.url, ip)
        self.assertFalse(self.run.called)

    def test_start_then_stop(self):
        self.start()
        self.assertEqual(self.routing, [self.relay, "::1"])
        self.assertEqual([x[0] for x in self.command[:7]], ["systemd-run", "dig", "dig", "dig", "dig", "systemctl", "device"])
        state = dns.session_file(UID)
        saved = json.loads(state.read_text())
        self.assertEqual(saved["url"], self.url)
        dns.finish_doh(UID, DEV, saved)
        self.assertFalse(state.exists())
        self.assertEqual(self.routing, ["192.0.2.1"])
        self.assertEqual(self.command[-1][:2], ("systemctl", "stop"))

    def test_probe_fails_before_switch(self):
        with patch.object(dns, "probe", side_effect=dns.Error("unavailable")):
            with self.assertRaisesRegex(dns.Error, "unavailable"):
                self.start()
        self.assertFalse(any(cmd[0] == "device" for cmd in self.command))
        self.assertEqual(self.command[-1][:2], ("systemctl", "stop"))

    def test_extra_nameserver_reverts_link(self):
        with patch.object(dns, "link_servers", side_effect=lambda dev: self.routing + ["192.0.2.3"]):
            with self.assertRaisesRegex(dns.Error, "exclusively"):
                self.start()
        self.assertEqual(self.routing, ["192.0.2.1"])
        self.assertFalse(dns.session_file(UID).exists())

    def test_restore_failure_preserves_working_relay(self):
        def fail(*args):
            if args[1] == "reapply":
                raise dns.Error("denied")
            return self.network(*args)
        self.nm.side_effect = fail
        with patch.object(dns, "link_servers", return_value=["other"]):
            with self.assertRaisesRegex(dns.Error, "Cleanup failed"):
                self.start()
        self.assertTrue(dns.session_file(UID).exists())
        self.assertFalse(any(x[:2] == ("systemctl", "stop") for x in self.command))

    def test_cancel_before_any_install(self):
        with patch.object(dns, "dialog", side_effect=["Cloudflare", SystemExit(0)]):
            with self.assertRaises(SystemExit):
                dns.doh_menu(UID, DEV, OLD, "Test")
        self.assertFalse(self.run.called)
        self.assertFalse(any(cmd[0] == "device" for cmd in self.command))

    def test_first_use_installer(self):
        with patch.object(dns, "proxy_path", side_effect=[None, "/test/bin/dnsproxy"]), patch.object(dns, "dialog"):
            self.assertEqual(dns.require_proxy(), "/test/bin/dnsproxy")
        self.assertEqual(self.command, [("/nami/bin/nami", "install", "--user", "dnsproxy")])

    def test_offline_nmcli_relay_properties(self):
        self.start()
        args = next(x[3:] for x in self.command if x[0] == "device")
        cmd = ["nmcli", "--offline", "connection"]
        raw = subprocess.check_output(cmd + ["add","type","ethernet","ifname","eth0"],text=True)
        result = subprocess.check_output(cmd + ["modify",*args],input=raw,text=True)
        profile = configparser.ConfigParser()
        profile.read_string(result)
        self.assertEqual(profile["ipv4"]["dns"], self.relay + ";")
        self.assertEqual(profile["ipv6"]["dns"], "::1;")
        self.assertTrue(profile["ipv6"].getboolean("ignore-auto-dns"))

    def test_quad9_dual_stack_including_review(self):
        with patch.object(dns, "dialog", side_effect=["doh","Quad9","off","",""]) as ui:
            dns.main()
        review = ui.call_args_list[-2].args[1]
        url, ips = dns.PROVIDERS["Quad9"]
        for ip in ips:
            self.assertIn(ip, review)
        command = next(c for c in self.command if c[0] == "systemd-run")
        self.assertIn("--upstream-mode=parallel", command)
        self.assertIn("--listen=::1", command)
        for ip in ["9.9.9.9","2620:fe::fe"]:
            self.assertIn("--upstream=" + dns.stamp(url, ip), command)
            self.transport.assert_any_call("/test/bin/dnsproxy", url, ip)
        for qtype in ("A", "AAAA"):
            for listener in self.listeners:
                self.assertTrue(any(c[0] == "dig" and "@"+listener in c and qtype in c for c in self.command))
            self.assertTrue(any(c[0] == "resolvectl" and "--type="+qtype in c for c in self.command))
        self.assertIn("IPv6 HTTPS test passed", ui.call_args.args[1])

    def test_ipv6_only_profile(self):
        self.profile["ipv4.method"] = "disabled"
        self.link = "2001:db8::1/64"
        with patch.object(dns, "dialog", side_effect=["doh","Quad9","off","",""]) as ui:
            dns.main()
        self.assertIn("2620:fe::fe", ui.call_args_list[-2].args[1])
        self.assertIn("IPv4 DoH   No usable address on this link", ui.call_args_list[-2].args[1])
        self.assertIn("skipping 9.9.9.9", ui.call_args_list[-2].args[1])
        self.assertEqual(self.listeners, ["::1"])
        self.assertEqual(self.routing, ["::1"])
        command = next(c for c in self.command if c[0] == "systemd-run")
        self.assertNotIn("--upstream-mode=parallel", command)
        self.assertEqual([x for x in command if x.startswith("--upstream=")],
                         ["--upstream="+dns.stamp("https://dns.quad9.net/dns-query","2620:fe::fe")])
        args = next(x[3:] for x in self.command if x[0] == "device")
        self.assertFalse(any("ipv4." in a for a in args))
        cmd = ["nmcli","--offline","connection"]
        raw = subprocess.check_output(cmd+["add","type","wifi","ssid","test","ipv4.method","disabled"],text=True)
        changed = subprocess.check_output(cmd+["modify",*args],input=raw,text=True)
        self.assertIn("dns=::1;", changed)
        self.assertIn("method=disabled", changed)
        dns.finish_doh(UID, DEV, json.loads(dns.session_file(UID).read_text()))
        self.assertFalse(dns.session_file(UID).exists())

    def test_link_local_only_has_no_ipv6_transport(self):
        self.link = "192.0.2.3/24\nfe80::a/64"
        with patch.object(dns, "dialog", side_effect=["doh","Quad9","off","",""]) as ui:
            dns.main()
        self.assertIn("IPv6 DoH   No usable address", ui.call_args_list[-2].args[1])
        self.assertNotIn("IPv6 HTTPS test passed", ui.call_args.args[1])
        self.assertEqual(self.listeners, [self.relay])
        self.transport.assert_called_once_with("/test/bin/dnsproxy", dns.PROVIDERS["Quad9"][0], "9.9.9.9")
        args = next(x[3:] for x in self.command if x[0] == "device")
        fields = dict(zip(args[::2], args[1::2]))
        self.assertEqual(fields["ipv6.dns"], "")
        self.assertEqual(fields["ipv6.ignore-auto-dns"], "yes")

    def test_primary_ipv6_failure_selects_ipv6_secondary(self):
        self.transport.side_effect = lambda binary, url, ip: ip != self.candidates[2]
        selected, failed = self.start()
        self.assertEqual(selected, [self.candidates[0], self.candidates[3]])
        self.assertEqual(failed, [])

    def test_no_silent_ipv6_downgrade(self):
        self.transport.side_effect = lambda binary, url, ip: ":" not in ip
        with patch.object(dns, "dialog", side_effect=SystemExit(0)) as ui:
            with self.assertRaises(SystemExit):
                self.start()
        self.assertIn("IPv6", ui.call_args.args[1])
        self.assertFalse(self.run.called)
        self.assertFalse(dns.session_file(UID).exists())

    def test_no_https_paths_stops_when_strict(self):
        self.transport.return_value = False
        with self.assertRaisesRegex(dns.Error, "IPv4 and IPv6"):
            self.start()
        self.assertFalse(self.run.called)

    def test_no_https_paths_with_explicit_fallback(self):
        self.transport.return_value = False
        with patch.object(dns, "dialog", return_value="") as ui:
            selected, failed = dns.start_doh(UID, DEV, OLD, self.url, self.candidates, "2001:db8::53")
        self.assertIn("plaintext", ui.call_args.args[1])
        self.assertEqual(failed, ["IPv4","IPv6"])
        self.assertNotIn("passed", dns.transport_status(selected,failed))
        self.assertIn("--fallback=[2001:db8::53]:53", self.command[0])

    def test_unexpected_ipv6_resolver_causes_rollback(self):
        with patch.object(dns, "link_servers", side_effect=lambda dev: self.routing + ["2001:db8::53"]):
            with self.assertRaisesRegex(dns.Error, "exclusively"):
                self.start()
        self.assertFalse(dns.session_file(UID).exists())
        self.assertEqual(self.routing, ["192.0.2.1"])

    def test_aaaa_failure_after_switch_restores_profile(self):
        def execute(*args, **kwargs):
            if "--type=AAAA" in args:
                raise dns.Error("AAAA failed")
            return self.execute(*args, **kwargs)
        self.run.side_effect = execute
        with self.assertRaisesRegex(dns.Error,"AAAA failed"):
            self.start()
        self.assertEqual(self.routing, ["192.0.2.1"])
        self.assertFalse(dns.session_file(UID).exists())

    def test_check_pinned_v6_without_plaintext(self):
        with patch.object(dns.subprocess, "Popen") as spawn, patch.object(dns, "probe") as probe:
            child = spawn.return_value.__enter__.return_value
            child.poll.return_value = None
            self.assertTrue(dns_test_transport("/test/dnsproxy",self.url,self.candidates[2]))
            command = spawn.call_args.args[0]
            self.assertIn("--listen=::1",command)
            self.assertIn("--upstream=" + dns.stamp(self.url, self.candidates[2]), command)
            self.assertFalse(any("fallback" in arg or "insecure" in arg for arg in command))
            self.assertEqual(probe.call_args.args[0],"::1")
            child.terminate.assert_called_once()

    def test_custom_dual_addresses(self):
        with patch.object(dns,"dialog",side_effect=["custom", "https://dns.example.net/query",
                                                    "2001:db8::2,192.0.2.3"]):
            url, ips = dns.select_provider()
        self.assertEqual(ips, ("2001:db8::2","192.0.2.3"))
        self.assertEqual(dns.group_by_family(ips), {4:["192.0.2.3"],6:["2001:db8::2"]})

    def test_aaaa_probe_rejects_a_only(self):
        self.run.return_value = "192.0.2.3"
        self.run.side_effect = None
        with self.assertRaisesRegex(dns.Error, "AAAA"):
            dns.probe("::1")

    def test_stale_session_does_not_claim_ipv6_loopback(self):
        path = dns.session_file(UID)
        dns.save(path, {"key":"127.76.1.1","boot":"a-prior-boot","listeners":["::1"]})
        self.assertFalse(dns.manage_session(UID, DEV, "Test"))
        self.assertFalse(path.exists())
        self.assertFalse(self.nm.called)
        self.assertFalse(self.run.called)

    def test_retest_cannot_hide_ipv6_outage_with_fallback(self):
        dns.start_doh(UID, DEV, OLD, self.url, self.candidates, "192.0.2.9")
        self.transport.side_effect = lambda binary, url, ip: ":" not in ip
        with patch.object(dns, "dialog", return_value="test"):
            with self.assertRaisesRegex(dns.Error, "IPv6"):
                dns.manage_session(UID, DEV, "Home")
        self.assertEqual(self.routing, self.listeners)
        self.assertTrue(dns.session_file(UID).exists())
