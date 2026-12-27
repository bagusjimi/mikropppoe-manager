import unittest
from unittest.mock import patch, MagicMock
from contextlib import contextmanager
import network

class UploadTests(unittest.TestCase):
    def setUp(self):
        self.api = MagicMock()
        self.api.get_resource.side_effect = lambda name: {"/ip/hotspot": MagicMock(get=MagicMock(return_value=[{"profile":"default"}])), "/ip/hotspot/profile": MagicMock(get=MagicMock(return_value=[{"html-directory":"hotspot"}]))}[name]
        @contextmanager
        def connection(): yield self.api
        self.connection = connection
        self.ftp = MagicMock()
        self.ftp.nlst.return_value = ["login.html"]
        self.patches = [patch('network.api_connection', self.connection), patch('config.demo_mode', return_value=False), patch('config.get_router_config', return_value={'host':'router','username':'u','password':'p'}), patch('ftplib.FTP', return_value=self.ftp)]
        for p in self.patches: p.start(); self.addCleanup(p.stop)

    def test_backup_before_install(self):
        result = network.install_hotspot_login('hotspot1')
        self.assertIn('cadangan', result)
        calls = self.ftp.rename.call_args_list
        self.assertEqual(calls[0].args[0], 'login.html')
        self.assertEqual(calls[1].args[1], 'login.html')

    def test_restore_if_install_fails(self):
        self.ftp.rename.side_effect = [None, OSError('failed'), None]
        with self.assertRaises(network.MikroTikError): network.install_hotspot_login('hotspot1')
        self.assertEqual(self.ftp.rename.call_args_list[2].args[1], 'login.html')

class TrialTests(unittest.TestCase):
    def test_trial_preserves_login_methods(self):
        api = MagicMock()
        server = MagicMock(get=MagicMock(return_value=[{"profile":"hs"}]))
        profile = MagicMock(get=MagicMock(return_value=[{"id":"*1", "name":"hs", "login-by":"cookie,http-chap"}]))
        users = MagicMock(get=MagicMock(return_value=[{"name":"default"}]))
        api.get_resource.side_effect = lambda name: {"/ip/hotspot":server, "/ip/hotspot/profile":profile, "/ip/hotspot/user/profile":users}[name]
        @contextmanager
        def connection(): yield api
        with patch("network.api_connection", connection):
            network.set_hotspot_trial("hotspot1", True, "15m", "1d", "default")
        self.assertEqual(profile.set.call_args.kwargs["login-by"], "cookie,http-chap,trial")

    def test_invalid_duration_does_not_connect(self):
        with patch("network.api_connection") as connection:
            with self.assertRaises(network.MikroTikError): network.set_hotspot_trial("hotspot1", True, "bad", "1d", "default")
            connection.assert_not_called()

if __name__ == '__main__': unittest.main()
