"""Offline tests for the public release verification and signed metadata update."""
import base64
import contextlib
import hashlib
import importlib.util
import io
import json
import os
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import call, patch


SPEC = importlib.util.spec_from_file_location("sync_release", Path(__file__).with_name("sync-release.py"))
sync_release = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(sync_release)
ROOT = Path(__file__).resolve().parents[2]
TAG = "v0.2.0-24"
TAG_SHA = "1" * 40
TAG_TARGET = "2" * 40
MAIN_SHA = "3" * 40
COMMIT_SHA = "4" * 40
DMG = b"fixture app image"
DMG_SHA = hashlib.sha256(DMG).hexdigest()
DMG_NAME = sync_release.image_name("0.2.0", 24)
CHECKSUM = f"{DMG_SHA}  {DMG_NAME}\n".encode("ascii")
CHECKSUM_DIGEST = "sha256:" + hashlib.sha256(CHECKSUM).hexdigest()
INFO = {"version": "0.2.0", "build": 24, "size": len(DMG), "sha256": DMG_SHA}


def release_api() -> dict:
    asset_url = sync_release.image_url("0.2.0", 24)
    message = f"Vonli 0.2.0 (Build 24)\n\nSHA-256 {DMG_SHA}\n"
    headers = (f"object {TAG_TARGET}\ntype commit\ntag {TAG}\n"
               f"tagger Release Maintainer <{sync_release.TAGGER_EMAIL}> 1780000000 +0000\n\n")
    return {
        "": {"id": sync_release.REPO_ID, "full_name": sync_release.REPO, "owner": {"id": sync_release.OWNER_ID},
             "private": False, "default_branch": "main"},
        "/releases/latest": {
            "id": 24, "tag_name": TAG, "draft": False, "prerelease": False, "published_at": "2026-01-01T00:00:00Z",
            "html_url": f"https://github.com/{sync_release.REPO}/releases/tag/{TAG}",
            "assets": [
                {"name": DMG_NAME, "state": "uploaded", "size": len(DMG), "digest": "sha256:" + DMG_SHA,
                 "browser_download_url": asset_url},
                {"name": DMG_NAME + ".sha256", "state": "uploaded", "size": len(CHECKSUM), "digest": CHECKSUM_DIGEST,
                 "browser_download_url": asset_url + ".sha256"},
            ],
        },
        f"/git/ref/tags/{TAG}": {"ref": f"refs/tags/{TAG}", "object": {"type": "tag", "sha": TAG_SHA}},
        f"/git/tags/{TAG_SHA}": {
            "sha": TAG_SHA, "tag": TAG, "object": {"type": "commit", "sha": TAG_TARGET}, "message": message,
            "tagger": {"email": sync_release.TAGGER_EMAIL},
            "verification": {
                "verified": True, "reason": "valid", "signature": "-----BEGIN SSH SIGNATURE-----\nfixture",
                "payload": headers + message, "verified_at": None,
            },
        },
    }


class EndpointTests(unittest.TestCase):
    def test_rest_allows_only_the_release_tag_ref_and_tag_object_paths(self) -> None:
        with patch.object(sync_release.subprocess, "run", return_value=SimpleNamespace(stdout=b"{}")) as run:
            paths = (f"/git/ref/tags/{TAG}", f"/git/tags/{TAG_SHA}")
            for path in paths:
                self.assertEqual(sync_release.read_api(path), {})
            self.assertEqual([item.args[0][-1] for item in run.call_args_list],
                             [f"repos/{sync_release.REPO}{path}" for path in paths])
            for path in ("/git/ref/tags/another-tag", f"/git/tags/{TAG_SHA}/another-object"):
                with self.assertRaisesRegex(ValueError, "Unexpected metadata endpoint"):
                    sync_release.read_api(path)
            self.assertEqual(run.call_count, len(paths))


class TagTests(unittest.TestCase):
    def setUp(self) -> None:
        self.api = release_api()
        self.ref = self.api[f"/git/ref/tags/{TAG}"]
        self.tag = self.api[f"/git/tags/{TAG_SHA}"]
        read_api = patch.object(sync_release, "read_api", side_effect=self.api.__getitem__)
        self.read_api = read_api.start()
        self.addCleanup(read_api.stop)

    def test_uses_the_ref_then_the_exact_tag_object(self) -> None:
        self.assertEqual(sync_release.verify_release_tag(TAG, DMG_SHA), TAG_SHA)
        self.assertEqual(
            self.read_api.call_args_list, [call(f"/git/ref/tags/{TAG}"), call(f"/git/tags/{TAG_SHA}")]
        )

    def test_accepts_verified_pgp_with_no_verification_timestamp(self) -> None:
        self.tag["verification"]["signature"] = "-----BEGIN PGP SIGNATURE-----\nfixture"
        self.assertEqual(sync_release.verify_release_tag(TAG, DMG_SHA), TAG_SHA)

    def test_rejects_invalid_ref_and_tag_bodies(self) -> None:
        cases = (
            (self.ref, "ref", "refs/tags/v0.2.0-99", "annotated release tag"),
            (self.ref["object"], "type", "commit", "annotated release tag"),
            (self.ref["object"], "sha", "invalid", "annotated release tag"),
            (self.tag, "sha", "5" * 40, "point directly to a commit"),
            (self.tag, "tag", "v0.2.0-99", "point directly to a commit"),
            (self.tag["object"], "type", "tag", "point directly to a commit"),
            (self.tag["object"], "sha", "invalid", "point directly to a commit"),
            (self.tag["tagger"], "email", "other@example.invalid", "Unexpected release tagger"),
            (self.tag["verification"], "verified", False, "did not verify the release tag signature"),
            (self.tag["verification"], "reason", "bad_email", "did not verify the release tag signature"),
            (self.tag["verification"], "signature", None, "did not verify the release tag signature"),
        )
        for response, key, value, error in cases:
            with self.subTest(key=key, value=value), patch.dict(response, {key: value}):
                with self.assertRaisesRegex(ValueError, error):
                    sync_release.verify_release_tag(TAG, DMG_SHA)

    def test_rejects_wrong_duplicate_or_unsigned_digests(self) -> None:
        payload = self.tag["verification"]["payload"]
        for replacement in ("", DMG_SHA.upper(), "a" * 64, f"{DMG_SHA}\nSHA-256 {DMG_SHA}"):
            with self.subTest(replacement=replacement):
                self.tag["verification"]["payload"] = payload.replace(DMG_SHA, replacement)
                with self.assertRaisesRegex(ValueError, "does not identify the DMG SHA-256"):
                    sync_release.verify_release_tag(TAG, DMG_SHA)

    def test_successful_dmg_verification_outputs_the_verified_tag_sha(self) -> None:
        def download(asset: dict, path: Path) -> None:
            path.write_bytes(CHECKSUM if asset["name"].endswith(".sha256") else DMG)

        with TemporaryDirectory() as directory, patch.dict(os.environ, {"GH_TOKEN": "fixture"}), \
             patch.object(sync_release, "download", side_effect=download) as download_asset, \
             patch.object(sync_release, "verify_image") as verify_image, contextlib.redirect_stdout(io.StringIO()):
            output = Path(directory) / "output"
            sync_release.verify("workflow_dispatch", output)
            fields = dict(line.split("=", 1) for line in output.read_text(encoding="utf-8").splitlines())
            self.assertEqual(fields["tag_sha"], TAG_SHA)
            self.assertEqual(json.loads(fields["metadata"]), INFO)
            self.assertEqual(download_asset.call_count, 2)
            verify_image.assert_called_once()

    def test_disallows_a_digest_mismatch_before_downloading(self) -> None:
        verification = self.tag["verification"]
        verification["payload"] = verification["payload"].replace(DMG_SHA, "0" * 64)
        with patch.object(sync_release, "download") as download:
            with self.assertRaisesRegex(ValueError, "does not identify the DMG SHA-256"):
                sync_release.verify("workflow_dispatch", Path("unused"))
            download.assert_not_called()

    def test_sync_checks_the_tag_again_before_rendering(self) -> None:
        with patch.object(sync_release, "render") as render:
            sync_release.sync(json.dumps(INFO), "24", CHECKSUM_DIGEST, TAG_SHA)
            render.assert_called_once_with(INFO)
            self.assertEqual(
                self.read_api.call_args_list[-2:], [call(f"/git/ref/tags/{TAG}"), call(f"/git/tags/{TAG_SHA}")]
            )

    def test_sync_rejects_a_replaced_tag_even_if_the_replacement_is_verified(self) -> None:
        replacement_sha = "5" * 40
        self.ref["object"]["sha"] = replacement_sha
        self.api[f"/git/tags/{replacement_sha}"] = {**self.tag, "sha": replacement_sha}
        with patch.object(sync_release, "render") as render:
            with self.assertRaisesRegex(ValueError, "Release tag changed since verification"):
                sync_release.sync(json.dumps(INFO), "24", CHECKSUM_DIGEST, TAG_SHA)
            render.assert_not_called()


class MetadataTests(unittest.TestCase):
    def setUp(self) -> None:
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        cwd = contextlib.chdir(directory.name)
        cwd.__enter__()
        self.addCleanup(cwd.__exit__, None, None, None)
        for path in sync_release.METADATA_FILES:
            path.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ROOT / path, path)
        self.current = json.loads(sync_release.MANIFEST.read_text(encoding="utf-8"))
        self.next_release = {**self.current, "build": self.current["build"] + 1}
        self.response = {"data": {"createCommitOnBranch": {"commit": {
            "oid": COMMIT_SHA, "signature": {"isValid": True, "state": "VALID", "wasSignedByGitHub": True},
        }}}}

    def test_readme_renders_tag_links_once_in_each_language(self) -> None:
        sync_release.render(self.current)
        first = {path: path.read_bytes() for path in sync_release.METADATA_FILES}
        sync_release.render(self.current)
        self.assertEqual(first, {path: path.read_bytes() for path in sync_release.METADATA_FILES})
        tag_url = f"https://github.com/{sync_release.REPO}/tags"
        readme = sync_release.README.read_text(encoding="utf-8")
        self.assertEqual(readme.count(f"[验证标签签名]({tag_url})"), 1)
        self.assertEqual(readme.count(f"[Verify the release tag signature]({tag_url})"), 1)

    def test_site_updates_both_downloads_version_size_and_checksum_together(self) -> None:
        page = Path("website/index.html")
        self.assertIn(page, sync_release.METADATA_FILES)
        new = {**self.next_release, "size": 5_230_000, "sha256": "a" * 64}
        sync_release.render(new)
        html = page.read_text(encoding="utf-8")
        version, build = new["version"], new["build"]
        link = sync_release.image_url(version, build)
        self.assertEqual(html.count(f'href="{link}"'), 1)
        self.assertEqual(html.count(f'href="{link}.sha256"'), 1)
        self.assertIn(f"Vonli {version} ({build})", html)
        self.assertIn(f"Vonli {version} · Build {build}", html)
        self.assertIn("5.23 MB", html)
        self.assertIn(f"<code>{new['sha256']}</code>", html)
        self.assertNotIn(sync_release.image_url(self.current["version"], self.current["build"]), html)
        sync_release.render(new)
        self.assertEqual(page.read_text(encoding="utf-8"), html)

    def test_stale_page_aborts_before_updating_any_files(self) -> None:
        page = Path("website/index.html")
        self.assertIn(page, sync_release.METADATA_FILES)
        original = page.read_text(encoding="utf-8")
        for invalid in (original.replace("<code>", "<pre>"), original + original):
            page.write_text(invalid, encoding="utf-8")
            before = {path: path.read_bytes() for path in sync_release.METADATA_FILES}
            with self.assertRaisesRegex(ValueError, "website"):
                sync_release.render(self.next_release)
            self.assertEqual(before, {path: path.read_bytes() for path in sync_release.METADATA_FILES})

    def test_commit_sends_only_changed_allowed_files_with_the_verified_main_oid(self) -> None:
        sync_release.render(self.next_release)
        status = b" M README.md\0 M .github/ISSUE_TEMPLATE/01-bug.yml\0 M latest.json\0 M website/index.html\0"
        with patch.object(sync_release.subprocess, "check_output", side_effect=[MAIN_SHA + "\n", status]), \
             patch.object(sync_release.subprocess, "run", return_value=SimpleNamespace(stdout=json.dumps(self.response))) as run, \
             contextlib.redirect_stdout(io.StringIO()):
            sync_release.commit_metadata(MAIN_SHA)
        self.assertEqual(run.call_count, 2)
        args, kwargs = run.call_args
        self.assertEqual(args[0], ["gh", "api", "--hostname", "github.com", "graphql", "--input", "-"])
        request = json.loads(kwargs["input"])
        data = request["variables"]["input"]
        self.assertEqual(data["expectedHeadOid"], MAIN_SHA)
        self.assertEqual(data["branch"], {"repositoryNameWithOwner": sync_release.REPO, "branchName": "main"})
        self.assertEqual(
            {file["path"]: base64.b64decode(file["contents"]) for file in data["fileChanges"]["additions"]},
            {str(path): path.read_bytes() for path in sync_release.METADATA_FILES},
        )
        self.assertIn("signature { isValid state wasSignedByGitHub }", request["query"])

    def test_commit_skips_an_unchanged_checkout(self) -> None:
        with patch.object(sync_release.subprocess, "check_output", side_effect=[MAIN_SHA + "\n", b""]), \
             patch.object(sync_release.subprocess, "run") as run, contextlib.redirect_stdout(io.StringIO()):
            sync_release.commit_metadata(MAIN_SHA)
        run.assert_not_called()

    def test_commit_refuses_to_upload_unexpected_files_or_another_main(self) -> None:
        for head, status in ((MAIN_SHA, b"?? secrets.txt\0"), (MAIN_SHA, b" M website/demo.js\0"),
                             (TAG_TARGET, b" M README.md\0")):
            with self.subTest(head=head, status=status), \
                 patch.object(sync_release.subprocess, "check_output", side_effect=[head + "\n", status]), \
                 patch.object(sync_release.subprocess, "run") as run:
                with self.assertRaises(ValueError):
                    sync_release.commit_metadata(MAIN_SHA)
                run.assert_not_called()

    def test_commit_requires_a_verified_github_signature(self) -> None:
        self.response["data"]["createCommitOnBranch"]["commit"]["signature"]["wasSignedByGitHub"] = False
        with patch.object(sync_release.subprocess, "check_output", side_effect=[MAIN_SHA + "\n", b" M README.md\0"]), \
             patch.object(sync_release.subprocess, "run", return_value=SimpleNamespace(stdout=json.dumps(self.response))):
            with self.assertRaisesRegex(ValueError, "verified signature"):
                sync_release.commit_metadata(MAIN_SHA)
