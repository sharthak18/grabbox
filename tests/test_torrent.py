"""
Torrents: reading the description, and driving the torrent client.

A ``.torrent`` file is a bencoded dictionary, and every client can
read one. That is what this module tests: the bencode parser, the
file list, the magnet parser, and the bridge to the command-line
torrent client that does the actual transfer.
"""

import base64
import hashlib
import shutil
import tempfile
import unittest

from grabbox.engine import torrent


def make_torrent(name=b"video.mkv", length=1234, files=None):
    """A ``.torrent`` file's bytes, for the parser to read."""
    info = {
        b"name": name,
        b"piece length": 16384,
        b"pieces": b"0" * 20,
    }
    if files is None:
        info[b"length"] = length
    else:
        info[b"files"] = files
    return torrent.bencode({b"info": info, b"announce": b"udp://tracker:80"})


class BencodeTest(unittest.TestCase):
    """The bencode format, in and out."""

    def test_a_number_round_trips(self):
        value, rest = torrent.bdecode(b"i42e")
        self.assertEqual(value, 42)
        self.assertEqual(rest, b"")

    def test_a_byte_string_round_trips(self):
        value, _ = torrent.bdecode(b"5:hello")
        self.assertEqual(value, b"hello")

    def test_a_list_round_trips(self):
        value, _ = torrent.bdecode(b"l4:spam3:egge")
        self.assertEqual(value, [b"spam", b"egg"])

    def test_a_dictionary_round_trips(self):
        value, _ = torrent.bdecode(b"d3:key5:valuee")
        self.assertEqual(value, {b"key": b"value"})

    def test_several_values_can_be_read_from_one_buffer(self):
        value, rest = torrent.bdecode(b"i1ei2e")
        self.assertEqual(value, 1)
        self.assertEqual(rest, b"i2e")

    def test_encoding_sorts_the_dictionary_keys(self):
        encoded = torrent.bencode({b"b": 1, b"a": 2})
        self.assertEqual(encoded, b"d1:ai2e1:bi1ee")

    def test_a_damaged_file_is_reported(self):
        with self.assertRaises(torrent.TorrentError):
            torrent.bdecode(b"d3:key")
        with self.assertRaises(torrent.TorrentError):
            torrent.bdecode(b"x")

    def test_a_string_that_runs_past_the_end_is_reported(self):
        with self.assertRaises(torrent.TorrentError):
            torrent.bdecode(b"99:short")


class TorrentFileTest(unittest.TestCase):
    """Reading the file list out of a ``.torrent``."""

    def test_a_single_file_torrent_is_read(self):
        info = torrent.parse_torrent_file(make_torrent(b"movie.mkv", 4096))
        self.assertEqual(info["name"], "movie.mkv")
        self.assertEqual(len(info["files"]), 1)
        self.assertEqual(info["files"][0]["path"], "movie.mkv")
        self.assertEqual(info["files"][0]["length"], 4096)
        self.assertEqual(info["total_size"], 4096)

    def test_a_multi_file_torrent_is_read(self):
        info = torrent.parse_torrent_file(make_torrent(
            b"season1", files=[
                {b"length": 100, b"path": [b"ep1.mkv"]},
                {b"length": 200, b"path": [b"extras", b"ep2.mkv"]},
            ]))
        self.assertEqual(info["name"], "season1")
        self.assertEqual(len(info["files"]), 2)
        self.assertEqual(info["files"][0]["path"], "ep1.mkv")
        self.assertEqual(info["files"][1]["path"], "extras/ep2.mkv")
        self.assertEqual(info["total_size"], 300)

    def test_the_files_are_numbered_in_order(self):
        info = torrent.parse_torrent_file(make_torrent(
            b"many", files=[
                {b"length": 1, b"path": [b"a"]},
                {b"length": 2, b"path": [b"b"]},
                {b"length": 3, b"path": [b"c"]},
            ]))
        self.assertEqual([f["index"] for f in info["files"]], [0, 1, 2])

    def test_the_info_hash_is_the_sha1_of_the_info_dictionary(self):
        data = make_torrent(b"hashed.bin", 10)
        meta, _ = torrent.bdecode(data)
        expected = hashlib.sha1(torrent.bencode(meta[b"info"])).hexdigest()
        info = torrent.parse_torrent_file(data)
        self.assertEqual(info["info_hash"], expected)

    def test_a_file_that_is_not_a_torrent_is_refused(self):
        with self.assertRaises(torrent.TorrentError):
            torrent.parse_torrent_file(b"not a torrent at all")
        with self.assertRaises(torrent.TorrentError):
            torrent.parse_torrent_file(torrent.bencode({b"nope": 1}))


class MagnetTest(unittest.TestCase):
    """Reading what a magnet link carries."""

    def test_the_info_hash_is_read(self):
        info = torrent.parse_magnet(
            "magnet:?xt=urn:btih:ABCDEF0123456789ABCDEF0123456789ABCDEF01")
        self.assertEqual(info["info_hash"],
                         "abcdef0123456789abcdef0123456789abcdef01")

    def test_the_display_name_is_read(self):
        info = torrent.parse_magnet(
            "magnet:?xt=urn:btih:abc&dn=My+Great+File")
        self.assertEqual(info["name"], "My Great File")

    def test_the_trackers_are_read(self):
        info = torrent.parse_magnet(
            "magnet:?xt=urn:btih:abc&tr=udp%3A%2F%2Fa.example%3A80"
            "&tr=udp%3A%2F%2Fb.example%3A80")
        self.assertEqual(info["trackers"],
                         ["udp://a.example:80", "udp://b.example:80"])

    def test_something_that_is_not_a_magnet_is_refused(self):
        with self.assertRaises(torrent.TorrentError):
            torrent.parse_magnet("https://example.com/file.zip")


class ManagerTest(unittest.TestCase):
    """The bridge to the torrent client."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="grabbox-torrent-")
        self.addCleanup(lambda: shutil.rmtree(self.tmp, ignore_errors=True))
        self.manager = torrent.TorrentManager(download_dir=self.tmp)

    def test_a_torrent_file_is_inspected(self):
        result = self.manager.inspect(torrent_bytes=make_torrent(b"x.mkv", 99))
        self.assertTrue(result["id"].startswith(torrent.ID_PREFIX))
        self.assertEqual(result["name"], "x.mkv")
        self.assertEqual(result["total_size"], 99)
        self.assertEqual(len(result["files"]), 1)

    def test_the_files_can_be_picked(self):
        result = self.manager.inspect(torrent_bytes=make_torrent(
            b"many", files=[
                {b"length": 10, b"path": [b"a"]},
                {b"length": 20, b"path": [b"b"]},
            ]))
        picked = self.manager.select(result["id"], [1])
        self.assertEqual(len(picked["files"]), 1)
        self.assertEqual(picked["files"][0]["path"], "b")
        self.assertEqual(picked["total_size"], 20)

    def test_picking_nothing_keeps_everything(self):
        result = self.manager.inspect(torrent_bytes=make_torrent(
            b"many", files=[
                {b"length": 10, b"path": [b"a"]},
                {b"length": 20, b"path": [b"b"]},
            ]))
        picked = self.manager.select(result["id"], [])
        self.assertEqual(len(picked["files"]), 2)

    def test_a_torrent_appears_in_the_job_list(self):
        result = self.manager.inspect(torrent_bytes=make_torrent(b"x.mkv", 5))
        rows = self.manager.rows()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["id"], result["id"])
        self.assertEqual(rows[0]["kind"], "torrent")
        self.assertEqual(rows[0]["status"], "queued")

    def test_a_torrent_can_be_discarded(self):
        result = self.manager.inspect(torrent_bytes=make_torrent(b"x.mkv", 5))
        self.assertTrue(self.manager.discard(result["id"]))
        self.assertEqual(self.manager.rows(), [])

    def test_an_unknown_torrent_is_refused(self):
        with self.assertRaises(torrent.TorrentError):
            self.manager.describe("t-999")
        with self.assertRaises(torrent.TorrentError):
            self.manager.select("t-999", [])

    def test_base64_torrent_data_is_decoded(self):
        data = base64.b64encode(make_torrent(b"b64.mkv", 7)).decode()
        raw = torrent.decode_torrent_b64(data)
        self.assertEqual(torrent.parse_torrent_file(raw)["name"], "b64.mkv")

    def test_bad_base64_is_refused(self):
        with self.assertRaises(torrent.TorrentError):
            torrent.decode_torrent_b64("")


class BackendTest(unittest.TestCase):
    """Finding the torrent client."""

    def test_the_backend_list_is_known(self):
        self.assertTrue(torrent.BACKENDS)
        for name, args in torrent.BACKENDS:
            self.assertTrue(name)
            self.assertIsInstance(args, list)

    def test_finding_a_backend_never_raises(self):
        backend = torrent.find_backend()
        if backend is not None:
            self.assertIn(backend[0], [b[0] for b in torrent.BACKENDS])

    def test_the_hint_names_a_client(self):
        self.assertIn("aria2c", torrent.backend_hint())
