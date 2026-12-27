"""No access to a running NetworkManager, DNS server or display needed."""
import configparser
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import dns

UID = '12345678-0000-0000-0000-000000000001'
DEV = 'wlp1s0'
OLD = {f + '.' + key: val for f in dns.FAMILIES for key, val in
       [('method', 'auto'), ('dns', ''), ('ignore-auto-dns', 'no')]}
NEW = dns.proposed(OLD, '192.0.2.1,192.0.2.2 2001:db8::1')


class Plugin(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.backup = self.root / (UID + '.json')
        self.enterContext(patch.object(dns, 'STATE', self.root))
        self.data = OLD.copy()
        self.modified = []
        self.devices = f'{UID}:wifi:{DEV}\n{UID}:vpn:tun0\n{UID}:tun:tailscale0'
        self.reapply = []
        self.enterContext(patch.object(dns, 'nm', self.fake))

    def fake(self, *args):
        if args[-1] == '--active':
            return self.devices
        if args[0] == '-g':
            return 'Test'
        if args[:2] == ('connection', 'modify'):
            self.assertEqual(args[2:4], ('uuid', UID))
            values = dict(zip(args[4::2], args[5::2]))
            self.assertTrue(set(values) <= set(dns.KEYS))
            self.modified.append(values)
            self.data.update(values)
            return ''
        if args[:2] == ('device', 'reapply'):
            self.assertEqual(args[2], DEV)
            if self.reapply:
                raise self.reapply.pop(0)
            return ''
        self.assertEqual(args[-4:], ('connection', 'show', 'uuid', UID))
        return '\n'.join(f'{k}:{v}' for k, v in self.data.items())

    def test_select_physical_connections(self):
        self.devices += f'\n{UID}:802-3-ethernet:eth0'
        self.assertEqual(dns.active(), [(UID, DEV), (UID, 'eth0')])

    def test_validation(self):
        for bad in ['', '1.2.3', '192.0.2.1;rm /', '::', 'ff02::1', 'fe80::1%eth1']:
            with self.subTest(bad=bad), self.assertRaises(dns.Error):
                dns.proposed(OLD, bad)
        one = dns.proposed(OLD, '192.0.2.1, 192.0.2.1')
        self.assertEqual(one['ipv4.dns'], '192.0.2.1')
        self.assertEqual(one['ipv6.ignore-auto-dns'], 'yes')

    def test_disabled_family(self):
        old = {**OLD, 'ipv6.method': 'disabled'}
        with self.assertRaises(dns.Error):
            dns.proposed(old, '2001:db8::1')
        self.assertEqual(dns.proposed(old, '192.0.2.1')['ipv6.ignore-auto-dns'], 'no')

    def test_custom_undo_and_automatic(self):
        self.data['ipv4.dns'] = '192.0.2.99'
        orig = self.data.copy()
        with patch.object(dns, 'dialog', side_effect=['custom','bad','192.0.2.1,192.0.2.2 2001:db8::1','','']):
            dns.main()
        self.assertEqual(self.data, NEW)
        self.assertEqual(json.loads(self.backup.read_text()), orig)
        with patch.object(dns, 'dialog', side_effect=['undo','','']):
            dns.main()
        self.assertEqual(self.data, orig)
        with patch.object(dns, 'dialog', side_effect=['auto','','']):
            dns.main()
        self.assertEqual(self.data, OLD)

    def test_cancel_at_review(self):
        with patch.object(dns, 'dialog', side_effect=['custom','192.0.2.1', SystemExit(0)]):
            with self.assertRaises(SystemExit):
                dns.main()
        self.assertFalse(self.modified)
        self.assertFalse(self.backup.exists())

    def test_stale(self):
        self.devices = ''
        with self.assertRaises(dns.Error):
            dns.apply(UID, DEV, OLD, NEW)
        self.assertFalse(self.modified)

    def test_recovery(self):
        dns.save(self.backup, NEW)
        self.reapply = [dns.Error('test failure')]
        with self.assertRaisesRegex(dns.Error, 'restored'):
            dns.apply(UID, DEV, OLD, NEW)
        self.assertEqual(len(self.modified), 2)
        self.assertEqual(self.data, OLD)
        self.assertEqual(json.loads(self.backup.read_text()), NEW)

    def test_failed_recovery_keeps_backup(self):
        self.reapply = [dns.Error('apply failed'), dns.Error('rollback failed')]
        with self.assertRaisesRegex(dns.Error, 'Could not confirm recovery'):
            dns.apply(UID, DEV, OLD, NEW)
        self.assertEqual(json.loads(self.backup.read_text()), OLD)

    def test_real_nmcli_offline(self):
        def offline(*args, profile=None):
            return subprocess.run(['nmcli', '--offline', 'connection', *args], input=profile,
                                  check=True, text=True, capture_output=True).stdout
        for kind in (['ethernet'], ['wifi','ssid','Test']):
            text = offline('add','con-name','Test','type',*kind,'ipv4.dns-search','example.org')
            for target in [NEW, dns.proposed(NEW)]:
                text = offline('modify', *dns.properties(target, dns.KEYS), profile=text)
                config = configparser.ConfigParser()
                config.read_string(text)
                for f in dns.FAMILIES:
                    self.assertEqual(config[f].get('dns','').strip(';').replace(';',','), target[f+'.dns'])
                    self.assertEqual(config[f].getboolean('ignore-auto-dns',False), target[f+'.ignore-auto-dns']=='yes')
                self.assertEqual(config['ipv4']['dns-search'], 'example.org;')


if __name__ == '__main__':
    unittest.main()
