"""
The three layers must agree.

``grabbox/spec.py``, ``desktop/src-tauri/src/spec.rs`` and
``android/.../work/Spec.kt`` carry the same lists: kinds, statuses,
qualities and payload fields. A rename in one of them that nobody
propagates would break the UI in a way no single-layer test can see, so
this test parses all three files and compares them.

The parsing counts brackets rather than using a non-greedy regex: these
lists contain brackets of their own (Rust's ``&[...]``, Kotlin's
``listOf(...)``) and a lazy pattern stops at the wrong place. If a file
is restructured, this test fails loudly and says which list moved.
"""

import os
import re
import unittest

from grabbox import spec

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

PY_SPEC = os.path.join(ROOT, "grabbox", "spec.py")
RS_SPEC = os.path.join(ROOT, "desktop", "src-tauri", "src", "spec.rs")
KT_SPEC = os.path.join(ROOT, "android", "app", "src", "main", "java",
                       "app", "grabbox", "work", "Spec.kt")
RS_CATEGORIZE = os.path.join(ROOT, "desktop", "src-tauri", "src", "core",
                             "categorize.rs")
KT_CATEGORIZE = os.path.join(ROOT, "android", "app", "src", "main", "java",
                             "app", "grabbox", "work", "Categorize.kt")


def read(path):
    with open(path, "r", encoding="utf-8") as fh:
        return fh.read()


def quoted(text):
    """Every double-quoted string literal in a chunk of source."""
    return re.findall(r'"([^"\\]*)"', text)


def _balanced(text, start, opener, closer):
    """
    The text between the opener at ``start`` and its matching closer.
    """
    depth = 0
    for index in range(start, len(text)):
        char = text[index]
        if char == opener:
            depth += 1
        elif char == closer:
            depth -= 1
            if depth == 0:
                return text[start + 1:index]
    return ""


def _find_assignment(text, name, kinds):
    """
    The index of the ``=`` that assigns a named item, or -1.

    ``kinds`` is a tuple of regex fragments for the left-hand side, e.g.
    ``(r"const", r"fn")``.
    """
    for kind in kinds:
        pattern = r"\b" + kind + r"\s+" + re.escape(name) + r"\b"
        match = re.search(pattern, text)
        if not match:
            continue
        index = match.end()
        while index < len(text):
            char = text[index]
            if char == "=" and text[index:index + 2] != "==" \
                    and text[index:index + 2] != "=>":
                return index
            if char == "{":
                return -1
            index += 1
    return -1


def rust_list(text, name):
    """
    The string literals inside a Rust ``const`` array or a ``fn`` returning
    a Vec of string slices.
    """
    at = _find_assignment(text, name, (r"const", r"fn"))
    if at < 0:
        return None
    return quoted(_balanced(text, at, "[", "]"))


def kotlin_list(text, name):
    """The string literals inside a Kotlin ``val NAME = listOf(...)``."""
    at = _find_assignment(text, name, (r"val",))
    if at < 0:
        return None
    return quoted(_balanced(text, at, "(", ")"))


def rust_labels(text, name="KIND_LABELS"):
    """The (kind, label) pairs in a Rust ``const`` table."""
    at = _find_assignment(text, name, (r"const",))
    if at < 0:
        return {}
    body = _balanced(text, at, "[", "]")
    return dict(re.findall(r'\(\s*"([^"]+)"\s*,\s*"([^"]+)"\s*\)', body))


def kotlin_labels(text, name="KIND_LABELS"):
    """The (kind, label) pairs in a Kotlin map."""
    at = _find_assignment(text, name, (r"val",))
    if at < 0:
        return {}
    body = _balanced(text, at, "(", ")")
    return dict(re.findall(r'"([^"]+)"\s+to\s+"([^"]+)"', body))


class SpecConsistencyTest(unittest.TestCase):
    """Python, Rust and Kotlin must describe the same contract."""

    def setUp(self):
        self.rs = read(RS_SPEC)
        self.kt = read(KT_SPEC)

    # ------------------------------------------------------------ kinds

    def test_kinds_match(self):
        self.assertEqual(rust_list(self.rs, "KINDS"), list(spec.KINDS))
        self.assertEqual(kotlin_list(self.kt, "KINDS"), list(spec.KINDS))

    def test_choosable_kinds_match(self):
        self.assertEqual(rust_list(self.rs, "CHOOSABLE_KINDS"),
                         list(spec.CHOOSABLE_KINDS))
        self.assertEqual(kotlin_list(self.kt, "CHOOSABLE_KINDS"),
                         list(spec.CHOOSABLE_KINDS))

    def test_direct_kinds_match(self):
        self.assertEqual(rust_list(self.rs, "DIRECT_KINDS"),
                         list(spec.DIRECT_KINDS))
        self.assertEqual(kotlin_list(self.kt, "DIRECT_KINDS"),
                         list(spec.DIRECT_KINDS))

    def test_kind_labels_match(self):
        expected = dict(spec.KIND_LABELS)
        self.assertEqual(rust_labels(self.rs), expected)
        self.assertEqual(kotlin_labels(self.kt), expected)

    # --------------------------------------------------------- statuses

    def test_statuses_match(self):
        self.assertEqual(rust_list(self.rs, "STATUSES"), list(spec.STATUSES))
        self.assertEqual(kotlin_list(self.kt, "STATUSES"), list(spec.STATUSES))

    def test_extra_statuses_match(self):
        self.assertEqual(rust_list(self.rs, "EXTRA_STATUSES"),
                         list(spec.EXTRA_STATUSES))
        self.assertEqual(kotlin_list(self.kt, "EXTRA_STATUSES"),
                         list(spec.EXTRA_STATUSES))

    def test_final_statuses_match(self):
        self.assertEqual(rust_list(self.rs, "FINAL_STATUSES"),
                         list(spec.FINAL_STATUSES))
        self.assertEqual(kotlin_list(self.kt, "FINAL_STATUSES"),
                         list(spec.FINAL_STATUSES))

    def test_active_statuses_match(self):
        self.assertEqual(rust_list(self.rs, "ACTIVE_STATUSES"),
                         list(spec.ACTIVE_STATUSES))
        self.assertEqual(kotlin_list(self.kt, "ACTIVE_STATUSES"),
                         list(spec.ACTIVE_STATUSES))

    # ------------------------------------------------------- qualities

    def test_video_qualities_match(self):
        self.assertEqual(rust_list(self.rs, "VIDEO_QUALITIES"),
                         list(spec.VIDEO_QUALITIES))
        self.assertEqual(kotlin_list(self.kt, "VIDEO_QUALITIES"),
                         list(spec.VIDEO_QUALITIES))

    def test_audio_qualities_match(self):
        self.assertEqual(rust_list(self.rs, "AUDIO_QUALITIES"),
                         list(spec.AUDIO_QUALITIES))
        self.assertEqual(kotlin_list(self.kt, "AUDIO_QUALITIES"),
                         list(spec.AUDIO_QUALITIES))

    def test_file_qualities_match(self):
        self.assertEqual(rust_list(self.rs, "FILE_QUALITIES"),
                         list(spec.FILE_QUALITIES))
        self.assertEqual(kotlin_list(self.kt, "FILE_QUALITIES"),
                         list(spec.FILE_QUALITIES))

    def test_every_quality_is_in_exactly_one_group(self):
        # "best" is deliberately shared: it means "the original stream" for
        # both video and audio, so it is the one value allowed to appear in
        # two groups. Everything else must be unambiguous.
        seen = []
        for group in (spec.VIDEO_QUALITIES, spec.AUDIO_QUALITIES,
                      spec.FILE_QUALITIES):
            for value in group:
                if value == "best":
                    continue
                self.assertNotIn(value, seen,
                                 "%s is in two quality groups" % value)
                seen.append(value)
        self.assertEqual(sorted(set(seen) | {"best"}), sorted(spec.QUALITIES))

    # ----------------------------------------------------------- shapes

    def test_probe_fields_match(self):
        self.assertEqual(rust_list(self.rs, "PROBE_FIELDS"),
                         list(spec.PROBE_FIELDS))
        self.assertEqual(kotlin_list(self.kt, "PROBE_FIELDS"),
                         list(spec.PROBE_FIELDS))

    def test_job_fields_match(self):
        self.assertEqual(rust_list(self.rs, "JOB_FIELDS"),
                         list(spec.JOB_FIELDS))
        self.assertEqual(kotlin_list(self.kt, "JOB_FIELDS"),
                         list(spec.JOB_FIELDS))

    def test_empty_probe_has_exactly_the_spec_fields(self):
        probe = spec.empty_probe("https://example.com/x")
        self.assertEqual(sorted(probe.keys()), sorted(spec.PROBE_FIELDS))

    def test_empty_format_has_its_fields(self):
        fmt = spec.empty_format()
        for key in ("format_id", "ext", "kind", "height", "note", "size",
                    "vcodec", "acodec", "abr", "tbr"):
            self.assertIn(key, fmt)

    # -------------------------------------------------- resolver shape

    def test_resolve_fields_match(self):
        self.assertEqual(rust_list(self.rs, "RESOLVE_FIELDS"),
                         list(spec.RESOLVE_FIELDS))
        self.assertEqual(kotlin_list(self.kt, "RESOLVE_FIELDS"),
                         list(spec.RESOLVE_FIELDS))

    def test_resolve_sources_match(self):
        self.assertEqual(rust_list(self.rs, "RESOLVE_SOURCES"),
                         list(spec.RESOLVE_SOURCES))
        self.assertEqual(kotlin_list(self.kt, "RESOLVE_SOURCES"),
                         list(spec.RESOLVE_SOURCES))

    def test_candidate_fields_match(self):
        self.assertEqual(rust_list(self.rs, "CANDIDATE_FIELDS"),
                         list(spec.CANDIDATE_FIELDS))
        self.assertEqual(kotlin_list(self.kt, "CANDIDATE_FIELDS"),
                         list(spec.CANDIDATE_FIELDS))

    def test_action_fields_match(self):
        self.assertEqual(rust_list(self.rs, "ACTION_FIELDS"),
                         list(spec.ACTION_FIELDS))
        self.assertEqual(kotlin_list(self.kt, "ACTION_FIELDS"),
                         list(spec.ACTION_FIELDS))

    def test_empty_resolve_has_exactly_the_spec_fields(self):
        result = spec.empty_resolve("https://example.com/x")
        self.assertEqual(sorted(result.keys()), sorted(spec.RESOLVE_FIELDS))

    def test_empty_candidate_has_its_fields(self):
        row = spec.empty_candidate(url="https://example.com/x")
        self.assertEqual(sorted(row.keys()), sorted(spec.CANDIDATE_FIELDS))

    def test_empty_action_has_its_fields(self):
        row = spec.empty_action("download", "Download")
        self.assertEqual(sorted(row.keys()), sorted(spec.ACTION_FIELDS))

    # -------------------------------------------------- engine contract

    def test_engine_states_match(self):
        self.assertEqual(rust_list(self.rs, "ENGINE_STATES"),
                         list(spec.ENGINE_STATES))
        self.assertEqual(kotlin_list(self.kt, "ENGINE_STATES"),
                         list(spec.ENGINE_STATES))

    def test_engine_final_states_match(self):
        self.assertEqual(rust_list(self.rs, "ENGINE_FINAL_STATES"),
                         list(spec.ENGINE_FINAL_STATES))
        self.assertEqual(kotlin_list(self.kt, "ENGINE_FINAL_STATES"),
                         list(spec.ENGINE_FINAL_STATES))

    def test_engine_active_states_match(self):
        self.assertEqual(rust_list(self.rs, "ENGINE_ACTIVE_STATES"),
                         list(spec.ENGINE_ACTIVE_STATES))
        self.assertEqual(kotlin_list(self.kt, "ENGINE_ACTIVE_STATES"),
                         list(spec.ENGINE_ACTIVE_STATES))

    def test_segment_states_match(self):
        self.assertEqual(rust_list(self.rs, "SEGMENT_STATES"),
                         list(spec.SEGMENT_STATES))
        self.assertEqual(kotlin_list(self.kt, "SEGMENT_STATES"),
                         list(spec.SEGMENT_STATES))

    def test_engine_job_fields_match(self):
        self.assertEqual(rust_list(self.rs, "ENGINE_JOB_FIELDS"),
                         list(spec.ENGINE_JOB_FIELDS))
        self.assertEqual(kotlin_list(self.kt, "ENGINE_JOB_FIELDS"),
                         list(spec.ENGINE_JOB_FIELDS))

    def test_segment_fields_match(self):
        self.assertEqual(rust_list(self.rs, "SEGMENT_FIELDS"),
                         list(spec.SEGMENT_FIELDS))
        self.assertEqual(kotlin_list(self.kt, "SEGMENT_FIELDS"),
                         list(spec.SEGMENT_FIELDS))

    def test_categories_match(self):
        self.assertEqual(rust_list(self.rs, "CATEGORIES"),
                         list(spec.CATEGORIES))
        self.assertEqual(kotlin_list(self.kt, "CATEGORIES"),
                         list(spec.CATEGORIES))

    def test_category_labels_match(self):
        expected = dict(spec.CATEGORY_LABELS)
        self.assertEqual(rust_labels(self.rs, "CATEGORY_LABELS"), expected)
        self.assertEqual(kotlin_labels(self.kt, "CATEGORY_LABELS"), expected)

    def test_empty_engine_job_has_exactly_the_spec_fields(self):
        job = spec.empty_engine_job("j1", "https://example.com/x")
        self.assertEqual(sorted(job.keys()), sorted(spec.ENGINE_JOB_FIELDS))

    def test_empty_segment_has_exactly_the_spec_fields(self):
        seg = spec.empty_segment()
        self.assertEqual(sorted(seg.keys()), sorted(spec.SEGMENT_FIELDS))

    # -------------------------------------------- the shared engine files

    def test_the_category_tables_agree_across_languages(self):
        """
        The three engines must sort files the same way.

        A file that lands in "video" on Linux and "other" on Android
        would be a bug nobody would notice until a user complained, so
        the tables are compared here.
        """
        from grabbox.engine import categorize as py_categorize

        # Python: the extension table.
        py_ext = {k: v for k, v in py_categorize.EXT_CATEGORIES.items()}

        # Rust: the same table, in `EXT_CATEGORIES`.
        rs = read(RS_CATEGORIZE)
        at = _find_assignment(rs, "EXT_CATEGORIES", (r"const",))
        self.assertGreater(at, 0, "EXT_CATEGORIES not found in the Rust file")
        rs_ext = dict(re.findall(r'\("([^"]+)",\s*"([^"]+)"\)',
                                 _balanced(rs, at, "[", "]")))

        # Kotlin: the same table, in a `mapOf`.
        kt = read(KT_CATEGORIZE)
        at = _find_assignment(kt, "EXT_CATEGORIES", (r"val",))
        self.assertGreater(at, 0, "EXT_CATEGORIES not found in the Kotlin file")
        kt_ext = dict(re.findall(r'"([^"]+)"\s+to\s+"([^"]+)"',
                                 _balanced(kt, at, "(", ")")))

        self.assertEqual(py_ext, rs_ext)
        self.assertEqual(py_ext, kt_ext)

    def test_every_category_in_the_table_is_a_known_category(self):
        from grabbox.engine import categorize as py_categorize
        for ext, category in py_categorize.EXT_CATEGORIES.items():
            self.assertIn(category, spec.CATEGORIES,
                          "%s maps to unknown category %s" % (ext, category))


class SpecSanityTest(unittest.TestCase):
    """The contract itself has to make sense."""

    def test_kinds_are_unique(self):
        self.assertEqual(len(spec.KINDS), len(set(spec.KINDS)))

    def test_statuses_are_unique(self):
        self.assertEqual(len(spec.STATUSES), len(set(spec.STATUSES)))

    def test_other_is_not_choosable(self):
        self.assertNotIn("other", spec.CHOOSABLE_KINDS)

    def test_every_kind_has_a_label(self):
        for kind in spec.KINDS:
            self.assertTrue(spec.label_for(kind))

    def test_quality_group_round_trips(self):
        for value in spec.VIDEO_QUALITIES:
            if value == "best":
                continue
            self.assertEqual(spec.quality_group(value), "video")
        for value in spec.AUDIO_QUALITIES:
            if value == "best":
                continue
            self.assertEqual(spec.quality_group(value), "audio")
        for value in spec.FILE_QUALITIES:
            self.assertEqual(spec.quality_group(value), "file")

    def test_best_belongs_to_both_media_groups(self):
        # "best" is shared between video and audio, so the group cannot
        # disambiguate it - the caller uses the chosen kind instead.
        self.assertEqual(spec.quality_group("best"), "both")

    def test_default_quality_belongs_to_its_group(self):
        # "best" is valid for both media groups, so it satisfies either.
        for kind, group in (("video", "video"), ("audio", "audio"),
                            ("file", "file")):
            actual = spec.quality_group(spec.default_quality(kind))
            self.assertIn(actual, (group, "both"),
                          "%s default quality is %s" % (kind, actual))

    def test_extension_table_resolves(self):
        self.assertEqual(spec.kind_for_extension("mp4"), "video")
        self.assertEqual(spec.kind_for_extension("MP3"), "audio")
        self.assertEqual(spec.kind_for_extension(".zip"), "archive")
        self.assertEqual(spec.kind_for_extension("pdf"), "document")
        self.assertEqual(spec.kind_for_extension("exe"), "app")
        self.assertIsNone(spec.kind_for_extension("qqq"))


if __name__ == "__main__":
    unittest.main()
