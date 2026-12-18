"""Unit tests for beefy_idle_watcher pure functions.

Fixtures are real samples captured from beefy (2026-06-25). Run:
    python3 -m unittest test_beefy_idle_watcher -v
"""
import os
import pathlib
import unittest

import beefy_idle_watcher as biw
from beefy_idle_watcher import (
    parse_listen_ports, count_inbound, count_interactive_ssh, vscode_remote_active,
    cpu_busy_pct, net_kbps, disk_kbps,
    parse_published_ports, parse_local_addrs, count_ct_inbound,
    evaluate, update_idle, should_sleep, load_config,
    vpn_upload_kbps, default_route_iface, vpn_uplink,
)


class TestConnections(unittest.TestCase):
    def test_parse_listen_ports_drops_loopback(self):
        txt = ("LISTEN 0 4096 0.0.0.0:22 0.0.0.0:*\n"
               "LISTEN 0 4096 0.0.0.0:9001 0.0.0.0:*\n"
               "LISTEN 0 4096 127.0.0.1:631 0.0.0.0:*\n"
               "LISTEN 0 4096 127.0.0.53%lo:53 0.0.0.0:*\n"
               "LISTEN 0 4096 [::]:22 [::]:*\n"
               "LISTEN 0 4096 [::1]:631 [::]:*\n")
        self.assertEqual(parse_listen_ports(txt), {22, 9001})

    def test_count_inbound_excludes_ssh_and_outbound(self):
        txt = ("ESTAB 0 0 192.168.1.102:9001 192.168.1.50:55512\n"
               "ESTAB 0 0 192.168.1.102:22 192.168.1.2:39778\n"
               "ESTAB 0 0 192.168.1.102:51118 160.79.104.10:443\n")
        self.assertEqual(count_inbound(txt, {22, 9001}, {22}), 1)

    def test_count_inbound_ignores_loopback_clients(self):
        # beefy's own jobs call Radarr/Sonarr on 127.0.0.1 (docker-proxy) every few minutes: that is no one using a service
        txt = ("ESTAB 0 0 127.0.0.1:7878 127.0.0.1:44806\n"
               "ESTAB 0 0 [::1]:8989 [::1]:51346\n"
               "ESTAB 0 0 [::ffff:127.0.0.1]:8096 [::ffff:127.0.0.1]:40000\n"
               "ESTAB 0 0 192.168.1.102:9001 192.168.1.2:55512\n")
        self.assertEqual(count_inbound(txt, {7878, 8989, 8096, 9001}, {22}), 1)

    def test_count_inbound_none(self):
        self.assertEqual(count_inbound("", {22, 9001}, {22}), 0)


class TestConntrack(unittest.TestCase):
    PORTS = ("0.0.0.0:8090->8080/tcp, [::]:8090->8080/tcp\n"
             "8080/tcp\n"
             "0.0.0.0:8080-8081->8080-8081/tcp, 0.0.0.0:9696->9696/tcp, 8388/udp\n"
             "127.0.0.1:5000->5000/tcp, 0.0.0.0:53->53/udp\n")

    def test_published_ports_tcp_only_expands_ranges(self):
        self.assertEqual(parse_published_ports(self.PORTS),
                         {8090, 8080, 8081, 9696, 5000})

    def test_published_ports_empty(self):
        self.assertEqual(parse_published_ports(""), set())

    def test_local_addrs(self):
        txt = ("2: enp6s0    inet 192.168.1.102/24 brd 192.168.1.255 scope global enp6s0\n"
               "1: lo    inet 127.0.0.1/8 scope host lo\n"
               "5: br-1    inet 172.28.14.1/24 brd 172.28.14.255 scope global br-1\n")
        self.assertEqual(parse_local_addrs(txt),
                         {"192.168.1.102", "127.0.0.1", "172.28.14.1"})

    CT = (
        "tcp 6 431992 ESTABLISHED src=192.168.1.2 dst=192.168.1.102 sport=53840 dport=8090 src=172.28.14.4 dst=192.168.1.2 sport=8080 dport=53840 [ASSURED] mark=0 use=1\n"
        "tcp 6 431997 ESTABLISHED src=172.28.14.2 dst=172.65.90.26 sport=56090 dport=443 src=172.65.90.26 dst=192.168.1.102 sport=443 dport=56090 [ASSURED] mark=0 use=1\n"
        "tcp 6 431990 ESTABLISHED src=192.168.1.2 dst=192.168.1.102 sport=38198 dport=9001 src=172.18.0.2 dst=192.168.1.2 sport=9001 dport=38198 [ASSURED] mark=0 use=1\n"
        "tcp 6 431999 ESTABLISHED src=192.168.1.2 dst=192.168.1.102 sport=38102 dport=22 src=192.168.1.102 dst=192.168.1.2 sport=22 dport=38102 [ASSURED] mark=0 use=1\n"
        "tcp 6 100 ESTABLISHED src=172.28.14.4 dst=192.168.1.2 sport=40000 dport=8090 src=192.168.1.2 dst=172.28.14.4 sport=8090 dport=40000 [ASSURED] mark=0 use=1\n"
        "tcp 6 118 TIME_WAIT src=192.168.1.2 dst=192.168.1.102 sport=1 dport=8090 src=172.28.14.4 dst=192.168.1.2 sport=8080 dport=1 [ASSURED] mark=0 use=1\n")
    LOCAL = {"192.168.1.102", "127.0.0.1"}

    def test_counts_dnat_flow_to_published_port(self):
        self.assertEqual(count_ct_inbound(self.CT, self.LOCAL, {8090, 9001}, {22, 9001}), 1)

    def test_ignores_outbound_and_non_established_and_foreign_dst(self):
        self.assertEqual(count_ct_inbound(self.CT, self.LOCAL, {8090}, set()), 1)

    def test_exclude_port(self):
        self.assertEqual(count_ct_inbound(self.CT, self.LOCAL, {8090, 9001}, {8090, 9001}), 0)

    def test_stale_flow_ignored(self):
        stale = self.CT.replace("431992", "431000")
        self.assertEqual(count_ct_inbound(stale, self.LOCAL, {8090}, set(), 432000, 300), 0)
        self.assertEqual(count_ct_inbound(self.CT, self.LOCAL, {8090}, set(), 432000, 300), 1)

    def test_empty(self):
        self.assertEqual(count_ct_inbound("", self.LOCAL, {8090}, set()), 0)

    # nf_conntrack_acct=1 adds packets=/bytes= per direction
    ACCT = (
        "tcp 6 431999 ESTABLISHED src=192.168.1.2 dst=192.168.1.102 sport=42138 dport=8096 packets=600 bytes=40000 src=172.28.11.3 dst=192.168.1.2 sport=8096 dport=42138 packets=650 bytes=15000 [ASSURED] mark=0 use=1\n"
        "tcp 6 431998 ESTABLISHED src=192.168.1.2 dst=192.168.1.102 sport=43168 dport=8096 packets=800 bytes=30000 src=172.28.11.3 dst=192.168.1.2 sport=8096 dport=43168 packets=800 bytes=1100000 [ASSURED] mark=0 use=1\n")
    KEY_SSE = ("192.168.1.2", "42138", "192.168.1.102", "8096")
    KEY_API = ("192.168.1.2", "43168", "192.168.1.102", "8096")

    def test_ct_flow_bytes_sums_both_directions(self):
        self.assertEqual(biw.ct_flow_bytes(self.ACCT),
                         {self.KEY_SSE: 55000, self.KEY_API: 1130000})

    def test_ct_flow_bytes_without_accounting_is_empty(self):
        self.assertEqual(biw.ct_flow_bytes(self.CT), {})

    def test_heartbeat_only_flow_is_idle(self):
        prev = {self.KEY_SSE: 55000 - 200, self.KEY_API: 1130000 - 5000}
        self.assertEqual(count_ct_inbound(self.ACCT, self.LOCAL, {8096}, set(), 432000, 300,
                                          prev, 1024), 1)

    def test_all_quiet_flows_idle(self):
        prev = {self.KEY_SSE: 55000 - 34, self.KEY_API: 1130000}
        self.assertEqual(count_ct_inbound(self.ACCT, self.LOCAL, {8096}, set(), 432000, 300,
                                          prev, 1024), 0)

    def test_new_flow_counts_its_total(self):
        self.assertEqual(count_ct_inbound(self.ACCT, self.LOCAL, {8096}, set(), 432000, 300,
                                          {}, 1024), 2)

    def test_flow_without_accounting_falls_back_to_age(self):
        self.assertEqual(count_ct_inbound(self.CT, self.LOCAL, {8090}, set(), 432000, 300,
                                          {}, 1024), 1)

    def test_active_ct_peers_lists_only_busy_flows(self):
        prev = {self.KEY_SSE: 55000 - 34, self.KEY_API: 1130000 - 5000}
        self.assertEqual(biw.active_ct_peers(self.ACCT, self.LOCAL, {8096}, set(), 432000, 300,
                                             prev, 1024), ["192.168.1.2:43168"])

    def test_config_ct_min_bytes(self):
        self.assertEqual(load_config({})["CT_MIN_BYTES"], 1024)
        self.assertEqual(load_config({"CT_MIN_BYTES": "4096"})["CT_MIN_BYTES"], 4096)

    def test_unpublished_port_not_counted(self):
        self.assertEqual(count_ct_inbound(self.CT, self.LOCAL, {9999}, set()), 0)


class TestSessions(unittest.TestCase):
    # Real `ps -eo args` titles captured from beefy: @pts = interactive,
    # @notty = automation, [priv] = the parent, plus unrelated processes.
    PS = ("sshd-session: buntu@pts/0\n"
          "sshd-session: buntu@notty\n"
          "sshd-session: buntu [priv]\n"
          "sshd-session: root@pts/3\n"
          "-bash\n"
          "/usr/lib/systemd/systemd --user\n"
          "python3 -m http.server 8080\n")

    def test_counts_only_interactive_pts(self):
        self.assertEqual(count_interactive_ssh(self.PS), 2)   # buntu@pts/0, root@pts/3

    def test_no_interactive(self):
        self.assertEqual(count_interactive_ssh(""), 0)
        self.assertEqual(count_interactive_ssh("sshd-session: buntu@notty\n-bash\n"), 0)


class TestVSCode(unittest.TestCase):
    # Real `.vscode-server` node server line captured from beefy.
    SERVER = ("/home/buntu/.vscode-server/cli/servers/Stable-7e7950df/server/node "
              "/home/buntu/.vscode-server/cli/servers/Stable-7e7950df/server/out/"
              "server-main.js --connection-token=remotessh --start-server\n")

    def test_detects_running_server(self):
        ps = ("sshd-session: buntu@notty\n" + self.SERVER + "-bash\n")
        self.assertTrue(vscode_remote_active(ps))

    def test_absent_when_not_connected(self):
        # The CLI/agent processes alone (no running server-main.js) do not count.
        ps = ("sshd-session: buntu@notty\n"
              "/home/buntu/.vscode-server/code-93cfdd48 --cli-data-dir x agent host\n"
              "-bash\n")
        self.assertFalse(vscode_remote_active(ps))


class TestRates(unittest.TestCase):
    def test_cpu_busy_pct(self):
        a = "cpu  100 0 100 1000 0 0 0 0 0 0\n"
        b = "cpu  150 0 150 1700 0 0 0 0 0 0\n"   # busy +100, idle +700, total +800
        self.assertAlmostEqual(cpu_busy_pct(a, b), 12.5, places=1)

    def test_cpu_no_delta(self):
        a = "cpu  1 1 1 1 1 0 0 0 0 0\n"
        self.assertEqual(cpu_busy_pct(a, a), 0.0)

    def test_net_kbps(self):
        a = "enp6s0: 1000 0 0 0 0 0 0 0 2000 0\n"
        b = "enp6s0: 6000 0 0 0 0 0 0 0 7000 0\n"  # +5000 rx +5000 tx = 10000B/10s/1000
        self.assertAlmostEqual(net_kbps(a, b, "enp6s0", 10), 1.0, places=2)

    def test_net_missing_nic(self):
        self.assertEqual(net_kbps("lo: 1 2 3\n", "lo: 1 2 3\n", "enp6s0", 10), 0.0)

    def test_disk_kbps(self):
        a = "8 0 sda 0 0 1000 0 0 0 1000 0 0 0 0\n"
        b = "8 0 sda 0 0 3000 0 0 0 1000 0 0 0 0\n"  # +2000 sectors *512 /10s /1000
        self.assertAlmostEqual(disk_kbps(a, b, ["sda"], 10), 102.4, places=1)

    def test_disk_multi(self):
        a = ("8 0 sda 0 0 100 0 0 0 0 0 0\n"
             "8 16 sdb 0 0 0 0 0 0 100 0 0\n")
        b = ("8 0 sda 0 0 200 0 0 0 0 0 0\n"
             "8 16 sdb 0 0 0 0 0 0 300 0 0\n")  # sda +100 read, sdb +200 write = 300 sectors
        self.assertAlmostEqual(disk_kbps(a, b, ["sda", "sdb"], 10),
                               300 * 512 / 1000.0 / 10, places=2)

    def test_net_clamps_counter_reset(self):
        # b < a (NIC removed/re-added resets the counter) must read 0, not negative
        a = "enp6s0: 9000 0 0 0 0 0 0 0 9000 0\n"
        b = "enp6s0: 100 0 0 0 0 0 0 0 100 0\n"
        self.assertEqual(net_kbps(a, b, "enp6s0", 10), 0.0)

    def test_disk_clamps_counter_reset(self):
        a = "8 0 sda 0 0 9000 0 0 0 9000 0 0\n"
        b = "8 0 sda 0 0 100 0 0 0 100 0 0\n"
        self.assertEqual(disk_kbps(a, b, ["sda"], 10), 0.0)


class TestDecision(unittest.TestCase):
    def test_evaluate_inhibit_forces_busy(self):
        busy, reasons = evaluate(
            {"conns": False, "ssh": False, "cpu": False, "net": False, "disk": False},
            inhibit=True)
        self.assertTrue(busy)
        self.assertIn("inhibit", reasons)

    def test_evaluate_idle(self):
        busy, reasons = evaluate(
            {"conns": False, "ssh": False, "cpu": False, "net": False, "disk": False},
            inhibit=False)
        self.assertFalse(busy)
        self.assertEqual(reasons, [])

    def test_evaluate_names_busy_probes(self):
        busy, reasons = evaluate(
            {"conns": True, "ssh": False, "cpu": False, "net": False, "disk": True},
            inhibit=False)
        self.assertTrue(busy)
        self.assertEqual(set(reasons), {"conns", "disk"})

    def test_update_idle(self):
        self.assertEqual(update_idle(True, 1000, 1500), 1500)   # busy resets
        self.assertEqual(update_idle(False, 1000, 1500), 1000)  # idle keeps

    def test_should_sleep_boundary(self):
        self.assertFalse(should_sleep(1000, 1000 + 899, 15))    # 14m59s
        self.assertTrue(should_sleep(1000, 1000 + 900, 15))     # exactly 15m


class TestConfig(unittest.TestCase):
    def test_defaults(self):
        cfg = load_config({})
        self.assertEqual(cfg["DRY_RUN"], True)
        self.assertEqual(cfg["IDLE_MINUTES"], 15)
        self.assertEqual(cfg["CPU_BUSY_PCT"], 15.0)
        self.assertEqual(cfg["DATA_DISKS"], ["sda", "sdb", "sdc"])
        self.assertEqual(cfg["EXCLUDE_PORTS"], {22})

    def test_overrides(self):
        cfg = load_config({"DRY_RUN": "0", "IDLE_MINUTES": "5",
                           "DATA_DISKS": "sda sdb", "EXCLUDE_PORTS": "22 9001"})
        self.assertEqual(cfg["DRY_RUN"], False)
        self.assertEqual(cfg["IDLE_MINUTES"], 5)
        self.assertEqual(cfg["DATA_DISKS"], ["sda", "sdb"])
        self.assertEqual(cfg["EXCLUDE_PORTS"], {22, 9001})

    def test_tolerates_inline_comments_and_quotes(self):
        # systemd EnvironmentFile keeps inline '# comments' and quotes literal —
        # the parser must survive them (regression: ValueError on int()).
        cfg = load_config({
            "SAMPLE_INTERVAL": "60        # seconds between samples",
            "CPU_BUSY_PCT": "15           # percent",
            "DATA_DISKS": '"sda sdb sdc"  # data disks, not the OS nvme',
            "EXCLUDE_PORTS": '"22"        # ssh',
            "DRY_RUN": "1                 # log only",
        })
        self.assertEqual(cfg["SAMPLE_INTERVAL"], 60)
        self.assertEqual(cfg["CPU_BUSY_PCT"], 15.0)
        self.assertEqual(cfg["DATA_DISKS"], ["sda", "sdb", "sdc"])
        self.assertEqual(cfg["EXCLUDE_PORTS"], {22})
        self.assertEqual(cfg["DRY_RUN"], True)


class TestUploadsIgnored(unittest.TestCase):
    # VPN container netns /proc/<pid>/net/dev: eth0 = encrypted uplink, tun0 = tunnel payload
    def dev(self, eth_rx, eth_tx, tun_rx, tun_tx):
        return ("    lo: 5 0 0 0 0 0 0 0 5 0\n"
                "  eth0: %d 0 0 0 0 0 0 0 %d 0\n"
                "  tun0: %d 0 0 0 0 0 0 0 %d 0\n" % (eth_rx, eth_tx, tun_rx, tun_tx))

    def test_seeding_counts_as_vpn_upload(self):
        a = self.dev(0, 0, 0, 0)
        b = self.dev(40_000, 1_060_000, 30_000, 1_000_000)  # 1 MB/s seeding for 1 s, acks in
        self.assertAlmostEqual(vpn_upload_kbps(a, b, "eth0", "tun0", 1), 1070.0, places=1)

    def test_download_through_vpn_still_counts(self):
        a = self.dev(0, 0, 0, 0)
        b = self.dev(1_050_000, 30_000, 1_000_000, 20_000)  # 1 MB/s download for 1 s
        self.assertAlmostEqual(vpn_upload_kbps(a, b, "eth0", "tun0", 1), 80.0, places=1)

    def test_missing_vpn_namespace_subtracts_nothing(self):
        self.assertEqual(vpn_upload_kbps(None, self.dev(9, 9, 0, 0), "eth0", "tun0", 1), 0.0)
        self.assertEqual(vpn_upload_kbps(self.dev(0, 0, 0, 0), None, "eth0", "tun0", 1), 0.0)

    # gluetun's main routing table, captured 2026-11-03: eth1 carries the default route, eth0 is an idle second network
    ROUTE = ("Iface\tDestination\tGateway \tFlags\tRefCnt\tUse\tMetric\tMask\t\tMTU\tWindow\tIRTT\n"
             "eth1\t00000000\t010A1CAC\t0003\t0\t0\t0\t00000000\t0\t0\t0\n"
             "eth1\t000A1CAC\t00000000\t0001\t0\t0\t0\t00FFFFFF\t0\t0\t0\n"
             "eth0\t00121CAC\t00000000\t0001\t0\t0\t0\t00FFFFFF\t0\t0\t0\n")

    def test_default_route_iface_from_gluetun_routes(self):
        self.assertEqual(default_route_iface(self.ROUTE), "eth1")

    def test_default_route_iface_missing(self):
        self.assertIsNone(default_route_iface(self.ROUTE.replace("eth1\t00000000", "eth1\t0000000A")))
        self.assertIsNone(default_route_iface(None))

    def test_auto_uplink_follows_default_route(self):
        self.assertEqual(vpn_uplink("auto", self.ROUTE), "eth1")
        self.assertEqual(vpn_uplink("eth0", self.ROUTE), "eth0")
        self.assertIsNone(vpn_uplink("auto", None))

    def test_unknown_uplink_subtracts_nothing(self):
        self.assertEqual(vpn_upload_kbps(self.dev(0, 0, 0, 0), self.dev(9, 9, 0, 0), None, "tun0", 1), 0.0)

    def test_auto_is_the_default(self):
        self.assertEqual(load_config({})["VPN_UPLINK"], "auto")

    def test_vpn_counter_reset_subtracts_nothing(self):
        a = self.dev(9_000_000, 9_000_000, 0, 0)
        b = self.dev(100, 100, 0, 0)  # container restarted: new netns, counters from 0
        self.assertEqual(vpn_upload_kbps(a, b, "eth0", "tun0", 10), 0.0)


    def test_config_defaults_off_and_overrides(self):
        cfg = load_config({})
        self.assertEqual(cfg["VPN_CONTAINER"], "")
        cfg = load_config({"VPN_CONTAINER": "movie-gluetun", "VPN_UPLINK": "eth0", "VPN_TUNNEL": "tun0"})
        self.assertEqual((cfg["VPN_CONTAINER"], cfg["VPN_UPLINK"], cfg["VPN_TUNNEL"]),
                         ("movie-gluetun", "eth0", "tun0"))


class TestIdleMetrics(unittest.TestCase):
    def test_render_marks_active_reasons(self):
        out = biw.render_idle_metrics(["conns", "net"], "192.168.1.50:55512", 1000)
        self.assertIn('beefy_idle_busy{reason="conns"} 1', out)
        self.assertIn('beefy_idle_busy{reason="net"} 1', out)
        self.assertIn('beefy_idle_busy{reason="disk"} 0', out)
        self.assertIn('beefy_idle_info{detail="192.168.1.50:55512"} 1', out)
        self.assertIn("beefy_idle_updated_timestamp_seconds 1000", out)

    def test_render_idle_has_all_zero_and_empty_detail(self):
        out = biw.render_idle_metrics([], "", 5)
        self.assertNotIn("} 1\n", out.replace("beefy_idle_info{detail=\"\"} 1\n", ""))
        self.assertIn('beefy_idle_info{detail=""} 1', out)

    def test_render_covers_every_reason_label(self):
        out = biw.render_idle_metrics([], "", 5)
        for r in ("conns", "ssh", "vscode", "cpu", "net", "disk", "inhibit", "probe_error"):
            self.assertIn('beefy_idle_busy{reason="%s"} 0' % r, out)

    def test_detail_is_sanitised_and_short(self):
        out = biw.render_idle_metrics(["conns"], 'a"b\\c\nd{e}' + "x" * 200, 5)
        line = [l for l in out.splitlines() if l.startswith("beefy_idle_info")][0]
        detail = line.split('"')[1]
        self.assertLessEqual(len(detail), 80)
        for ch in '"\\{}\n':
            self.assertNotIn(ch, detail)

    def test_parse_btime_from_proc_stat(self):
        stat = "cpu  1 2 3 4\nintr 5\nctxt 99\nbtime 1793070000\nprocesses 7\n"
        self.assertEqual(biw.parse_btime(stat), 1793070000)

    def test_parse_btime_missing_is_none(self):
        self.assertIsNone(biw.parse_btime("cpu  1 2 3 4\n"))
        self.assertIsNone(biw.parse_btime(""))

    def test_render_includes_boot_time(self):
        out = biw.render_idle_metrics([], "", 5, 1793070000)
        self.assertIn("# HELP beefy_boot_time_seconds ", out)
        self.assertIn("# TYPE beefy_boot_time_seconds gauge", out)
        self.assertIn("beefy_boot_time_seconds 1793070000\n", out)

    def test_render_without_boot_time_omits_metric(self):
        self.assertNotIn("beefy_boot_time_seconds", biw.render_idle_metrics([], "", 5))

    def test_first_inbound_peer_from_ss(self):
        txt = ("ESTAB 0 0 192.168.1.102:22 192.168.1.2:39778\n"
               "ESTAB 0 0 192.168.1.102:8096 192.168.1.50:55512\n")
        self.assertEqual(biw.first_inbound_peer(txt, {22, 8096}, {22}, ""), "192.168.1.50:55512")

    def test_first_inbound_peer_falls_back_to_conntrack(self):
        ct = ("tcp 6 431992 ESTABLISHED src=192.168.1.2 dst=192.168.1.102 sport=53840 "
              "dport=8090 src=172.28.14.4 dst=192.168.1.2 sport=8080 dport=53840 [ASSURED]\n")
        self.assertEqual(
            biw.first_inbound_peer("", {22}, {22}, ct, {"192.168.1.102"}, {8090}),
            "192.168.1.2:53840")

    def test_first_inbound_peer_none(self):
        self.assertEqual(biw.first_inbound_peer("", {22}, {22}, ""), "")

    def test_detail_text_per_reason(self):
        self.assertEqual(biw.idle_detail(["inhibit"], "", {}), "keep-awake file")
        self.assertEqual(biw.idle_detail(["vscode"], "", {}), "VS Code Remote")
        self.assertEqual(biw.idle_detail(["conns"], "1.2.3.4:5", {}), "conn from 1.2.3.4")
        self.assertEqual(biw.idle_detail(["ssh"], "", {"ssh": 2}), "interactive ssh x2")
        self.assertEqual(biw.idle_detail(["cpu", "net", "disk"], "", {"cpu": 31.4, "net": 512.0, "disk": 9.0}), "cpu, net, disk")

    def test_detail_label_is_bounded_numbers_go_to_gauges(self):
        a = biw.idle_detail(["cpu", "conns"], "1.2.3.4:55512", {"cpu": 61.0})
        b = biw.idle_detail(["cpu", "conns"], "1.2.3.4:40001", {"cpu": 12.0})
        self.assertEqual(a, b)
        out = biw.render_idle_metrics(["cpu", "disk"], a, 5, stats={"cpu": 61.04, "net": 3.0, "disk": 224890.4, "ssh": 1})
        self.assertIn("beefy_idle_cpu_percent 61.0\n", out)
        self.assertIn("beefy_idle_net_kbytes_per_second 3.0\n", out)
        self.assertIn("beefy_idle_disk_kbytes_per_second 224890.4\n", out)
        self.assertIn("# TYPE beefy_idle_cpu_percent gauge", out)
        self.assertNotIn("beefy_idle_cpu_percent", biw.render_idle_metrics([], "", 5))
        self.assertEqual(biw.idle_detail([], "", {}), "")

    def test_hwmon_temps_read_package_and_pch(self):
        import os, tempfile
        d = tempfile.mkdtemp()
        def chip(n, name, temps):
            p = os.path.join(d, n); os.makedirs(p)
            open(os.path.join(p, "name"), "w").write(name + "\n")
            for i, (label, v) in enumerate(temps, 1):
                if label: open(os.path.join(p, "temp%d_label" % i), "w").write(label + "\n")
                open(os.path.join(p, "temp%d_input" % i), "w").write("%d\n" % v)
        chip("hwmon0", "nvme", [("Composite", 40000)])
        chip("hwmon1", "coretemp", [("Package id 0", 48000), ("Core 0", 45000)])
        chip("hwmon2", "pch_cometlake", [(None, 51500)])
        self.assertEqual(biw.read_hwmon_temps(d), {"cpu_temp": 48.0, "pch_temp": 51.5})
        self.assertEqual(biw.read_hwmon_temps(os.path.join(d, "none")), {})

    def test_temps_rendered_as_gauges(self):
        out = biw.render_idle_metrics([], "", 5, stats={"cpu_temp": 48.0, "pch_temp": 51.5})
        self.assertIn("beefy_idle_cpu_temp_celsius 48.0\n", out)
        self.assertIn("beefy_idle_pch_temp_celsius 51.5\n", out)

    def test_write_idle_metrics_is_atomic_and_readable(self):
        import os, tempfile
        d = tempfile.mkdtemp()
        path = os.path.join(d, "idle.prom")
        biw.write_idle_metrics(path, "x 1\n")
        self.assertEqual(open(path).read(), "x 1\n")
        self.assertEqual(os.listdir(d), ["idle.prom"])
        self.assertEqual(os.stat(path).st_mode & 0o777, 0o644)

    def test_write_failure_is_swallowed(self):
        biw.write_idle_metrics("/nonexistent-dir/idle.prom", "x\n")

    def test_config_metrics_file(self):
        self.assertEqual(load_config({}) ["METRICS_FILE"], "/run/beefy-idle.prom")
        self.assertEqual(load_config({"METRICS_FILE": "/tmp/x.prom"})["METRICS_FILE"], "/tmp/x.prom")


class TestVersion(unittest.TestCase):
    def test_version_is_set(self):
        self.assertTrue(biw.VERSION and biw.VERSION[0].isdigit())

    def test_start_banner_includes_version_and_config(self):
        banner = biw.start_banner("9.9.9", load_config({}))
        self.assertIn("v9.9.9", banner)
        self.assertIn("dry_run", banner)
        self.assertIn("idle=15m", banner)


class TestClock(unittest.TestCase):
    def test_elapsed_clock_is_monotonic(self):
        # Idle timing must use a monotonic clock so a wall-clock step (NTP / manual
        # set-time) can't shorten or extend how long beefy is considered idle.
        self.assertIs(biw._now, biw.time.monotonic)

    def test_snapshot_time_comes_from_the_elapsed_clock(self):
        # _snapshot()["t"] (the rate-math denominator) must read the monotonic seam,
        # not the wall clock.
        real = biw._now
        try:
            biw._now = lambda: 4242.0
            self.assertEqual(biw._snapshot(load_config({}))["t"], 4242.0)
        finally:
            biw._now = real


class TestActivityGate(unittest.TestCase):
    """fastpi polls the activity gate (8095) every 30 s while beefy is up: that must never count as use."""
    LOCAL = {"192.168.1.102", "127.0.0.1"}
    LISTEN = {22, 8095, 8096, 8097, 9001}

    @staticmethod
    def shipped_conf():
        import os
        env = {}
        with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "beefy-idle.conf")) as f:
            for line in f:
                k, sep, v = line.strip().partition("=")
                if sep and not k.startswith("#"):
                    env[k] = v
        return load_config(env)

    def test_gate_port_is_excluded_in_shipped_conf(self):
        self.assertIn(8095, self.shipped_conf()["EXCLUDE_PORTS"])

    def test_inbound_gate_connection_from_fastpi_is_not_busy(self):
        ex = self.shipped_conf()["EXCLUDE_PORTS"]
        gate = "ESTAB 0 0 192.168.1.102:8095 192.168.1.2:51234\n"
        self.assertEqual(count_inbound(gate, self.LISTEN, ex), 0)
        ct = ("tcp 6 431999 ESTABLISHED src=192.168.1.2 dst=192.168.1.102 sport=51234 dport=8095 "
              "packets=9 bytes=40000 src=172.28.11.9 dst=192.168.1.2 sport=8080 dport=51234 "
              "packets=9 bytes=900000 [ASSURED] mark=0 use=1\n")
        self.assertEqual(count_ct_inbound(ct, self.LOCAL, self.LISTEN, ex, 432000, 300, {}, 1024), 0)

    def test_jellyfin_and_popular_connections_still_busy(self):
        ex = self.shipped_conf()["EXCLUDE_PORTS"]
        txt = ("ESTAB 0 0 192.168.1.102:8096 192.168.1.2:51235\n"
               "ESTAB 0 0 192.168.1.102:8097 192.168.1.2:51236\n")
        self.assertEqual(count_inbound(txt, self.LISTEN, ex), 2)


class TestResources(unittest.TestCase):
    """Aggregate resource figures for fastpi's activity page (resources.json, served by the activity gate)."""
    MEMINFO = "MemTotal:       64338400 kB\nMemFree:        43543636 kB\nMemAvailable:   58467792 kB\nBuffers:          123 kB\n"

    def test_ram_used_is_total_minus_available(self):
        self.assertEqual(biw.mem_used_total(self.MEMINFO), ((64338400 - 58467792) * 1024, 64338400 * 1024))
        self.assertIsNone(biw.mem_used_total("MemFree: 1 kB\n"))

    def test_cgroup_cpu_usage(self):
        self.assertEqual(biw.cgroup_cpu_usec("usage_usec 1163306583\nuser_usec 971531522\n"), 1163306583)
        self.assertIsNone(biw.cgroup_cpu_usec(""))

    def test_cgroup_memory_leaves_out_the_inactive_page_cache(self):
        stat = "anon 422948864\nfile 7943233536\ninactive_file 7585140736\nactive_file 204738560\n"
        self.assertEqual(biw.cgroup_mem_bytes("8567152640\n", stat), 8567152640 - 7585140736)
        self.assertIsNone(biw.cgroup_mem_bytes("", stat))
        self.assertEqual(biw.cgroup_mem_bytes("100\n", "inactive_file 500\n"), 0)

    def test_container_cpu_is_a_share_of_the_whole_host(self):
        # 12 threads, 60 s: 72 s of CPU time = 10 % of the host
        self.assertAlmostEqual(biw.cgroup_cpu_pct(1_000_000, 73_000_000, 60, 12), 10.0)
        self.assertIsNone(biw.cgroup_cpu_pct(None, 5, 60, 12))
        self.assertIsNone(biw.cgroup_cpu_pct(5_000_000, 1_000_000, 60, 12), "container restarted: counter reset")
        self.assertIsNone(biw.cgroup_cpu_pct(1, 2, 0, 12))

    def test_upload_is_the_nic_tx_rate_in_kbit(self):
        a = "enp6s0: 1000 0 0 0 0 0 0 0 1000000 0 0 0 0 0 0 0\n"
        b = "enp6s0: 9000 0 0 0 0 0 0 0 7000000 0 0 0 0 0 0 0\n"
        self.assertAlmostEqual(biw.nic_tx_kbit(a, b, "enp6s0", 2), 24000.0)
        self.assertEqual(biw.nic_tx_kbit(b, a, "enp6s0", 2), 0.0)

    def test_gpu_busy_is_the_busiest_engine(self):
        a = {"rcs0": 0, "vcs0": 1_000_000_000, "vecs0": 0}
        b = {"rcs0": 6_000_000_000, "vcs0": 25_600_000_000, "vecs0": 3_000_000_000}
        self.assertAlmostEqual(biw.gpu_busy_pct(a, b, 60), 41.0)
        self.assertIsNone(biw.gpu_busy_pct(None, b, 60))
        self.assertIsNone(biw.gpu_busy_pct({}, {}, 60))
        self.assertEqual(biw.gpu_busy_pct({"rcs0": 0}, {"rcs0": 90_000_000_000}, 60), 100.0, "clamped")
        self.assertIsNone(biw.gpu_busy_pct({"rcs0": 9}, {"rcs0": 1}, 60), "counter went back")

    def test_i915_busy_events_from_sysfs(self):
        import os, tempfile
        d = tempfile.mkdtemp()
        os.makedirs(os.path.join(d, "events"))
        for name, body in [("rcs0-busy", "config=0x0"), ("vcs0-busy", "config=0x2000"), ("vcs0-busy.unit", "ns"), ("rcs0-wait", "config=0x1"), ("actual-frequency", "config=0x100000")]:
            open(os.path.join(d, "events", name), "w").write(body + "\n")
        open(os.path.join(d, "type"), "w").write("24\n")
        open(os.path.join(d, "cpumask"), "w").write("0\n")
        self.assertEqual(biw.i915_busy_events(d), (24, 0, {"rcs0": 0x0, "vcs0": 0x2000}))
        self.assertIsNone(biw.i915_busy_events(os.path.join(d, "missing")))

    def test_resources_json_has_numbers_only(self):
        import json
        body = biw.render_resources(1794861178, 60.2, {"cpu_pct": 23.14, "jellyfin_cpu_pct": 18.04, "gpu_pct": 41.0,
                                                        "mem_used_bytes": 9878000000, "mem_total_bytes": 65882521600,
                                                        "jellyfin_mem_bytes": 982011904, "up_kbps": 27012.6})
        j = json.loads(body)
        self.assertEqual(j, {"v": 1, "updated": 1794861178, "interval_s": 60, "cpu_pct": 23.1, "jellyfin_cpu_pct": 18.0,
                             "gpu_pct": 41.0, "mem_used_bytes": 9878000000, "mem_total_bytes": 65882521600,
                             "jellyfin_mem_bytes": 982011904, "up_kbps": 27013})
        j = json.loads(biw.render_resources(5, 60, {"cpu_pct": 3.0, "gpu_pct": None, "jellyfin_cpu_pct": None}))
        self.assertEqual(j, {"v": 1, "updated": 5, "interval_s": 60, "cpu_pct": 3.0}, "unknown figures are left out")

    def test_config_resources_file_and_jellyfin_container(self):
        self.assertEqual(load_config({})["RESOURCES_FILE"], "/run/beefy-activity/resources.json")
        self.assertEqual(load_config({})["JELLYFIN_CONTAINER"], "jellyfin")
        self.assertEqual(load_config({"RESOURCES_FILE": "", "JELLYFIN_CONTAINER": "jf"})["JELLYFIN_CONTAINER"], "jf")

    def test_ffmpeg_stream_key_is_the_hashed_input_file_of_a_transcode(self):
        import hashlib
        argv = [b"/usr/lib/jellyfin-ffmpeg/ffmpeg", b"-ss", b"00:08:36.000", b"-i", b"file:/media/movies/Fixture Film (2001)/f.mkv",
                b"-codec:v:0", b"hevc_qsv", b"-hls_segment_filename", b"/cache/transcodes/abc%d.mp4", b"/cache/transcodes/abc.m3u8"]
        want = hashlib.sha256(b"/media/movies/Fixture Film (2001)/f.mkv").hexdigest()[:16]
        self.assertEqual(biw.ffmpeg_stream_key(argv), want)
        trickplay = [b"ffmpeg", b"-i", b"file:/media/movies/x.mkv", b"/config/data/trickplay/x/%08d.jpg"]
        self.assertIsNone(biw.ffmpeg_stream_key(trickplay), "only streams write to the transcodes folder")
        self.assertIsNone(biw.ffmpeg_stream_key([b"ffmpeg", b"-i", b"http://tuner/1", b"/cache/transcodes/a.m3u8"]), "no file input")
        self.assertIsNone(biw.ffmpeg_stream_key([]))

    def test_proc_stat_cpu_ticks_and_start(self):
        stat = "4242 (ffmpeg (x)) S 1 2 3 0 -1 4194560 100 0 0 0 1500 250 0 0 20 0 9 0 777000 1 2 3\n"
        self.assertEqual(biw.proc_cpu_start(stat), (1750, 777000))
        self.assertIsNone(biw.proc_cpu_start(""))

    def test_drm_fdinfo_engine_time_per_client(self):
        fd = ("pos:\t0\nflags:\t02100002\ndrm-driver:\ti915\ndrm-client-id:\t7\ndrm-pdev:\t0000:00:02.0\n"
              "drm-engine-render:\t9000000000 ns\ndrm-engine-copy:\t0 ns\ndrm-engine-video:\t4000000000 ns\n"
              "drm-engine-capacity-video:\t2\ndrm-engine-video-enhance:\t1000 ns\n")
        self.assertEqual(biw.drm_client_engines(fd), ("7", {"render": 9e9, "copy": 0.0, "video": 2e9, "video-enhance": 1000.0}),
                         "busy ns per engine, divided by the engine's capacity")
        self.assertIsNone(biw.drm_client_engines("pos:\t0\nflags:\t02\n"), "not a DRM fd")

    def test_stream_figures_per_input_file(self):
        hz, ncpu = 100, 12
        prev = {"10": {"key": "k1", "cpu": 1000, "start": 50000, "gpu": {"render": 0.0, "video": 1e9}}}
        cur = {"10": {"key": "k1", "cpu": 1000 + 7200, "start": 50000, "gpu": {"render": 6e9, "video": 25.6e9}},
               # started 20 s before this snapshot (uptime 1000 s): its whole CPU time over its 20 s
               "11": {"key": "k2", "cpu": 480, "start": 98000, "gpu": {}},
               # restarted ffmpeg with a reused pid: counts from its own start
               "12": {"key": "k2", "cpu": 240, "start": 98000, "gpu": {}}}
        prev["12"] = {"key": "k9", "cpu": 99999, "start": 1, "gpu": {}}
        out = biw.stream_figures(prev, cur, 60, ncpu, hz, 1000.0)
        self.assertEqual(out, [{"key": "k1", "cpu_pct": 10.0, "gpu_pct": 41.0}, {"key": "k2", "cpu_pct": 3.0, "gpu_pct": None}],
                         "k1: 72 s CPU in 60 s on 12 threads = 10 %, busiest engine 41 %; k2: two processes summed, 7.2 s in their 20 s = 3 %")
        self.assertEqual(biw.stream_figures({}, {}, 60, ncpu, hz, 1000.0), [])

    def test_jellyfin_background_tasks_from_ffmpeg_arguments(self):
        f = lambda *a: [b"/usr/lib/jellyfin-ffmpeg/ffmpeg"] + [x.encode() for x in a]
        self.assertEqual(biw.ffmpeg_task("ffmpeg", f("-i", "file:/m/a.mkv", "-vf", "fps=1/10,scale=320:-2", "-f", "image2", "/config/cache/temp/ab12/%08d.jpg")), "preview images")
        self.assertEqual(biw.ffmpeg_task("ffmpeg", f("-ss", "60", "-i", "file:/m/a.mkv", "-vframes", "1", "-f", "image2", "/config/cache/temp/x.jpg")), "chapter images")
        self.assertEqual(biw.ffmpeg_task("ffmpeg", f("-i", "file:/m/a.mkv", "-ac", "2", "-f", "chromaprint", "-fp_format", "raw", "-")), "intro/credits detection")
        self.assertEqual(biw.ffmpeg_task("ffmpeg", f("-i", "file:/m/a.mkv", "-vf", "blackframe=amount=50", "-f", "null", "-")), "intro/credits detection")
        self.assertEqual(biw.ffmpeg_task("ffmpeg", f("-i", "file:/m/a.mkv", "-af", "silencedetect=noise=-50dB", "-f", "null", "-")), "intro/credits detection")
        self.assertEqual(biw.ffmpeg_task("ffprobe", f("-skip_frame", "nokey", "-show_packets", "-i", "file:/m/a.mkv")), "keyframe extraction")
        self.assertEqual(biw.ffmpeg_task("ffprobe", f("-show_streams", "-i", "file:/m/a.mkv")), "media probing")
        self.assertEqual(biw.ffmpeg_task("ffmpeg", f("-i", "file:/m/a.mkv", "-f", "null", "-")), "other ffmpeg")
        self.assertIsNone(biw.ffmpeg_task("ffmpeg", f("-i", "file:/m/a.mkv", "-hls_segment_filename", "/config/cache/transcodes/a%d.ts")), "a stream, not a task")
        self.assertIsNone(biw.ffmpeg_task("jellyfin", []))

    def test_split_streams_and_background(self):
        figs = [{"key": "stream-key-film", "cpu_pct": 2.0, "gpu_pct": None}, {"key": "task:preview images", "cpu_pct": 4.0, "gpu_pct": 22.0}]
        self.assertEqual(biw.split_figures(figs), ([{"key": "stream-key-film", "cpu_pct": 2.0, "gpu_pct": None}], [{"task": "preview images", "cpu_pct": 4.0, "gpu_pct": 22.0}]))
        import json
        j = json.loads(biw.render_resources(5, 60, {"background": [{"task": "preview images", "cpu_pct": 4.0, "gpu_pct": None}]}))
        self.assertEqual(j["background"], [{"task": "preview images", "cpu_pct": 4.0}])

    def test_sab_post_processing_from_process_names(self):
        self.assertEqual(biw.sab_post_state(["s6-supervise", "python3", "unrar"]), "unpacking")
        self.assertEqual(biw.sab_post_state(["python3", "7zz"]), "unpacking")
        self.assertEqual(biw.sab_post_state(["python3", "par2"]), "verifying")
        self.assertIsNone(biw.sab_post_state(["python3"]))

    def test_disk_write_and_tunnel_download_rates(self):
        a = "   8       0 sda 100 0 4000 0 50 0 1000 0 0 0 0\n   8      16 sdb 1 0 1 0 1 0 2000 0 0 0 0\n   8      32 sdd 1 0 1 0 1 0 9 0 0 0 0\n"
        b = "   8       0 sda 900 0 9000 0 60 0 3000 0 0 0 0\n   8      16 sdb 1 0 1 0 1 0 6000 0 0 0 0\n   8      32 sdd 1 0 1 0 1 0 99999 0 0 0 0\n"
        # 6000 sectors * 512 B * 8 bit in 2 s, reads and other disks left out
        self.assertAlmostEqual(biw.disk_write_kbit(a, b, ["sda", "sdb"], 2), 12288.0)
        t1 = "  tun0: 1000000 0 0 0 0 0 0 0 5 0 0 0 0 0 0 0\n"
        t2 = "  tun0: 7000000 0 0 0 0 0 0 0 9 0 0 0 0 0 0 0\n"
        self.assertAlmostEqual(biw.nic_rx_kbit(t1, t2, "tun0", 2), 24000.0)
        self.assertEqual(biw.nic_rx_kbit(t2, t1, "tun0", 2), 0.0)
        self.assertIsNone(biw.nic_rx_kbit(None, t1, "tun0", 2))

    # sda: 800 sectors read, 6000 written, io_ticks +1000 ms; sdb and sdc idle; sdd not a data disk
    DS_A = ("   8       0 sda 10 0 100 0 5 0 1000 0 0 0 0\n   8       1 sda1 10 0 100 0 5 0 1000 0 0 0 0\n"
            "   8      16 sdb 10 0 100 0 5 0 500 0 0 7 0\n   8      32 sdc 336 0 16030 0 1 0 4096 0 0 664 0\n"
            "   8      48 sdd 1 0 1 0 1 0 7 0 0 0 0\n")
    DS_B = ("   8       0 sda 10 0 900 0 5 0 7000 0 0 1000 0\n   8       1 sda1 10 0 900 0 5 0 7000 0 0 1000 0\n"
            "   8      16 sdb 10 0 100 0 5 0 500 0 0 7 0\n   8      32 sdc 336 0 16030 0 1 0 4096 0 0 664 0\n"
            "   8      48 sdd 1 0 1 0 1 0 9999 0 0 9000 0\n")
    MOUNTS = "/dev/sdb1 /srv/.disks/ssd-hot2 ext4 rw 0 0\n/dev/sda1 /srv/.disks/ssd-hot ext4 rw 0 0\n/dev/sdc1 /srv/.disks/hdd-cold xfs rw 0 0\n"
    SPUN_DOWN = "2026-11-16T18:51:01+01:00  SPUN-DOWN     [STANDBY ]  read=16030 written=4096\n"
    IDLE = {"busy_pct": 0.0, "read_kbps": 0.0, "write_kbps": 0.0}

    def test_disk_loads_one_per_data_disk_labelled_by_type(self):
        rot = {"sda": False, "sdb": False, "sdc": True}
        got = biw.disk_loads(self.DS_A, self.DS_B, ["sdc", "sdb", "sda"], 2, rot, self.MOUNTS, None)
        # 1000 ms busy in 2 s; 800 / 6000 sectors * 512 B * 8 bit in 2 s; the partition row left out
        self.assertEqual(got, [{"kind": "ssd", "n": 1, "busy_pct": 50.0, "read_kbps": 1638.4, "write_kbps": 12288.0},
                               {"kind": "ssd", "n": 2, **self.IDLE}, {"kind": "hdd", "n": 1, **self.IDLE}],
                         "SSDs first, each type numbered by mount point")

    def test_disk_busy_is_capped_and_survives_a_counter_reset(self):
        got = biw.disk_loads(self.DS_A, self.DS_B, ["sda"], 0.5, {"sda": False}, self.MOUNTS, None)
        self.assertEqual(got[0]["busy_pct"], 100.0)
        got = biw.disk_loads(self.DS_B, self.DS_A, ["sda"], 2, {"sda": False}, self.MOUNTS, None)
        self.assertEqual({k: got[0][k] for k in self.IDLE}, self.IDLE)

    def test_disk_order_follows_the_mount_point_not_the_device_name(self):
        swapped = "/dev/sda1 /srv/.disks/ssd-hot2 ext4 rw 0 0\n/dev/sdb1 /srv/.disks/ssd-hot ext4 rw 0 0\n"
        got = biw.disk_loads(self.DS_A, self.DS_B, ["sda", "sdb"], 2, {"sda": False, "sdb": False}, swapped, None)
        self.assertEqual([(d["n"], d["write_kbps"]) for d in got], [(1, 0.0), (2, 12288.0)])

    def test_disk_of_unknown_type_and_missing_disk(self):
        got = biw.disk_loads(self.DS_A, self.DS_A, ["sdd", "sdx"], 2, {"sdd": None}, "", None)
        self.assertEqual(got, [{"kind": "disk", "n": 1, **self.IDLE}], "a disk not in diskstats is left out")

    def test_hdd_asleep_only_when_the_spin_log_matches_its_untouched_counters(self):
        rot = {"sdc": True}
        self.assertEqual(biw.disk_loads(self.DS_A, self.DS_B, ["sdc"], 2, rot, self.MOUNTS, self.SPUN_DOWN),
                         [{"kind": "hdd", "n": 1, **self.IDLE, "asleep": True}])
        self.assertEqual(biw.disk_loads(self.DS_A, self.DS_B, ["sdc"], 2, rot, self.MOUNTS, self.SPUN_DOWN.replace("SPUN-DOWN", "SLEEP    "))[0].get("asleep"), True)
        for line in (self.SPUN_DOWN.replace("written=4096", "written=4000"), self.SPUN_DOWN.replace("SPUN-DOWN", "IDLE-SPINNING"), "", "garbage\n"):
            self.assertNotIn("asleep", biw.disk_loads(self.DS_A, self.DS_B, ["sdc"], 2, rot, self.MOUNTS, line)[0], line)
        self.assertNotIn("asleep", biw.disk_loads(self.DS_A, self.DS_B, ["sda"], 2, {"sda": False}, self.MOUNTS,
                                                  "x  SPUN-DOWN  [STANDBY ]  read=900 written=7000\n")[0], "only HDDs sleep")

    def test_disk_space_against_its_limits(self):
        class St:
            def __init__(self, total, free):
                self.f_frsize, self.f_blocks, self.f_bavail = 4096, total // 4096, free // 4096
        fs = {"/srv/.disks/ssd-hot": St(1000 * 4096, 250 * 4096), "/srv/.disks/hdd-cold": St(2000 * 4096, 2000 * 4096)}

        def statvfs(path):
            if path not in fs:
                raise OSError(path)
            return fs[path]
        limits = {"ssd": (70, 75, 80), "hdd": (80, 85, 90)}
        got = biw.disk_loads(self.DS_A, self.DS_B, ["sda", "sdb", "sdc"], 2, {"sda": False, "sdb": False, "sdc": True}, self.MOUNTS, None, statvfs, limits)
        self.assertEqual({k: got[0][k] for k in ("used_bytes", "total_bytes", "yellow_pct", "orange_pct", "limit_pct")},
                         {"used_bytes": 750 * 4096, "total_bytes": 1000 * 4096, "yellow_pct": 70, "orange_pct": 75, "limit_pct": 80})
        self.assertNotIn("used_bytes", got[1], "statvfs failed: no space figures")
        self.assertEqual((got[2]["used_bytes"], got[2]["limit_pct"]), (0, 90))

    def test_config_disk_limits_match_the_indexer_bar(self):
        import ast
        src = pathlib.Path(__file__).resolve().parents[2] / "Docker/Seerr/scripts/indexer-usage.py"
        tree = ast.parse(src.read_text())
        disks = next(ast.literal_eval(n.value) for n in tree.body if isinstance(n, ast.Assign) and getattr(n.targets[0], "id", "") == "DISKS")
        want = {d["id"]: tuple(round(100 * d[k]) for k in ("yellow", "orange", "red")) for d in disks}
        self.assertEqual(load_config({})["DISK_LIMITS"], want, "same limits as the Seerr indexer bar")
        self.assertEqual(load_config({"DISK_LIMITS_SSD": "60 65 70"})["DISK_LIMITS"]["ssd"], (60, 65, 70))

    def test_last_line_of_the_spin_log(self):
        import tempfile
        with tempfile.NamedTemporaryFile("w", delete=False) as f:
            f.write("old line\n" * 5000 + self.SPUN_DOWN)
        self.assertEqual(biw.last_line(f.name), self.SPUN_DOWN.strip())
        os.unlink(f.name)
        self.assertIsNone(biw.last_line("/nonexistent/spin.log"))
        self.assertIsNone(biw.last_line(""))

    def test_config_spin_log(self):
        self.assertEqual(load_config({})["SPINSTATE_LOG"], "/var/log/hdd-spinstate.log")
        self.assertEqual(load_config({"SPINSTATE_LOG": ""})["SPINSTATE_LOG"], "")

    def test_per_core_busy(self):
        a = "cpu  10 0 10 80 0 0 0 0 0 0\ncpu0 0 0 0 100 0 0 0 0 0 0\ncpu1 0 0 0 100 0 0 0 0 0 0\nintr 5\n"
        b = "cpu  10 0 10 80 0 0 0 0 0 0\ncpu0 75 0 0 125 0 0 0 0 0 0\ncpu1 0 0 10 190 0 0 0 0 0 0\nintr 9\n"
        self.assertEqual(biw.core_busy_pcts(a, b), [75.0, 10.0])
        self.assertEqual(biw.core_busy_pcts(a, a), [0.0, 0.0])

    def test_swap_used_total(self):
        self.assertEqual(biw.swap_used_total("SwapTotal:  8000 kB\nSwapFree:   6000 kB\n"), (2048000, 8192000))
        self.assertIsNone(biw.swap_used_total("MemTotal: 1 kB\n"))

    def test_history_keeps_the_last_samples_of_the_overview(self):
        h = {}
        for i in range(3):
            biw.remember(h, {"cpu_pct": i, "mem_used_bytes": 50, "mem_total_bytes": 200, "gpu_pct": None, "down_kbps": 8, "up_kbps": 9,
                             "disks": [{"kind": "ssd", "n": 1, "busy_pct": 10 * i}]}, keep=2)
        self.assertEqual(h, {"cpu_pct": [1, 2], "mem_pct": [25.0, 25.0], "gpu_pct": [None, None], "down_kbps": [8, 8], "up_kbps": [9, 9],
                             "disk:ssd1": [10, 20]})
        f = {"disks": [{"kind": "ssd", "n": 1, "busy_pct": 20}, {"kind": "hdd", "n": 1, "busy_pct": 0}]}
        biw.attach_history(f, h)
        self.assertEqual(f["hist"], {"cpu_pct": [1, 2], "mem_pct": [25.0, 25.0], "gpu_pct": [None, None], "down_kbps": [8, 8], "up_kbps": [9, 9]})
        self.assertEqual([d.get("busy_hist") for d in f["disks"]], [[10, 20], None])

    def test_resources_json_overview(self):
        import json
        j = json.loads(biw.render_resources(5, 60, {"cores_pct": [75.04, 0.0], "swap_used_bytes": 2048000, "swap_total_bytes": 8192000, "down_kbps": 900.6,
                                                    "disks": [{"kind": "ssd", "n": 1, "busy_pct": 50.04, "read_kbps": 1638.4, "write_kbps": 12288.4, "busy_hist": [1.04, None]},
                                                              {"kind": "hdd", "n": 1, **self.IDLE, "asleep": True}],
                                                    "hist": {"cpu_pct": [3.04], "down_kbps": [900.6], "gpu_pct": [None]}}))
        self.assertEqual({k: j[k] for k in ("cores_pct", "swap_used_bytes", "swap_total_bytes", "down_kbps", "disks", "hist")},
                         {"cores_pct": [75.0, 0.0], "swap_used_bytes": 2048000, "swap_total_bytes": 8192000, "down_kbps": 901,
                          "disks": [{"kind": "ssd", "n": 1, "busy_pct": 50.0, "read_kbps": 1638, "write_kbps": 12288, "busy_hist": [1.0, None]},
                                    {"kind": "hdd", "n": 1, "busy_pct": 0.0, "read_kbps": 0, "write_kbps": 0, "asleep": True}],
                          "hist": {"cpu_pct": [3.0], "down_kbps": [901], "gpu_pct": [None]}},
                         "type and number only, no serials or mount points")

    def test_resources_json_streams_and_downloads(self):
        import json
        j = json.loads(biw.render_resources(5, 60, {"cpu_pct": 3.0, "dl_cpu_pct": 22.04, "dl_mem_bytes": 1181116006, "dl_down_kbps": 432000.4,
                                                    "disk_write_kbps": 960000.2, "sab_post": "unpacking",
                                                    "streams": [{"key": "stream-key-film", "cpu_pct": 34.0, "gpu_pct": None}]}))
        self.assertEqual(j, {"v": 1, "updated": 5, "interval_s": 60, "cpu_pct": 3.0, "dl_cpu_pct": 22.0, "dl_mem_bytes": 1181116006,
                             "dl_down_kbps": 432000, "disk_write_kbps": 960000, "sab_post": "unpacking",
                             "streams": [{"key": "stream-key-film", "cpu_pct": 34.0}]}, "stream keys only, no titles; unknown figures left out")
        self.assertEqual(json.loads(biw.render_resources(5, 60, {"streams": []}))["streams"], [], "measured, no stream ffmpeg running")

    def test_config_download_containers(self):
        self.assertEqual(load_config({})["DOWNLOAD_CONTAINERS"], ["movie-sabnzbd", "movie-qbittorrent", "movie-gluetun"])
        self.assertEqual(load_config({})["SAB_CONTAINER"], "movie-sabnzbd")
        self.assertEqual(load_config({"DOWNLOAD_CONTAINERS": "a b # c", "SAB_CONTAINER": ""})["DOWNLOAD_CONTAINERS"], ["a", "b"])

    def test_cgroup_dir_from_proc_cgroup(self):
        self.assertEqual(biw.cgroup_dir("0::/system.slice/docker-e03356fa.scope\n"), "/sys/fs/cgroup/system.slice/docker-e03356fa.scope")
        self.assertIsNone(biw.cgroup_dir("12:cpu:/x\n"))


class TestInhibit(unittest.TestCase):
    def test_legacy_file_holds(self):
        import tempfile
        with tempfile.TemporaryDirectory() as t:
            f = os.path.join(t, "beefy-keep-awake")
            self.assertFalse(biw.inhibited(f))
            open(f, "w").close()
            self.assertTrue(biw.inhibited(f))

    def test_any_holder_file_in_the_d_dir_holds(self):
        import tempfile
        with tempfile.TemporaryDirectory() as t:
            f = os.path.join(t, "beefy-keep-awake")
            os.mkdir(f + ".d")
            self.assertFalse(biw.inhibited(f))
            open(os.path.join(f + ".d", "upscale"), "w").close()
            self.assertTrue(biw.inhibited(f))

    def test_unreadable_holder_dir_counts_as_held(self):
        orig = biw.os.listdir
        try:
            def boom(p):
                raise PermissionError(p)
            biw.os.listdir = boom
            self.assertTrue(biw.inhibited("/nonexistent/beefy-keep-awake"))
        finally:
            biw.os.listdir = orig


class TestRunFailsClosed(unittest.TestCase):
    def test_non_zero_exit_is_none_not_empty_output(self):
        self.assertIsNone(biw._run(["sh", "-c", "echo partial; exit 1"]))

    def test_success_returns_stdout(self):
        self.assertEqual(biw._run(["sh", "-c", "echo ok"]), "ok\n")

    def test_container_lookups_keep_partial_output(self):
        self.assertEqual(biw._run(["sh", "-c", "echo /a 12; exit 1"], strict=False), "/a 12\n")

    def test_missing_command_is_none(self):
        self.assertIsNone(biw._run(["/nonexistent/probe"]))


class TestArrSearch(unittest.TestCase):
    NOW = 1765965600  # 2025-12-17T10:00:00Z

    def cmd(self, name, status, started="2025-12-17T09:30:00.1234567Z", queued="2025-12-17T09:29:59.9Z"):
        c = {"name": name, "status": status, "queued": queued}
        if started:
            c["started"] = started
        return c

    def test_running_series_search_holds(self):
        self.assertTrue(biw.arr_search_busy([self.cmd("SeriesSearch", "started")], self.NOW, 4 * 3600))

    def test_queued_search_holds(self):
        self.assertTrue(biw.arr_search_busy([self.cmd("EpisodeSearch", "queued", started=None)], self.NOW, 4 * 3600))

    def test_finished_searches_do_not_hold(self):
        cmds = [self.cmd("SeriesSearch", s) for s in ("completed", "failed", "aborted", "cancelled", "orphaned")]
        self.assertFalse(biw.arr_search_busy(cmds, self.NOW, 4 * 3600))

    def test_other_commands_do_not_hold(self):
        cmds = [self.cmd(n, "started") for n in ("RssSync", "RefreshMonitoredDownloads", "ManualImport", "Housekeeping")]
        self.assertFalse(biw.arr_search_busy(cmds, self.NOW, 4 * 3600))

    def test_every_search_kind_holds(self):
        for n in ("MoviesSearch", "MissingMoviesSearch", "CutoffUnmetMoviesSearch", "SeasonSearch", "MissingEpisodeSearch", "CutoffUnmetEpisodeSearch"):
            self.assertTrue(biw.arr_search_busy([self.cmd(n, "started")], self.NOW, 4 * 3600), n)

    def test_stuck_search_stops_holding_after_the_cap(self):
        old = self.cmd("SeriesSearch", "started", started="2025-12-17T05:59:00Z")
        self.assertFalse(biw.arr_search_busy([old], self.NOW, 4 * 3600))
        self.assertTrue(biw.arr_search_busy([old], self.NOW, 5 * 3600))

    def test_queued_age_counts_from_queued(self):
        old = self.cmd("SeriesSearch", "queued", started=None, queued="2025-12-17T05:00:00Z")
        self.assertFalse(biw.arr_search_busy([old], self.NOW, 4 * 3600))

    def test_bad_entries_are_ignored(self):
        self.assertFalse(biw.arr_search_busy([{}, {"name": "SeriesSearch", "status": "started", "started": "garbage"}, None], self.NOW, 4 * 3600))
        self.assertFalse(biw.arr_search_busy(None, self.NOW, 4 * 3600))

    def test_api_from_config_xml(self):
        xml = "<Config><Port>8989</Port><UrlBase></UrlBase><ApiKey>abc123</ApiKey></Config>"
        self.assertEqual(biw.arr_api(xml), ("http://127.0.0.1:8989/api/v3/command", "abc123"))
        xml = "<Config><Port>7878</Port><UrlBase>/radarr</UrlBase><ApiKey>k</ApiKey></Config>"
        self.assertEqual(biw.arr_api(xml), ("http://127.0.0.1:7878/radarr/api/v3/command", "k"))
        self.assertIsNone(biw.arr_api("<Config></Config>"))

    def test_unreadable_app_is_idle_not_busy(self):
        self.assertEqual(biw.arr_commands(["/nonexistent/config.xml"]), [])

    def test_search_is_a_reason_with_detail_and_metric(self):
        busy, reasons = evaluate({"conns": False, "search": True}, inhibit=False)
        self.assertTrue(busy)
        self.assertEqual(reasons, ["search"])
        self.assertIn("Radarr/Sonarr search", biw.idle_detail(reasons, "", {}))
        self.assertIn('beefy_idle_busy{reason="search"} 1', biw.render_idle_metrics(reasons, "x", 1))

    def test_config(self):
        cfg = load_config({})
        self.assertEqual(cfg["ARR_CONFIGS"], ["/srv/appdata/radarr/config.xml", "/srv/appdata/sonarr/config.xml"])
        self.assertEqual(cfg["SEARCH_MAX_HOURS"], 4.0)
        cfg = load_config({"ARR_CONFIGS": "", "SEARCH_MAX_HOURS": "2"})
        self.assertEqual(cfg["ARR_CONFIGS"], [])
        self.assertEqual(cfg["SEARCH_MAX_HOURS"], 2.0)


if __name__ == "__main__":
    unittest.main()
